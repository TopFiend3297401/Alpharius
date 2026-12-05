---
name: screen-text
description: Use when a model that cannot see images (a text-only local model, or any agent without vision input) has to check what is on a screen - a web page or game it built, a canvas animation, an app screenshot - for example "does the page look right", "is the button visible", "did the sprite move", "is any text cut off". Turns a page or screenshots into text - DOM elements with positions, colours and measured layout bugs, OCR with positions, colour regions, frame-to-frame motion, and optionally a separate vision model's caption.
license: MIT
---

# Look at a screen without vision

A text-only model cannot read a screenshot. `screen-text` turns a screen into text it can reason
about. Pick the layers by what is on the screen, not all of them: every layer costs context.

## Run it

From any directory (the tool lives in this repository at `projects/screen-text/`):

```
uv run --project <Alpharius>/projects/screen-text screen-text <target> [options]
```

Or, through the exoskeleton MCP server with `EXOSKELETON_SCREEN=1`, call the `look_at_screen` tool.

| Target | What you get by default |
|---|---|
| a `.html` file, or a `http://localhost` URL | `dom,regions` (+ `diff` with `--frames 2+`) |
| one or more image files, in time order | `ocr,regions` (+ `diff` with 2+ images) |

Non-local URLs are refused unless `--allow-remote` is given.

## Layers, and when each one earns its place

| Layer | Use it for | Blind to |
|---|---|---|
| `dom` | anything on a web page: exact text, roles, disabled/checked state, colours, and the flags `TEXT-CLIPPED`, `OVERLAPS`, `LOW-CONTRAST`, `OUTSIDE-VIEWPORT`, page wider than viewport | what a `<canvas>` draws |
| `ocr` | text drawn as pixels: games, canvases, charts, desktop screenshots | colour, shapes |
| `regions` | where the coloured things are: "red 16 cells, top-right" | text |
| `diff` | motion: what changed between frames, which region moved which way | a still frame |
| `grid` | a coarse letter-per-cell picture of the frame | most models read it poorly: prefer `regions` |
| `caption` | a separate vision model's description, when one is reachable (`SCREEN_TEXT_CAPTION_URL`) | it is an opinion, not a measurement |

## Recipes

- **Check a page you built:** `screen-text index.html`. Read every `!` flag first: each is a
  measured layout bug.
- **Check an animation or a game loop:** `screen-text game.html --frames 3 --interval 400`.
  "moved right 12%" is measured from the frames.
- **Check a key does something:** `screen-text game.html --press ArrowRight --frames 2`.
- **Check a canvas game's text and layout:** `--layers ocr,regions`.
- **Screenshots from elsewhere:** `screen-text before.png after.png --layers ocr,regions,diff`.

## Rules

1. Look after every visual change, not once at the end. Looking again is allowed: the
   exoskeleton does not count it as a repeated call.
2. Trust measurements (`dom` flags, positions, `diff`) over impressions. A flag is a measurement, not
   a verdict: `LOW-CONTRAST` on a muted caption may be the design, so fix it when the text matters. If a layer does not
   mention something, it is not evidence that the thing is absent: say "not reported".
3. Fix flagged bugs in the source, then look again to confirm the flag is gone.
