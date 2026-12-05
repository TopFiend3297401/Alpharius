"""Add the caption layer to eval/out/*.json from the frames prepare.py saved (the last frame).

    SCREEN_TEXT_CAPTION_URL=http://127.0.0.1:18493/v1 uv run python eval/add_captions.py
"""

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from PIL import Image  # noqa: E402

from screen_text.caption import caption_text  # noqa: E402


def main():
    for p in sorted((HERE / "out").glob("*.json")):
        rec = json.loads(p.read_text())
        frames = sorted((HERE / "out" / rec["id"]).glob("frame-*.png"), key=lambda f: int(f.stem.split("-")[1]))
        t = time.perf_counter()
        text = "## Caption (last frame)\n" + caption_text(Image.open(frames[-1]))
        rec["layers"]["caption"] = text
        rec["seconds"]["caption"] = round(time.perf_counter() - t, 2)
        rec["chars"]["caption"] = len(text)
        p.write_text(json.dumps(rec, indent=1))
        print(f"{rec['id']:15s} caption {rec['chars']['caption']}c in {rec['seconds']['caption']}s")


if __name__ == "__main__":
    main()
