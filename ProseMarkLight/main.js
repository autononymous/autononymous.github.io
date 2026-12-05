(function () {
  "use strict";

  const root = document.documentElement;
  const reader = document.getElementById("reader");
  const content = document.getElementById("content");
  const status = document.getElementById("status");
  const fontSizeLabel = document.getElementById("font-size-label");
  const storageKey = "prosemark-light-settings";

  const themes = {
    Cody: {
      light: { background: "#f2f4fb", text: "#172044", muted: "#5e6780", accent: "#3159df" },
      dark: { background: "#151a33", text: "#e7ebff", muted: "#a5aed0", accent: "#8fa8ff" }
    },
    Katiya: {
      light: { background: "#fbf1f1", text: "#4a1d25", muted: "#84616a", accent: "#d83855" },
      dark: { background: "#32171c", text: "#ffe4e8", muted: "#d2a3ad", accent: "#ff8fa5" }
    },
    Titus: {
      light: { background: "#fbf4ed", text: "#422719", muted: "#866b5a", accent: "#d27a2d" },
      dark: { background: "#2d1e18", text: "#ffe9d8", muted: "#d0a58a", accent: "#ffb16d" }
    },
    Jade: {
      light: { background: "#f1f8f2", text: "#173c27", muted: "#5c806b", accent: "#2e8a55" },
      dark: { background: "#132b1d", text: "#def6e5", muted: "#9dc4aa", accent: "#7dd99b" }
    },
    Default: {
      light: { background: "#f4f5f8", text: "#151a32", muted: "#626a7e", accent: "#3159df" },
      dark: { background: "#171a29", text: "#eef0fb", muted: "#aeb4c9", accent: "#9caeff" }
    }
  };

  const state = {
    fontSize: 1,
    lineHeight: 1.55,
    dark: false,
    activeTheme: "Default",
    fullscreenFallback: false,
    fullscreenPending: false
  };

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeToken(value, fallback) {
    const token = String(value || "").replace(/[^A-Za-z0-9_-]/g, "");
    return token || fallback;
  }

  function renderInline(block, preserveBreaks) {
    const spans = Array.isArray(block && block.spans) && block.spans.length
      ? block.spans
      : [{ text: block && block.markdown ? block.markdown : "", marks: [] }];

    return spans.map(function (span) {
      let value = escapeHtml(span && span.text ? span.text : "");
      const marks = Array.isArray(span && span.marks) ? span.marks : [];
      marks.forEach(function (mark) {
        if (mark === "strong") value = "<strong>" + value + "</strong>";
        if (mark === "emphasis") value = "<em>" + value + "</em>";
        if (mark === "strikethrough") value = "<s>" + value + "</s>";
        if (mark === "code") value = "<code>" + value + "</code>";
      });
      return preserveBreaks ? value.replace(/\r?\n/g, "<br>") : value;
    }).join("");
  }

  function renderBlock(block, pov) {
    const kind = String(block && block.kind ? block.kind : "paragraph").toLowerCase();
    const text = renderInline(block, kind !== "paragraph");
    if (!text.trim()) return "";

    if (kind === "message") {
      const metadata = block.metadata || {};
      const direction = String(metadata.direction || "from").toLowerCase() === "to" ? "to" : "from";
      const details = [
        metadata.sender,
        metadata.recipient ? "to " + metadata.recipient : "",
        metadata.time,
        metadata.service
      ].filter(Boolean).map(escapeHtml).join(" · ");
      return "<p class=\"message " + direction + "\">" +
        (details ? "<span class=\"message-meta\">" + details + "</span>" : "") +
        text + "</p>";
    }

    if (kind === "artifact") {
      const metadata = block.metadata || {};
      const type = safeToken(metadata.type, "Document");
      const heading = [metadata.title, metadata.author, metadata.date].filter(Boolean).map(escapeHtml).join(" · ");
      return "<div class=\"artifact artifact-" + type + "\">" +
        (heading ? "<div class=\"artifact-header\">" + heading + "</div>" : "") + text + "</div>";
    }

    if (["display", "epigraph", "verse", "transcript"].indexOf(kind) !== -1) {
      return "<div class=\"special-block " + kind + "\">" + text + "</div>";
    }

    return "<p class=\"narrative\" data-pov=\"" + escapeHtml(pov) + "\">" + text + "</p>";
  }

  function getPov(scene) {
    const metadata = scene && scene.metadata ? scene.metadata : {};
    const fromCharacters = metadata.characters && Array.isArray(metadata.characters.values)
      ? String(metadata.characters.values[0] || "").split(",")[0].trim()
      : "";
    return themes[metadata.pov] ? metadata.pov : (themes[fromCharacters] ? fromCharacters : "Default");
  }

  function renderChapter(payload) {
    const chapter = payload && payload.chapter ? payload.chapter : payload;
    const partition = payload && payload.partition ? payload.partition : {};
    const scenes = Array.isArray(chapter && chapter.scenes) ? chapter.scenes : [];
    if (!scenes.length) throw new Error("This chapter has no scenes to display.");

    const chapterNumber = partition.chapter_number || chapter.number || "";
    const chapterName = chapter.name || (chapter.metadata && chapter.metadata.name) || "Untitled chapter";
    let html = "<header class=\"chapter-intro\"><p class=\"chapter-kicker\">Chapter " +
      escapeHtml(chapterNumber) + "</p><h1 class=\"chapter-title\">" + escapeHtml(chapterName) + "</h1></header>";

    scenes.forEach(function (scene, index) {
      const pov = getPov(scene);
      const blocks = Array.isArray(scene.blocks) ? scene.blocks : [];
      const renderedBlocks = blocks.map(function (block) { return renderBlock(block, pov); }).filter(Boolean).join("");
      if (!renderedBlocks) return;
      const sceneName = scene.name || (scene.metadata && scene.metadata.name) || "Scene " + (index + 1);
      html += "<section class=\"reader-scene\" data-theme=\"" + escapeHtml(pov) + "\"" +
        " aria-label=\"" + escapeHtml(sceneName) + "\"><div class=\"scene-body\">" + renderedBlocks + "</div></section>";
    });

    content.innerHTML = html;
    content.setAttribute("aria-busy", "false");
    return { title: chapterName, scenes: Array.prototype.slice.call(content.querySelectorAll(".reader-scene")) };
  }

  function setTheme(themeName) {
    state.activeTheme = themes[themeName] ? themeName : "Default";
    const palette = themes[state.activeTheme][state.dark ? "dark" : "light"];
    reader.dataset.theme = state.activeTheme;
    reader.style.setProperty("--reader-bg", palette.background);
    reader.style.setProperty("--reader-text", palette.text);
    reader.style.setProperty("--reader-muted", palette.muted);
    reader.style.setProperty("--reader-accent", palette.accent);
  }

  function updateSettings() {
    reader.dataset.mode = state.dark ? "dark" : "light";
    reader.style.setProperty("--reader-font-size", state.fontSize.toFixed(2));
    reader.style.setProperty("--reader-line-height", state.lineHeight.toFixed(2));
    fontSizeLabel.value = Math.round(state.fontSize * 100) + "%";
    fontSizeLabel.textContent = Math.round(state.fontSize * 100) + "%";
    setTheme(state.activeTheme);
    try { localStorage.setItem(storageKey, JSON.stringify(state)); } catch (_) { /* private browsing */ }
  }

  function loadSettings() {
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
      if (saved) {
        state.fontSize = clamp(Number(saved.fontSize) || 1, 0.82, 1.45);
        state.lineHeight = clamp(Number(saved.lineHeight) || 1.55, 1.25, 2.05);
        state.dark = Boolean(saved.dark);
      }
    } catch (_) { /* use defaults */ }
    const params = new URLSearchParams(window.location.search);
    if (params.get("dark") === "1" || params.get("theme") === "dark") state.dark = true;
    updateSettings();
  }

  function setStatus(message, isError) {
    status.textContent = message || "";
    status.dataset.state = isError ? "error" : "";
  }

  function getChapterUrl() {
    const params = new URLSearchParams(window.location.search);
    const requestedSource = params.get("src");
    if (requestedSource) return new URL(requestedSource, window.location.href).href;

    const numberParam = function (value, fallback) {
      const digits = String(value || "").replace(/\D/g, "");
      return (digits || fallback).padStart(2, "0");
    };
    const story = (params.get("story") || "Paragate").replace(/[^A-Za-z0-9_-]/g, "");
    const act = numberParam(params.get("act"), "1");
    const chapter = numberParam(params.get("chapter"), "1");
    return "../ProseMarkWeb/data/content/" + story + "/Chapter_A" + act + "C" + chapter + ".json";
  }

  function setupSceneThemes(scenes) {
    if (!scenes.length) return;
    const applyActiveTheme = function () {
      const marker = window.innerHeight * 0.38;
      let active = scenes[0];
      scenes.forEach(function (scene) {
        if (scene.getBoundingClientRect().top <= marker) active = scene;
      });
      setTheme(active.dataset.theme || "Default");
    };
    let ticking = false;
    window.addEventListener("scroll", function () {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(function () { ticking = false; applyActiveTheme(); });
    }, { passive: true });
    applyActiveTheme();
  }

  async function loadChapter() {
    const chapterUrl = getChapterUrl();
    try {
      const response = await fetch(chapterUrl, { cache: "no-cache" });
      if (!response.ok) throw new Error("Chapter request failed (" + response.status + ").");
      const payload = await response.json();
      const rendered = renderChapter(payload);
      document.title = rendered.title + " · ProseMark Reader";
      setStatus("");
      setupSceneThemes(rendered.scenes);
    } catch (error) {
      content.innerHTML = "";
      content.setAttribute("aria-busy", "false");
      setStatus("Unable to load this chapter. Check the reader URL and make sure the chapter JSON is published alongside it. " + error.message, true);
    }
  }

  function isFullscreen() {
    return Boolean(document.fullscreenElement || document.webkitFullscreenElement || state.fullscreenFallback);
  }

  function syncFullscreenButton() {
    const button = document.querySelector('[data-action="fullscreen"]');
    if (!button) return;
    const active = isFullscreen();
    button.setAttribute("aria-label", active ? "Exit fullscreen" : "Enter fullscreen");
    button.title = active ? "Exit fullscreen" : "Enter fullscreen";
  }

  async function toggleFullscreen() {
    if (state.fullscreenPending) return;
    state.fullscreenPending = true;
    try {
      if (document.fullscreenElement || document.webkitFullscreenElement) {
        const exit = document.exitFullscreen || document.webkitExitFullscreen;
        if (exit) await exit.call(document);
      } else if (state.fullscreenFallback) {
        reader.classList.remove("is-fullscreen");
        state.fullscreenFallback = false;
      } else if (reader.requestFullscreen || reader.webkitRequestFullscreen) {
        const request = reader.requestFullscreen || reader.webkitRequestFullscreen;
        await Promise.race([
          request.call(reader),
          new Promise(function (resolve) { window.setTimeout(resolve, 350); })
        ]);
        if (!document.fullscreenElement && !document.webkitFullscreenElement) {
          state.fullscreenFallback = true;
          reader.classList.add("is-fullscreen");
        }
      } else {
        state.fullscreenFallback = true;
        reader.classList.add("is-fullscreen");
      }
      syncFullscreenButton();
    } catch (error) {
      state.fullscreenFallback = !state.fullscreenFallback;
      reader.classList.toggle("is-fullscreen", state.fullscreenFallback);
      syncFullscreenButton();
      setStatus("Fullscreen is blocked by the host page. Add allowfullscreen to the WordPress iframe.", true);
    } finally {
      state.fullscreenPending = false;
    }
  }

  document.querySelectorAll("[data-action]").forEach(function (button) {
    button.addEventListener("click", function () {
      const action = button.dataset.action;
      if (action === "font-down") state.fontSize = clamp(state.fontSize - 0.08, 0.82, 1.45);
      if (action === "font-up") state.fontSize = clamp(state.fontSize + 0.08, 0.82, 1.45);
      if (action === "spacing-down") state.lineHeight = clamp(state.lineHeight - 0.1, 1.25, 2.05);
      if (action === "spacing-up") state.lineHeight = clamp(state.lineHeight + 0.1, 1.25, 2.05);
      if (action === "theme") state.dark = !state.dark;
      if (action === "fullscreen") { toggleFullscreen(); return; }
      updateSettings();
    });
  });

  document.addEventListener("fullscreenchange", function () {
    syncFullscreenButton();
  });

  loadSettings();
  loadChapter();
}());
