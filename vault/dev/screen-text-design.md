Design note for `projects/screen-text/`: letting a model without vision check what is on a screen.
Working note, 2026-12-05. Roadmap entry: [[roadmap]] P7.

## Why

A text-only local model can build a web page or a canvas game but cannot see whether it looks right,
so it self-certifies ([[failure-taxonomy]], category 7). The first idea was ASCII art of screenshots.
It became a layered tool, with the layers chosen by measuring which ones help a text model answer
questions about known screens.

## Decisions

| # | Decision | Why |
|---|---|---|
| D1 | A separate project with its own `uv` env, a CLI and a library. The exoskeleton gets one thin opt-in tool, `look_at_screen` (`EXOSKELETON_SCREEN=1`), that shells out with `uv run` | Keeps `exoskeleton.py` zero-dependency. Pi registers no tools by design, so the CLI is what Pi and other shells reach |
| D2 | `look_at_screen` is **off by default** | Every listed tool costs prompt tokens on every request. Most tasks have no screen |
| D3 | `look_at_screen` is **exempt from repeat detection** | Looking again after a fix is the point. The edit may come from the harness's own tools, which the server cannot see |
| D4 | Local targets only by default: files, `file://`, `http(s)://localhost`. `--allow-remote` opens it. The exoskeleton refuses `file://` and paths outside the repo | Matches the repo jail; a model has no reason to render the internet |
| D5 | No browser download. Use the newest Playwright-cached `chrome-headless-shell`, then a system Chromium. Launch with the GPU disabled | MEASURED: during a render, no Chromium process held a `/dev/dri` handle. A VRAM before/after was not usable because a live eval was moving it |
| D6 | DOM layer is our own walk with `getBoundingClientRect` and computed style, not Playwright's aria snapshot | MEASURED: `aria_snapshot()` returns `- textbox: query` / `- button "x"`, with no geometry or colour. Overlap, clipping and contrast need both |
| D7 | DOM layer v2: each element names its **box** (nearest ancestor drawn as a panel), and every hex colour carries a colour word | v1 lost "which card is the badge in" (the 4B said Basic was the most popular plan). v2 page score 11/13 to 13/13 |
| D8 | OCR is rapidocr 3.10 (PP-OCRv6 ONNX models ship **inside the wheel**, sha256 checked against PyPI) on onnxruntime CPU | No tesseract binary on Origin, and a system install is Jamie's call. Nothing downloads at first run (checked: no model cache dir appeared) |
| D9 | The colour grid quantises at full resolution, and a non-background colour covering 3 % of a cell wins the cell | Averaging erased 1-2 px plotted lines (the simbio curves vanished) |
| D10 | **`regions`** (a list of colour regions with positions in words) is the default; the **letter `grid` is kept but never default** | Adding the grid to the four layers cost +456 tokens for no measured gain (26/27 both ways). Grid vs regions on their own (5 vs 4) or with OCR (21 vs 22) is inside the noise. Scope: one 48-column encoding, reasoning off, one 4B reader |
| D11 | Defaults: page = `dom,regions` (+`diff` with 2+ frames); **+`ocr` when a canvas, image or video covers 10 % of the viewport**; images = `ocr,regions` (+`diff`) | From the eval below. The canvas rule exists because a canvas game is a page whose DOM says nothing |
| D12 | `caption` is any OpenAI-compatible vision endpoint (`SCREEN_TEXT_CAPTION_URL`), added to pixel defaults **only when configured**, and labelled "an opinion, not a measurement" | Best single layer on pixel-only screens, but 13-28 s a frame on the CPU. Standalone: no dependency on the Let-Loose hub |

## The eval (MEASURED, 2026-12-05)

9 screens, 27 questions, regex-graded. 4 pages (f1 login, f2 pricing, f3 layout bugs, plus the real
simbio page), 4 pixel-only (p1 game, p2 motion, p3 chart, p4 dialog; rendered to PNG, tool sees only
the frames), and the real simbio page again as pixels. Reader: **Qwen3.5-4B Q4_K_M on the CPU**
(llama.cpp CPU build 11808, reasoning off, temperature 0). Raw answers: `projects/screen-text/eval/results/`.

| Mix | All 27 | Pixel 14 | Page 13 | Tokens |
|---|---|---|---|---|
| none | 0 | 0 | 0 | 111 |
| dom | 13 | 0 | 13 | 508 |
| ocr | 17 | 8 | 9 | 382 |
| regions | 4 | 3 | 1 | 310 |
| grid | 5 | 3 | 2 | 557 |
| diff | 4 | 3 | 1 | 183 |
| dom+regions+diff (page default) | 19 | 6 | **13** | 787 |
| ocr+regions+diff (image default) | 22 | **13** | 9 | 666 |
| dom+ocr+regions+diff | **26** | 13 | 13 | 1068 |
| all (adds grid) | 26 | 13 | 13 | 1524 |
| caption | 22 | 12 | 10 | 398 |
| caption+ocr+regions+diff | 26 | **14** | 12 | 963 |
| caption+dom+regions+diff | **27** | 14 | 13 | 1084 |

What it shows:
- **No layer alone is enough; complementary pairs are.** DOM answers pages (13/13) and nothing in
  pixels. OCR answers text. `diff` answers every motion question (4/4) and nothing else.
- **The baseline is honest**: with no description the model said "unknown" 27 of 27 times.
- **The ASCII grid alone answers little** (5/27, the same as regions 4 and diff 4). The original idea is
  worth having only as one layer among others, and the regions list carries the same facts more cheaply.
- **Measured flags beat pixels for layout bugs**: DOM 4/4 on bug questions; OCR + regions 1/4.
- The one miss without a caption (p3: "which quarter has the tallest bar") needs joining a region's
  x position to an OCR label. The 4B did not; the caption did it for it.

Caveats (READ these before quoting the numbers):
- n = 27, one 4B reader, temperature 0, one run each. A difference of 1-2 is noise.
- I wrote the questions and the tool together; the f3 bugs match the flags the DOM layer measures.
  The real page (simbio) is the only screen I did not write.
- The caption came from the **same weights** as the reader (Qwen3.5-4B with its mmproj). A separate
  captioner is the real deployment.
- Two questions were reworded and one regex widened after the first run (grading false negatives,
  e.g. "Ultra-Quiet Mechanic..." is the truncated title). The table is the run after those fixes,
  re-graded with `ask.py --regrade`; the first run is kept as `*.v1-domv1.*`.
- Q&A is a proxy. The real test is the loop: a text-only model builds a page, looks, fixes.

## Flag specificity (MEASURED, 2026-12-05)

Every bug question in the eval has a bug, so the flags were also run over 13 pages that are not
broken: the 8 Coppice Sim reference pages and 5 Certamen mockups. The first version raised 63
flags. Five rules were wrong, and each has a test now (`test_clean_page_raises_no_flags`):

| False positive | Fix |
|---|---|
| `OUTSIDE-VIEWPORT` on everything below the fold | Below the fold is a note, "(below the fold)", not a flag |
| `ZERO-SIZE` / `TEXT-CLIPPED` on screen-reader-only text | Elements 2 px or smaller are dropped, unless they are controls |
| `OVERLAPS` against a full-diagram SVG | Media is never an overlap partner |
| `OVERLAPS` for an inset clear button in a search box | A control wholly inside a form field is skipped. Text overlap uses the drawn text runs, not the block box |
| Colours read wrong from `oklch()` / `color()` | Colours are converted to sRGB by painting a pixel |

After the fixes, the only flags left on those pages are 26 `LOW-CONTRAST` (2.5 and 2.9:1, muted 11-12 px
labels). Those are real WCAG failures, and they may also be deliberate. The skill now says so.
The eval ran on the DOM layer before these fixes; on the eval fixtures the flags are the same.

## GPU readers (MEASURED, 2026-12-06)

`eval/run-gpu.sh` at 06:28-06:38, the same saved layer texts, reasoning off, temperature 0, 4096 tokens.

| Mix | 4B CPU | Qwen3.8-27B Q4_K_M | Qwen4-35B-A3B Q4_K_M |
|---|---|---|---|
| none | 0 | 0 | 1 (a lucky "No" on a yes/no) |
| dom | 13 | 13 | 13 |
| ocr | 17 | 14 | 17 |
| regions | 4 | 8 | 10 |
| grid | 5 | 9 | 10 |
| ocr+regions+diff | 22 | 25 | 24 |
| dom+ocr+regions+diff | 26 | **27** | 24 of 25 answered |
| all | 26 | 27 | 23 of 24 answered |

- **Stronger readers use the colour layers more.** Regions alone went from 4 to 8 to 10. The four-layer mix stays the best value: the grid adds about 450 tokens and nothing on any reader.
- **The 27B closed the bar-chart join** (p3) that the 4B needed a caption for.
- **Qwen4 lost 5 calls, and 58 on a first try** (kept in `results/_engine-died-0635/`). The cause is **lab's VRAM guard, not the eval**. The setup (ctx 81920) had 837 MiB free at READY. VRAM grew while it served until 299 MiB was free, under the 300 MiB guard, and the keeper sent SIGKILL (`local-lab/locallab/engine.py`). The log ends mid-task with no core dump. Both deaths came about 2 min 15 s after start. `ask.py` sends no images. It is the same trap the Coppice arms hit on 2026-12-04.
- **Refill pending:** `ask.py --fill-errors` re-asks only the error rows, at ctx 32768 (reverted after), once the GPU frees.
