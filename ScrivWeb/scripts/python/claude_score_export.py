"""
claude_score_export.py

Export a Scrivener-dict manuscript (the kind produced by Scriv2WebNovel /
ReadJSON) into Claude-optimized scoring payloads for Narrative Kinematics v2.

WHY THIS EXISTS
---------------
The full manuscript body is ~277k tokens -- too large for one context window.
Per act it is 60-81k tokens, which fits comfortably. So the natural unit of
work is ONE ACT PER FILE. For each act this script writes two files:

  build/claude/act_<N>_score.md      <- paste THIS into a Claude project chat
  build/claude/act_<N>_factors.json  <- the merge-back key you fill from Claude's output

The .md is lean: only the fields that scoring actually needs (id, act/chapter,
perspective, written-vs-planned flag, summary, body). No UUIDs, dates, publish
schedules, or style metadata -- those cost tokens and carry no narrative force.

The factors.json is a {SceneID: {8 v2 fields}} skeleton. Claude returns numbers,
you paste them in, and merge_factors_back() writes them into the master JSON's
existing per-scene "Factors" object so your website/tooling keep working.

SCHEMA (v2): A, D, T, Q, H, S, X  in [0,100];  M in [-1.0, +1.0].
  A=Action D=Drama T=Theme Q=Curiosity H=Heart S=Sensuality X=Texture M=Magnitude

PRIMARY API
-----------
    export_for_claude(manuscript_dict, out_dir="build/claude")
    merge_factors_back(manuscript_dict, factors_dir="build/claude")  # after scoring

No file reading of the source here; pass in the already-loaded dict (use your
ReadJSON). Saving of the master copy after merge is left to your main program.
"""

from __future__ import annotations

import html as _html
import json as _json
import re as _re
from pathlib import Path
from typing import Any, Dict, List, Optional

# v2 canonical field order. M is signed; the rest are 0-100.
V2_FIELDS = ["Action", "Drama", "Theme", "Curiosity", "Heart", "Sensuality", "Texture", "Magnitude"]
V2_SHORT = {"Action": "A", "Drama": "D", "Theme": "T", "Curiosity": "Q",
            "Heart": "H", "Sensuality": "S", "Texture": "X", "Magnitude": "M"}

# Token budget guidance per payload (rough; chars/4). If an act exceeds this the
# script splits it into act_<N>a / act_<N>b at a chapter boundary.
SOFT_TOKEN_CAP = 90_000


# ----------------------------------------------------------------------
# Loading helper (mirrors your ReadJSON tolerance) -- optional convenience
# ----------------------------------------------------------------------

def load_scrivener_json(path: str) -> Dict[str, Any]:
    """Tolerant loader matching Scriv2WebNovel.ReadJSON (ignore bad bytes, strip newlines)."""
    raw = open(path, "r", encoding="utf-8", errors="ignore").read().replace("\n", "")
    return _json.loads(raw)


# ----------------------------------------------------------------------
# Small utilities
# ----------------------------------------------------------------------

# Scrivener inline style markup that carries no narrative signal for scoring.
#   <>{[BodyCody]}text</>   ->   text
#   {[NoteCody]}text        ->   text   (note/aside lines)
_STYLE_OPEN = _re.compile(r"<>\{\[[^\]]*\]\}")   # <>{[StyleName]}
_STYLE_NOTE = _re.compile(r"\{\[[^\]]*\]\}")      # {[StyleName]} (notes, leftover)
_STYLE_CLOSE = _re.compile(r"</>")


def _strip_style_tags(s: str) -> str:
    s = _STYLE_OPEN.sub("", s)
    s = _STYLE_CLOSE.sub("\n", s)   # close tag marks a paragraph break
    s = _STYLE_NOTE.sub("", s)
    return s


def _clean(s: Any) -> str:
    if s is None:
        return ""
    s = _html.unescape(str(s))
    s = _strip_style_tags(s)
    s = s.replace("\u00a0", " ")           # nbsp -> space
    s = _re.sub(r"[ \t]+", " ", s)
    s = _re.sub(r"\n{3,}", "\n\n", s)      # collapse runaway blank lines
    return s.strip()


def _body_text(body: Any) -> str:
    """Scene Body is a str in this export, but tolerate list-of-str / list-of-dict."""
    if isinstance(body, str):
        return _clean(body)
    if isinstance(body, list):
        parts: List[str] = []
        for el in body:
            if isinstance(el, str):
                parts.append(el)
            elif isinstance(el, dict):
                parts.append(el.get("text") or el.get("Text") or "")
        return _clean("\n".join(parts))
    return _clean(body)


def _scene_id(scene: Dict[str, Any]) -> str:
    """Stable A##C##S## id from Act/Chapter/Scene parts; fall back to VerboseID."""
    a = scene.get("ActNum")
    c = scene.get("ChapterPart")
    s = scene.get("ScenePart")
    if a is not None and c is not None and s is not None:
        try:
            return f"A{int(a):02d}C{int(c):02d}S{int(s):02d}"
        except (TypeError, ValueError):
            pass
    vid = scene.get("VerboseID")
    return f"VID-{vid}" if vid else "UNKNOWN"


def _est_tokens(text: str) -> int:
    return len(text) // 4


def _is_written(scene: Dict[str, Any]) -> bool:
    """Planned scenes carry Label 'Planned content' and/or near-empty bodies."""
    label = (scene.get("Label") or "").strip().lower()
    if label == "planned content":
        return False
    return len(_body_text(scene.get("Body"))) > 200


# ----------------------------------------------------------------------
# Walk the flat manuscript into act -> [chapter -> [scenes]] order
# ----------------------------------------------------------------------

def _walk(manuscript: List[Dict[str, Any]]) -> Dict[int, List[Dict[str, Any]]]:
    """
    Return {act_num: [ {chapter header + scenes in reading order} ]}.
    The Manuscript list is linear: Act / Chapter / Scene markers interleaved.
    """
    acts: Dict[int, List[Dict[str, Any]]] = {}
    cur_act: Optional[int] = None
    cur_chapter: Optional[Dict[str, Any]] = None

    for item in manuscript:
        dt = item.get("DocType")
        if dt == "Act":
            cur_act = item.get("ActNum")
            acts.setdefault(cur_act, [])
            cur_chapter = None
        elif dt == "Chapter":
            cur_act = item.get("ActNum", cur_act)
            acts.setdefault(cur_act, [])
            cur_chapter = {
                "name": _clean(item.get("GivenName") or item.get("AutoNameFull")),
                "num": item.get("ChapterPart"),
                "summary": _clean(item.get("Summary")),
                "scenes": [],
            }
            acts[cur_act].append(cur_chapter)
        elif dt == "Scene":
            if cur_chapter is None:
                cur_chapter = {"name": "(unsorted)", "num": None, "summary": "", "scenes": []}
                acts.setdefault(cur_act, []).append(cur_chapter)
            cur_chapter["scenes"].append(item)
    return acts


# ----------------------------------------------------------------------
# Render one scene block for the .md payload
# ----------------------------------------------------------------------

def _render_scene(scene: Dict[str, Any]) -> str:
    sid = _scene_id(scene)
    persp = _clean(scene.get("Perspective") or "Default")
    written = _is_written(scene)
    flag = "WRITTEN" if written else "PLAN-ONLY"
    summary = _clean(scene.get("Summary") or scene.get("Synopsis"))
    body = _body_text(scene.get("Body"))

    lines = [f"### {sid}  [{flag}]  POV:{persp}"]
    if summary:
        lines.append(f"_Summary:_ {summary}")
    if written:
        lines.append("")
        lines.append(body)
    else:
        # plan-only: the summary IS the material; never invent prose to score.
        lines.append("")
        lines.append("_(Not yet written. Score plan logic only, not prose execution.)_")
    return "\n".join(lines)


def _render_header(act_num: int, part_label: str = "") -> str:
    title = f"# Paragate — Act {act_num} Scoring Payload"
    if part_label:
        title += f" ({part_label})"
    return f"""{title}

This file contains the scenes of Act {act_num} in reading order, formatted for
Narrative Kinematics v2 scoring. Score every scene on the eight fields:

  A Action · D Drama · T Theme · Q Curiosity · H Heart · S Sensuality · X Texture   (0-100)
  M Magnitude  (-1.0 to +1.0; signed direction toward/away from premise truth)

Rules:
- Score WRITTEN scenes from the prose. Score PLAN-ONLY scenes from the summary as
  plan logic, and say so; do not invent execution that does not exist.
- Use the locked anchor table (declared once for the whole project) — do not re-anchor.
- Note the *paying field(s)* per scene and any failure-mode flag (Dead Zone, Wheel-Spin,
  Hollow Spectacle, Hollow Arousal, Q-Debt Default, Texture Masking, etc).
- Return results as a table keyed by SceneID, plus a fillable Factors block.

Output the scores in this exact JSON shape so they can be merged back:

  {{ "A01C01S01": {{ "Action": 12, "Drama": 40, "Theme": 55, "Curiosity": 30,
                     "Heart": 60, "Sensuality": 10, "Texture": 45, "Magnitude": -0.4 }}, ... }}

---
"""


# ----------------------------------------------------------------------
# Public API
# ----------------------------------------------------------------------

def export_for_claude(
    manuscript_dict: Dict[str, Any],
    out_dir: str = "build/claude",
    *,
    soft_token_cap: int = SOFT_TOKEN_CAP,
) -> Dict[str, Any]:
    """
    Write per-act .md scoring payloads + .json factor skeletons.

    Returns a manifest dict describing what was written (also saved as manifest.json).
    """
    manuscript = manuscript_dict.get("Manuscript", manuscript_dict)
    if not isinstance(manuscript, list):
        raise TypeError("Expected a dict with a 'Manuscript' list (Scrivener export shape).")

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    acts = _walk(manuscript)
    manifest: Dict[str, Any] = {"acts": [], "fields": V2_FIELDS}

    for act_num in sorted(a for a in acts if a is not None):
        chapters = acts[act_num]

        # Flatten scenes in order, tracking chapter boundaries for possible splits.
        blocks: List[str] = []
        factor_skeleton: Dict[str, Dict[str, Any]] = {}
        running_tokens = 0
        part_idx = 0
        part_starts_at_chapter = True

        def _flush(part_tokens_label):
            pass  # placeholder; splitting handled inline below

        # We build a single payload per act unless it exceeds the cap, in which
        # case we split at chapter boundaries into a/b/c parts.
        parts: List[List[str]] = [[]]
        parts_factor: List[Dict[str, Any]] = [{}]
        parts_tokens: List[int] = [0]

        for ch in chapters:
            ch_header = f"\n## Chapter {ch['num']}: {ch['name']}"
            if ch["summary"]:
                ch_header += f"\n_{ch['summary']}_"
            ch_block_parts = [ch_header]
            ch_scene_ids: List[str] = []
            ch_tokens = _est_tokens(ch_header)

            for sc in ch["scenes"]:
                rendered = _render_scene(sc)
                ch_block_parts.append(rendered)
                sid = _scene_id(sc)
                ch_scene_ids.append(sid)
                ch_tokens += _est_tokens(rendered)

            # If adding this chapter would blow the cap and current part already
            # has content, start a new part at this chapter boundary.
            if parts_tokens[-1] > 0 and parts_tokens[-1] + ch_tokens > soft_token_cap:
                parts.append([])
                parts_factor.append({})
                parts_tokens.append(0)

            parts[-1].append("\n\n".join(ch_block_parts))
            parts_tokens[-1] += ch_tokens
            for sid in ch_scene_ids:
                parts_factor[-1][sid] = {f: None for f in V2_FIELDS}

        multi = len(parts) > 1
        for i, (body_blocks, fac, toks) in enumerate(zip(parts, parts_factor, parts_tokens)):
            suffix = chr(ord("a") + i) if multi else ""
            stem = f"act_{act_num}{suffix}"
            part_label = f"part {suffix}" if multi else ""

            md_path = out / f"{stem}_score.md"
            json_path = out / f"{stem}_factors.json"

            md_text = _render_header(act_num, part_label) + "\n\n".join(body_blocks) + "\n"
            md_path.write_text(md_text, encoding="utf-8")
            json_path.write_text(_json.dumps(fac, indent=2, ensure_ascii=True), encoding="utf-8")

            manifest["acts"].append({
                "act": act_num,
                "part": suffix or None,
                "score_md": str(md_path),
                "factors_json": str(json_path),
                "scene_count": len(fac),
                "est_tokens": toks,
            })

    (out / "manifest.json").write_text(_json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def merge_factors_back(
    manuscript_dict: Dict[str, Any],
    factors_dir: str = "build/claude",
) -> Dict[str, Any]:
    """
    Read every *_factors.json in factors_dir and write the values into each
    matching scene's existing 'Factors' object in the master manuscript dict.
    Mutates and returns manuscript_dict. Saving is left to your main program.
    """
    manuscript = manuscript_dict.get("Manuscript", manuscript_dict)
    if not isinstance(manuscript, list):
        raise TypeError("Expected a dict with a 'Manuscript' list.")

    # Build id -> scene map.
    id_to_scene: Dict[str, Dict[str, Any]] = {}
    for item in manuscript:
        if item.get("DocType") == "Scene":
            id_to_scene[_scene_id(item)] = item

    merged = 0
    missing: List[str] = []
    for fp in sorted(Path(factors_dir).glob("*_factors.json")):
        data = _json.loads(fp.read_text(encoding="utf-8"))
        for sid, factors in data.items():
            if all(v is None for v in factors.values()):
                continue  # unscored skeleton row; skip
            scene = id_to_scene.get(sid)
            if scene is None:
                missing.append(sid)
                continue
            existing = scene.get("Factors") or {}
            existing.update({k: v for k, v in factors.items() if v is not None})
            scene["Factors"] = existing
            merged += 1

    manuscript_dict.setdefault("__merge_report", {})
    manuscript_dict["__merge_report"] = {"merged": merged, "missing_ids": missing}
    return manuscript_dict


# ----------------------------------------------------------------------
# CLI / self-test
# ----------------------------------------------------------------------

if __name__ == "__main__":
    import sys
    src = sys.argv[1] if len(sys.argv) > 1 else "PG-260611.json"
    outd = sys.argv[2] if len(sys.argv) > 2 else "build/claude"
    doc = load_scrivener_json(src)
    man = export_for_claude(doc, outd)
    print(f"Wrote {len(man['acts'])} payload(s) to {outd}/")
    for a in man["acts"]:
        part = f"{a['part']}" if a["part"] else ""
        print(f"  Act {a['act']}{part}: {a['scene_count']} scenes, ~{a['est_tokens']} tokens "
              f"-> {Path(a['score_md']).name}")
