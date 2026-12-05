# -*- coding: utf-8 -*-
"""
claude_scoring_exports.py

Drop-in companion module for Scriv2WebNovel.py.

Produces Claude-optimized Narrative Kinematics v2 scoring payloads, partitioned
by act so each file fits comfortably in a single Claude context window. Designed
to read the SAME in-memory MANUSCRIPT structure the rest of the pipeline already
builds (MANUSCRIPT['Story'] keyed by chapter index), rather than re-parsing the
raw Scrivener JSON.

Public functions (mirroring the SaveBasicCopy / AppendStoryData idioms):

    SaveClaudeScoringExports(MANUSCRIPT, DATA_DIR, write_json, debug=None,
                             soft_token_cap=90_000)
        -> writes data/claude/<Story>/act_<N>_score.md
                 data/claude/<Story>/act_<N>_factors.json
                 data/claude/<Story>/manifest.json

    MergeClaudeFactors(MANUSCRIPT, DATA_DIR, debug=None)
        -> reads back filled *_factors.json and writes the 8 v2 fields into each
           chapter's STORY[ch]['NK_Params'][scene] so downstream tooling sees them.

v2 schema: Action Drama Theme Curiosity Heart Sensuality Texture in [0,100];
           Magnitude in [-1.0, +1.0].

The module takes DATA_DIR and a write_json callable as arguments so it reuses the
host script's path constants and JSON writer without importing them (avoids a
circular import). debug is the host's DebugLog or None.
"""

from __future__ import annotations

import html as _html
import json as _json
import re as _re
from pathlib import Path
from typing import Any, Dict, List, Optional, Callable


V2_FIELDS = ["Action", "Drama", "Theme", "Curiosity",
             "Heart", "Sensuality", "Texture", "Magnitude"]


# ----------------------------------------------------------------------
# Logging shim: use host DebugLog if provided, else print.
# ----------------------------------------------------------------------

def _log(debug, message, infotype="INFO", source="ClaudeExport"):
    if debug is not None:
        try:
            debug.append(message, infotype, source, pri=1)
            return
        except Exception:
            pass
    print(f" [{infotype}] {source}: {message}")


# ----------------------------------------------------------------------
# Body reconstruction from the host's parsed Body model.
#
# In MANUSCRIPT['Story'][ch]['Body'], each scene is a list of "fragments":
#   [StyleName, text, isParagraphBreak, ...]
# (see getLineMetadata / InterpretJSON). We rebuild readable prose from fragment
# text, inserting paragraph breaks, and dropping Note/aside styles which carry
# no scoring signal.
# ----------------------------------------------------------------------

def _scene_prose(scene_fragments: List[Any]) -> str:
    rebuilt: List[str] = []
    for frag in scene_fragments:
        if not isinstance(frag, (list, tuple)) or len(frag) < 2:
            continue
        style = str(frag[0])
        if style == "EndOfScene" or "Note" in style:
            # scene terminator / asides carry no scoring signal
            continue
        rebuilt.append(str(frag[1]).strip())
        if len(frag) > 2 and bool(frag[2]):
            rebuilt.append("\n")
    text = " ".join(rebuilt)
    text = _html.unescape(text)                 # &apos; -> '  &quot; -> "
    text = text.replace("\u00a0", " ")          # nbsp
    text = _re.sub(r"\s*\n\s*", "\n", text)
    text = _re.sub(r"[ \t]+", " ", text)
    text = _re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _est_tokens(text: str) -> int:
    return len(text) // 4


def _scene_id(act: int, chapter: int, scene_num: int) -> str:
    return f"A{int(act):02d}C{int(chapter):02d}S{int(scene_num):02d}"


def _is_written_scene(prose: str) -> bool:
    return len(prose) > 200


# ----------------------------------------------------------------------
# Header (restates v2 rules and the exact mergeable output shape)
# ----------------------------------------------------------------------

def _header(story_name: str, act_num: int, part_label: str = "") -> str:
    title = f"# {story_name} — Act {act_num} Scoring Payload"
    if part_label:
        title += f" ({part_label})"
    return f"""{title}

Scenes of Act {act_num} in reading order, formatted for Narrative Kinematics v2.
Score every scene on eight fields:

  A Action · D Drama · T Theme · Q Curiosity · H Heart · S Sensuality · X Texture   (0-100)
  M Magnitude  (-1.0 to +1.0; signed direction toward / away from premise truth)

Rules:
- Score WRITTEN scenes from prose; score PLAN-ONLY scenes from the summary as plan
  logic and say so. Never invent prose that does not exist.
- Use the project's locked anchor table; do not re-anchor between acts.
- Note the paying field(s) per scene and any failure-mode flag (Dead Zone,
  Wheel-Spin, Hollow Spectacle, Hollow Arousal, Q-Debt Default, Texture Masking).

Return scores in this exact JSON shape so they merge straight back:

  {{ "{_scene_id(act_num,1,1)}": {{ "Action": 0, "Drama": 0, "Theme": 0,
     "Curiosity": 0, "Heart": 0, "Sensuality": 0, "Texture": 0, "Magnitude": 0.0 }} }}

---
"""


# ----------------------------------------------------------------------
# Public: export
# ----------------------------------------------------------------------

def SaveClaudeScoringExports(
    MANUSCRIPT: Dict[str, Any],
    DATA_DIR: Path,
    write_json: Callable[..., None],
    *,
    debug=None,
    soft_token_cap: int = 90_000,
) -> Dict[str, Any]:
    """
    Write per-act Claude scoring payloads + factor skeletons.

    Parameters
    ----------
    MANUSCRIPT : the host pipeline's dict (uses MANUSCRIPT['Story']).
    DATA_DIR   : host DATA_DIR (Path). Files land under DATA_DIR/claude/<Story>/.
    write_json : host _write_json callable, signature (path, obj, indent, ensure_ascii).
    debug      : host DebugLog or None.
    soft_token_cap : split an act into a/b/... parts at chapter boundaries if exceeded.
    """
    STORY = MANUSCRIPT["Story"]
    story_name = str(STORY[0]["Story"])
    out_dir = DATA_DIR / "claude" / story_name
    out_dir.mkdir(parents=True, exist_ok=True)

    # Group chapters by act, in pipeline order.
    acts: Dict[int, List[int]] = {}
    for ch_index in sorted(STORY.keys()):
        ch = STORY[ch_index]
        act = ch.get("Act")
        if act is None:
            continue
        acts.setdefault(int(act), []).append(ch_index)

    manifest: Dict[str, Any] = {"story": story_name, "fields": V2_FIELDS, "acts": []}

    for act_num in sorted(acts):
        # Build chapter blocks; accumulate into parts under the token cap.
        parts_blocks: List[List[str]] = [[]]
        parts_factors: List[Dict[str, Any]] = [{}]
        parts_tokens: List[int] = [0]

        for ch_index in acts[act_num]:
            ch = STORY[ch_index]
            chapter = ch.get("Chapter", ch_index)
            ch_name = _html.unescape(str(ch.get("ChapterName", "")))
            ch_summary = _html.unescape(str(ch.get("Summary") or "")).strip()
            povs = ch.get("POV", [])
            ids = ch.get("IDs", [])
            bodies = ch.get("Body", [])

            header = f"\n## Chapter {chapter}: {ch_name}"
            if ch_summary:
                header += f"\n_{ch_summary}_"
            block_parts = [header]
            block_factor_ids: List[str] = []
            block_tokens = _est_tokens(header)

            for sidx, scene_frags in enumerate(bodies):
                scene_num = sidx + 1
                sid = _scene_id(act_num, chapter, scene_num)
                pov = povs[sidx] if sidx < len(povs) else "Default"
                prose = _scene_prose(scene_frags)
                written = _is_written_scene(prose)
                flag = "WRITTEN" if written else "PLAN-ONLY"

                lines = [f"### {sid}  [{flag}]  POV:{pov}"]
                if not written:
                    lines.append("_(Not yet written. Score plan logic from any summary, not prose.)_")
                    if prose:
                        lines.append("")
                        lines.append(prose)
                else:
                    lines.append("")
                    lines.append(prose)
                rendered = "\n".join(lines)
                block_parts.append(rendered)
                block_factor_ids.append(sid)
                block_tokens += _est_tokens(rendered)

            # Split at chapter boundary if needed.
            if parts_tokens[-1] > 0 and parts_tokens[-1] + block_tokens > soft_token_cap:
                parts_blocks.append([])
                parts_factors.append({})
                parts_tokens.append(0)

            parts_blocks[-1].append("\n\n".join(block_parts))
            parts_tokens[-1] += block_tokens
            for sid in block_factor_ids:
                parts_factors[-1][sid] = {f: None for f in V2_FIELDS}

        multi = len(parts_blocks) > 1
        for i, (blocks, fac, toks) in enumerate(zip(parts_blocks, parts_factors, parts_tokens)):
            suffix = chr(ord("a") + i) if multi else ""
            stem = f"act_{act_num}{suffix}"
            part_label = f"part {suffix}" if multi else ""

            md_text = _header(story_name, act_num, part_label) + "\n\n".join(blocks) + "\n"
            (out_dir / f"{stem}_score.md").write_text(md_text, encoding="utf-8")
            write_json(out_dir / f"{stem}_factors.json", fac, indent=2, ensure_ascii=True)

            manifest["acts"].append({
                "act": act_num, "part": suffix or None,
                "scene_count": len(fac), "est_tokens": toks,
                "score_md": f"{stem}_score.md", "factors_json": f"{stem}_factors.json",
            })
            _log(debug, f"Act {act_num}{suffix}: {len(fac)} scenes, ~{toks} tokens -> {stem}_score.md")

    write_json(out_dir / "manifest.json", manifest, indent=2, ensure_ascii=True)
    _log(debug, f"Wrote {len(manifest['acts'])} Claude payload(s) to {out_dir}")
    return manifest


# ----------------------------------------------------------------------
# Public: merge scored factors back into the pipeline's NK_Params
# ----------------------------------------------------------------------

def MergeClaudeFactors(
    MANUSCRIPT: Dict[str, Any],
    DATA_DIR: Path,
    *,
    debug=None,
) -> Dict[str, Any]:
    """
    Read filled-in *_factors.json from DATA_DIR/claude/<Story>/ and write the eight
    v2 fields into STORY[ch]['NK_Params'][scene]. Mirrors AppendStoryData's pattern.
    """
    STORY = MANUSCRIPT["Story"]
    story_name = str(STORY[0]["Story"])
    in_dir = DATA_DIR / "claude" / story_name

    # Aggregate all factor files into one {SceneID: {fields}} map.
    scored: Dict[str, Dict[str, Any]] = {}
    for fp in sorted(in_dir.glob("*_factors.json")):
        try:
            data = _json.loads(fp.read_text(encoding="utf-8"))
        except Exception as e:
            _log(debug, f"Could not read {fp.name}: {e}", "WARN")
            continue
        for sid, factors in data.items():
            if any(v is not None for v in factors.values()):
                scored[sid] = factors

    merged = 0
    missing: List[str] = []
    for ch_index in sorted(STORY.keys()):
        ch = STORY[ch_index]
        act = ch.get("Act")
        chapter = ch.get("Chapter", ch_index)
        if act is None:
            continue
        nk = ch.setdefault("NK_Params", [])
        n_scenes = len(ch.get("Body", []))
        while len(nk) < n_scenes:
            nk.append({})
        for sidx in range(n_scenes):
            sid = _scene_id(act, chapter, sidx + 1)
            if sid in scored:
                row = nk[sidx] if isinstance(nk[sidx], dict) else {}
                row.update({k: v for k, v in scored[sid].items() if v is not None})
                nk[sidx] = row
                merged += 1
            else:
                missing.append(sid)

    _log(debug, f"Merged {merged} scored scenes; {len(missing)} unscored.",
         "INFO" if merged else "WARN")
    MANUSCRIPT.setdefault("Metadata", {})["ClaudeMergeReport"] = {
        "merged": merged, "missing_count": len(missing),
    }
    return MANUSCRIPT
