# screen-text

Screen-to-text for models without vision. A text-only model working through a harness can check
what is on a screen (a page it built, a canvas game, an app screenshot) from a text report:

| Layer | Source | Cost |
|---|---|---|
| `dom` | the page's own DOM in headless Chromium: text, role, state, position, colour (hex plus a colour word), the panel ("box") each element sits in, and **measured** flags: `TEXT-CLIPPED`, `OVERLAPS`, `LOW-CONTRAST`, `OUTSIDE-VIEWPORT`, `CUT-OFF-SIDEWAYS`, page wider than the viewport, console errors | ~0.6 s render, no model |
| `ocr` | text in the pixels, with positions (rapidocr, PP-OCR ONNX models shipped in the wheel, CPU) | 0.2-1 s a frame |
| `regions` | connected regions of one named colour, with position in words and % ("red 16 cells, top-right") | ~10 ms |
| `grid` | the same colour grid as one letter per cell (kept for comparison; see the eval) | ~10 ms |
| `diff` | what changed between frames, and which colour region moved which way and how far | ~30 ms |
| `caption` | a separate vision model's description, from any OpenAI-compatible endpoint (`SCREEN_TEXT_CAPTION_URL`) | seconds to minutes on a CPU |

Defaults: a page gets `dom,regions` (+`diff` with 2+ frames, +`ocr` when a canvas, image or video
covers 10 % of the viewport); images get `ocr,regions` (+`diff`). Pixel content also gets `caption`
when `SCREEN_TEXT_CAPTION_URL` is set. The eval below is what chose them: on a 4B text model,
`dom+ocr+regions+diff` answered 26 of 27 questions; no single non-caption layer got more than 17
(a caption alone got 22).

## Install and run

```bash
cd projects/screen-text
uv sync --all-extras            # 535 MB venv: Pillow, playwright (driver only), rapidocr + onnxruntime
uv run screen-text eval/fixtures/f3-bugs.html
uv run screen-text eval/fixtures/p2-motion.html --frames 3 --interval 400
uv run screen-text game.html --press ArrowRight --frames 2
uv run screen-text a.png b.png --layers ocr,regions,diff
uv run python -m unittest discover -s tests     # 27 tests: real Chromium, real OCR, a stub model server
```

- **No browser is downloaded.** It uses the newest Playwright-cached `chrome-headless-shell`, else a
  system Chromium, else `$SCREEN_TEXT_CHROME`. The browser runs with the GPU disabled. During a render, no Chromium process held a `/dev/dri` handle
  (measured).
- **Local targets only by default.** Files, `file://`, and `http(s)://localhost|127.0.0.1`. Anything
  else needs `--allow-remote`.
- **Through the exoskeleton:** `EXOSKELETON_SCREEN=1` lists the `look_at_screen` tool in
  `../exoskeleton-mcp/`. It stays zero-dependency and shells out to this project with `uv run`.
- **Pi, DeepSeek Harness, anything with a shell:** call the CLI. The skill is `../../skills/screen-text/`.
- **Captioner on the CPU** (no new download if the Qwen3.5-4B GGUF and its mmproj are on disk):
  `llama-server -m Qwen3.5-4B-Q4_K_M.gguf --mmproj mmproj-Qwen3.5-4B-BF16.gguf -ngl 0 --port 18493`
  from a CPU-only llama.cpp build, then `SCREEN_TEXT_CAPTION_URL=http://127.0.0.1:18493/v1`.

## The eval

`eval/` holds 9 known screens and 27 questions with regex grading. 4 screens are pages (the DOM is
available), 4 are pixel-only (the page is rendered to PNG and the tool sees only the frames, as for
a game or a desktop app), and one real model-built page (Coppice's simbio reference, gitignored,
copied in by hand) is run both ways. Question kinds: text, state, colour, position, layout bug, motion.

```bash
uv run python eval/prepare.py                                   # CPU: render, write every layer
python3 eval/ask.py --url http://127.0.0.1:18493/v1 --label NAME --no-think
eval/run-gpu.sh                                                  # the GPU models, via lab, when the GPU is free
```

Results: `eval/results/*.summary.json`; the findings and decisions are in
`../../vault/dev/screen-text-design.md`.
