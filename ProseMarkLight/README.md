# ProseMarkLight

`ProseMarkLight` is the small, single-chapter reader intended for embedding in a WordPress page. It is a static reader with no build step and no dependency on the full ProseMarkWeb application.

It loads one chapter JSON, renders the chapter's ProseMark blocks, and provides only:

- text size controls;
- line-spacing controls;
- light/dark mode;
- fullscreen.

The reader does not request the table of contents, StoryConfig, maps, announcements, profiles, or chapter index. Per-scene POV colors are included as small local presets so the reader can still follow the existing Cody/Katiya/Titus/Jade scene transitions without loading metadata.

There are no runtime package dependencies or remote font requests; the reader uses local system font fallbacks.

The toolbar uses `logo-prosemark.png`, the supplied ProseMark mark, in a compact white tile so it remains readable in both light and dark mode. A small CSS hue shift keeps the teal aligned with the reader palette.

## Local preview

Serve the repository root over HTTP so the chapter JSON can be fetched:

```powershell
python -m http.server 8765
```

Then open:

```text
http://127.0.0.1:8765/ProseMarkLight/?story=Paragate&act=1&chapter=1
```

The default URL is equivalent to `story=Paragate`, `act=1`, and `chapter=1`. A direct JSON URL can be supplied with `src` when the chapter lives elsewhere:

```text
/ProseMarkLight/?src=https%3A%2F%2Fexample.com%2Fchapters%2Fchapter-01.json
```

## WordPress iframe

Use an iframe rather than copying the reader into the WordPress theme. The host page remains independent from reader styles and scripts:

```html
<iframe
  src="https://YOUR-GITHUB-PAGES-DOMAIN/ProseMarkLight/?story=Paragate&amp;act=1&amp;chapter=1"
  title="Read Chapter 1"
  loading="lazy"
  allowfullscreen
  style="display:block;width:100%;height:78vh;min-height:520px;border:0;"
></iframe>
```

The `allowfullscreen` attribute is required for the fullscreen button to work from an embedded reader. If the chapter JSON is served from a different origin, that origin must allow cross-origin `fetch` requests.

## URL options

| Parameter | Default | Purpose |
| --- | --- | --- |
| `story` | `Paragate` | Story folder under `ProseMarkWeb/data/content/` |
| `act` | `1` | Act number used in the chapter filename |
| `chapter` | `1` | Chapter number used in the chapter filename |
| `src` | — | Direct chapter JSON URL; overrides `story`, `act`, and `chapter` |
| `dark` | — | Set `dark=1` to start in dark mode |
