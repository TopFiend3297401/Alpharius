"""Render every fixture once and write each layer's text on its own, so ask.py can mix them.

    uv run --extra web --extra ocr python eval/prepare.py      (from projects/screen-text)

CPU only. Captions are added afterwards by add_captions.py and kept by later runs. Writes eval/out/<fixture>.json: {header, layers: {name: text}, seconds: {name: s}, chars}.
In image mode the DOM is discarded: the tool sees only the frames, as for a game or a desktop app.
"""

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from screen_text.core import LAYERS, build  # noqa: E402
from screen_text.web import render  # noqa: E402


def main():
    spec = json.loads((HERE / "questions.json").read_text())
    out = HERE / "out"
    out.mkdir(exist_ok=True)
    for fx in spec["fixtures"]:
        target = HERE / fx["target"]
        if not target.exists():
            print(f"skip {fx['id']}: {target} missing (eval/real/ is filled by hand, see README)")
            continue
        w, h = (int(v) for v in fx.get("size", "1280x800").split("x"))
        t = time.perf_counter()
        frames, layout, console = render(str(target), fx.get("frames", 1), fx.get("interval", 500), w, h)
        render_s = round(time.perf_counter() - t, 3)
        if fx["mode"] == "image":
            layout, console = None, None
        fdir = out / fx["id"]
        fdir.mkdir(exist_ok=True)
        for i, im in enumerate(frames, 1):
            im.save(fdir / f"frame-{i}.png")
        rec = {"id": fx["id"], "mode": fx["mode"], "render_s": render_s, "layers": {}, "seconds": {}, "chars": {}}
        for layer in LAYERS:
            if layer == "dom" and layout is None:
                continue
            if layer == "diff" and len(frames) < 2:
                continue
            if layer == "caption":
                continue  # eval/add_captions.py captions the saved frames, so every layer sees the same pixels
            text, timing = build(frames, [layer], layout, console)
            header, _, body = text.partition("\n\n")
            rec["header"] = header
            rec["layers"][layer] = body
            rec["seconds"][layer] = timing[layer]
            rec["chars"][layer] = len(body)
        old = out / f"{fx['id']}.json"
        if "caption" not in rec["layers"] and old.exists():  # keep captions from an earlier run
            prev = json.loads(old.read_text())
            for k in ("layers", "seconds", "chars"):
                if "caption" in prev[k]:
                    rec[k]["caption"] = prev[k]["caption"]
        (out / f"{fx['id']}.json").write_text(json.dumps(rec, indent=1))
        print(f"{fx['id']:15s} render {render_s:5.2f}s  " +
              "  ".join(f"{k} {rec['chars'][k]}c/{rec['seconds'][k]}s" for k in rec["layers"]))


if __name__ == "__main__":
    main()
