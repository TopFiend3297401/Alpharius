"""screen-text: describe a screen in text for a model without vision.

    screen-text page.html                          # DOM + colour layout
    screen-text game.html --frames 3 --interval 400 --press ArrowRight
    screen-text shot1.png shot2.png --layers ocr,regions,diff
    SCREEN_TEXT_CAPTION_URL=http://127.0.0.1:18493/v1 screen-text shot.png --layers caption,ocr
"""

from __future__ import annotations

import argparse
import json
import sys

from .core import LAYERS, look


def main(argv=None):
    ap = argparse.ArgumentParser(prog="screen-text", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="+", help="one page (.html file or local URL), or image files in time order")
    ap.add_argument("--layers", help=f"comma list from {','.join(LAYERS)} (default: page dom,regions,diff; "
                                     f"image ocr,regions,diff)")
    ap.add_argument("--frames", type=int, default=1, help="page only: screenshots to take (motion needs 2+)")
    ap.add_argument("--interval", type=int, default=500, help="page only: ms between frames")
    ap.add_argument("--press", action="append", default=[], help="page only: key to press before capture (repeatable)")
    ap.add_argument("--click", action="append", default=[], help="page only: CSS selector to click before capture")
    ap.add_argument("--size", default="1280x800", help="page only: viewport WxH")
    ap.add_argument("--cols", type=int, default=48, help="grid width in cells")
    ap.add_argument("--allow-remote", action="store_true", help="allow non-local URLs (off by default)")
    ap.add_argument("--save", help="directory to write the frames to")
    ap.add_argument("--max-chars", type=int, default=12000)
    ap.add_argument("--json", action="store_true", help="print {text, timing} as JSON")
    a = ap.parse_args(argv)
    layers = tuple(x.strip() for x in a.layers.split(",")) if a.layers else None
    if layers:
        bad = [x for x in layers if x not in LAYERS]
        if bad:
            ap.error(f"unknown layer(s) {bad}; choose from {LAYERS}")
    w, h = (int(v) for v in a.size.lower().split("x"))
    actions = [f"click:{c}" for c in a.click] + [f"key:{k}" for k in a.press]
    try:
        text, timing = look(a.targets, layers, a.frames, a.interval, a.cols, w, h, a.allow_remote,
                            actions, a.save, a.max_chars)
    except Exception as e:  # one calm line, readable by a model
        print(f"screen-text could not look: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(json.dumps({"text": text, "timing": timing}) if a.json else text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
