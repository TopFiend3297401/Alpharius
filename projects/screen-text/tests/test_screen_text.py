"""Tests for screen-text. `uv run --all-extras python -m unittest discover -s tests` (from projects/screen-text).

Pillow-only layers are tested on synthetic images with known answers. The web and OCR layers are
tested against the real Chromium and the real OCR models when the extras are installed (skipped,
loudly, when not). ask.py is driven end to end against a stub OpenAI-compatible server.
"""

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from screen_text import diff, grid  # noqa: E402
from screen_text.core import look  # noqa: E402
from screen_text.web import TargetRefused, to_url  # noqa: E402

try:
    import playwright  # noqa: F401
    HAVE_WEB = True
except ImportError:
    HAVE_WEB = False
try:
    import rapidocr  # noqa: F401
    HAVE_OCR = True
except ImportError:
    HAVE_OCR = False


def scene(player_x=60):
    im = Image.new("RGB", (800, 600), (20, 26, 60))
    d = ImageDraw.Draw(im)
    d.rectangle([player_x, 480, player_x + 60, 560], fill=(43, 108, 240))
    d.ellipse([660, 70, 740, 150], fill=(229, 57, 53))
    return im


class GridTests(unittest.TestCase):
    def test_regions_name_colour_and_place(self):
        text = grid.grid_text(scene(), show_grid=False)
        self.assertIn("Background: navy", text)
        self.assertRegex(text, r"blue \d+ cells, bottom-left")
        self.assertRegex(text, r"red \d+ cells, top-right")

    def test_thin_line_survives(self):
        # A 2 px green line on white must show up: a plain average would wash it out.
        im = Image.new("RGB", (1280, 800), "white")
        ImageDraw.Draw(im).line([(100, 400), (1100, 400)], fill=(40, 160, 70), width=2)
        g = grid.cell_grid(im)
        self.assertTrue(any("g" in row for row in g), "the green line vanished from the grid")

    def test_blank_frame_has_only_background(self):
        text = grid.grid_text(Image.new("RGB", (640, 480), "white"), show_grid=False)
        self.assertIn("Background: white (100% of the frame)", text)
        self.assertNotIn("Colour regions", text)

    def test_grid_rows_follow_aspect(self):
        g = grid.cell_grid(Image.new("RGB", (800, 600), "white"), cols=40)
        self.assertEqual(len(g[0]), 40)
        self.assertEqual(len(g), 15)  # 40 * 600/800 / 2


class DiffTests(unittest.TestCase):
    def test_motion_direction(self):
        text = diff.diff_text([scene(60), scene(260)])
        self.assertIn("blue region", text)
        self.assertRegex(text, r"blue region \(\d+ cells\) moved right")
        self.assertNotIn("red region", text)  # the enemy did not move

    def test_no_change(self):
        self.assertIn("no visible change", diff.diff_text([scene(), scene()]))

    def test_one_frame(self):
        self.assertIn("Only one frame", diff.diff_text([scene()]))


class UrlPolicyTests(unittest.TestCase):
    def test_remote_refused_by_default(self):
        with self.assertRaises(TargetRefused):
            to_url("https://example.com/")

    def test_remote_allowed_when_asked(self):
        self.assertEqual(to_url("https://example.com/", allow_remote=True), "https://example.com/")

    def test_localhost_allowed(self):
        self.assertEqual(to_url("http://127.0.0.1:8000/x"), "http://127.0.0.1:8000/x")

    def test_other_scheme_refused(self):
        with self.assertRaises(TargetRefused):
            to_url("javascript:alert(1)")

    def test_missing_file_refused(self):
        with self.assertRaises(TargetRefused):
            to_url("/nonexistent/page.html")


class ImageLookTests(unittest.TestCase):
    def test_images_in_time_order(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d, "a.png"), Path(d, "b.png")
            scene(60).save(a)
            scene(260).save(b)
            text, timing = look([str(a), str(b)], layers=("regions", "diff"))
            self.assertIn("2 frame(s)", text)
            self.assertIn("moved right", text)
            self.assertIn("total", timing)

    def test_unknown_layer_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            a = Path(d, "a.png")
            scene().save(a)
            with self.assertRaises(ValueError):
                look([str(a)], layers=("xray",))


@unittest.skipUnless(HAVE_WEB, "web extra not installed: page tests SKIPPED")
class PageTests(unittest.TestCase):
    """Real headless Chromium on the eval fixtures."""

    FX = ROOT / "eval" / "fixtures"

    def test_dom_flags_measured_bugs(self):
        text, _ = look([str(self.FX / "f3-bugs.html")], layers=("dom",))
        self.assertIn("wider than the viewport", text)
        self.assertRegex(text, r'Ultra-Quiet.*TEXT-CLIPPED')
        self.assertIn('OVERLAPS "Buy now"', text)
        self.assertRegex(text, r'"Offer ends Friday".*LOW-CONTRAST')

    def test_dom_state_and_colour(self):
        text, _ = look([str(self.FX / "f1-login.html")], layers=("dom",))
        self.assertRegex(text, r'button "Sign in" disabled')
        self.assertIn("on #dc2626", text)
        self.assertIn("sam@example.com", text)

    def test_canvas_motion_from_frames(self):
        text, _ = look([str(self.FX / "p2-motion.html")], layers=("diff",), frames=3, interval_ms=400,
                       width=800, height=600)
        self.assertRegex(text, r"green region \(\d+ cells\) moved right")
        self.assertRegex(text, r"red region \(\d+ cells\) moved up")

    def test_key_press_reaches_page(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "k.html")
            p.write_text("<body style='margin:0'><p id=o>waiting</p><script>"
                         "addEventListener('keydown',e=>o.textContent='pressed '+e.key)</script></body>")
            text, _ = look([str(p)], layers=("dom",), actions=["key:ArrowRight"])
            self.assertIn('"pressed ArrowRight"', text)

    def test_clean_page_raises_no_flags(self):
        # The false positives found on real pages: screen-reader-only text, an inset clear button,
        # content below the fold, oklch() colours, text on a gradient.
        html = """<body style='margin:0;font:16px sans-serif'>
          <span style='position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)'>Sort by</span>
          <div style='position:relative;width:300px'><input value='query' style='width:300px'>
            <button style='position:absolute;right:4px;top:2px'>x</button></div>
          <p style='color:oklch(0.25 0.02 250)'>Dark slate text</p>
          <p style='background:linear-gradient(#000,#333);color:#fff'>On a gradient</p>
          <div style='height:2000px'></div><p>Footer far below</p></body>"""
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "clean.html")
            p.write_text(html)
            text, _ = look([str(p)], layers=("dom",))
        self.assertNotIn(" !", text, text)
        self.assertNotIn("Sort by", text)
        self.assertIn('"Footer far below" (below the fold)', text)
        self.assertRegex(text, r'"Dark slate text": .*text #[0-9a-f]{6} (black|dark grey|navy)')
        self.assertIn("on an image or gradient", text)

    def test_big_canvas_page_gets_ocr_by_default(self):
        text, _ = look([str(self.FX / "p1-game.html")], width=800, height=600)
        self.assertIn("## Text on screen (OCR", text)
        self.assertIn("SCORE 120", text)

    def test_plain_page_default_has_no_ocr(self):
        text, _ = look([str(self.FX / "f1-login.html")])
        self.assertNotIn("## Text on screen (OCR", text)

    def test_remote_page_refused(self):
        with self.assertRaises(TargetRefused):
            look(["https://example.com/"])


@unittest.skipUnless(HAVE_OCR, "ocr extra not installed: OCR tests SKIPPED")
class OcrTests(unittest.TestCase):
    def test_reads_text_with_position(self):
        from screen_text.ocr import ocr_text
        im = Image.new("RGB", (800, 600), "white")
        d = ImageDraw.Draw(im)
        from PIL import ImageFont
        try:
            font = ImageFont.load_default(size=40)
        except TypeError:  # older Pillow
            font = ImageFont.load_default()
        d.text((40, 30), "SCORE 120", fill="black", font=font)
        d.text((500, 520), "GAME OVER", fill="black", font=font)
        text = ocr_text(im)
        self.assertRegex(text, r'"SCORE 120" top-left')
        self.assertRegex(text, r'"GAME OVER" bottom-right')

    def test_blank_image(self):
        from screen_text.ocr import ocr_text
        self.assertEqual(ocr_text(Image.new("RGB", (400, 300), "white")), "OCR found no text.")


class StubModel(http.server.BaseHTTPRequestHandler):
    """Answers '120' when the prompt contains the score line, else 'unknown'. Records requests."""

    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        StubModel.seen.append(body)
        user = body["messages"][-1]["content"]
        if isinstance(user, list):  # a caption request: image part + text part
            img = next(c for c in user if c["type"] == "image_url")["image_url"]["url"]
            ans = "A navy screen with a blue rectangle." if img.startswith("data:image/png;base64,") else "bad image"
            user = ""
        else:
            ans = None
        ans = ans or ("The score is 120." if ("SCORE 120" in user and "score" in user.split("Question:")[-1].lower()) \
            else "<think>hmm</think>unknown")
        finish = "stop"
        if "Which colour" in user.split("Question:")[-1] or "What colour" in user.split("Question:")[-1]:
            ans, finish = "<think>still thinking about colours", "length"  # a reasoning model out of tokens
        out = json.dumps({"choices": [{"message": {"content": ans}, "finish_reason": finish}],
                          "usage": {"prompt_tokens": len(user) // 4}})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(out.encode())

    def log_message(self, *a):
        pass


class CaptionTests(unittest.TestCase):
    def test_caption_through_an_endpoint(self):
        from screen_text.caption import caption_text
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StubModel)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            os.environ["SCREEN_TEXT_CAPTION_URL"] = f"http://127.0.0.1:{srv.server_port}/v1"
            text = caption_text(scene())
            self.assertIn("opinion, not a measurement", text)
            self.assertIn("blue rectangle", text)
        finally:
            os.environ.pop("SCREEN_TEXT_CAPTION_URL", None)
            srv.shutdown()
            srv.server_close()

    def test_no_captioner_is_a_clear_error(self):
        from screen_text.caption import CaptionUnavailable, caption
        os.environ.pop("SCREEN_TEXT_CAPTION_URL", None)
        with self.assertRaises(CaptionUnavailable):
            caption(scene())


class AskDryRun(unittest.TestCase):
    """ask.py end to end against a stub server: request shape, mixing, grading, the summary file."""

    def test_end_to_end(self):
        out = ROOT / "eval" / "out" / "p1-game.json"
        if not out.exists():
            self.skipTest("run eval/prepare.py first: eval/out/p1-game.json missing (SKIPPED)")
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StubModel)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        label = "stub-dry-run"
        try:
            r = subprocess.run([sys.executable, str(ROOT / "eval" / "ask.py"), "--url",
                                f"http://127.0.0.1:{srv.server_port}/v1", "--label", label, "--no-think",
                                "--fixtures", "p1-game", "--mixes", "none,ocr,regions"],
                               capture_output=True, text=True, timeout=60)
            # The colour question comes back empty and cut off: an error row and exit 1, never a "fail".
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("call(s) failed", r.stderr)
            s = json.loads((ROOT / "eval" / "results" / f"{label}.summary.json").read_text())
            # Only the OCR mix carries "SCORE 120", so exactly one question passes, in that mix.
            self.assertEqual(s["overall"]["ocr"], [1, 3])
            self.assertEqual(s["overall"]["none"], [0, 3])
            self.assertEqual(s["overall"]["regions"], [0, 3])
            self.assertEqual(s["errors"], 3)  # one colour question x three mixes
            self.assertEqual(len(StubModel.seen), 9)
            self.assertEqual(StubModel.seen[0]["chat_template_kwargs"], {"enable_thinking": False})
            self.assertEqual(StubModel.seen[0]["temperature"], 0)
        finally:
            srv.shutdown()
            srv.server_close()
            for suffix in (".summary.json", ".raw.jsonl"):
                (ROOT / "eval" / "results" / f"{label}{suffix}").unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
