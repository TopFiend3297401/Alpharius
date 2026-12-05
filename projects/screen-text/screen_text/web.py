"""Render a local page (or an allowed URL) headless into frames, and read its layout from the DOM.

Optional: needs the `web` extra (playwright) and a Chromium already on disk. No browser is
downloaded: the newest Playwright-cached headless shell is used, else a system Chromium, else
$SCREEN_TEXT_CHROME. The GPU is disabled so a render never takes VRAM from a running eval.
"""

from __future__ import annotations

import glob
import io
import os
import shutil
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image

from .grid import NAME, nearest, pct, zone


def _named(h):
    """'#7c3aed' -> '#7c3aed purple': a small model reads a colour word more reliably than hex."""
    if not h:
        return h
    return f"{h} {NAME[nearest((int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)))]}"

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


class WebUnavailable(RuntimeError):
    pass


class TargetRefused(ValueError):
    pass


def find_chrome() -> str:
    env = os.environ.get("SCREEN_TEXT_CHROME")
    if env:
        return env
    cache = os.path.expanduser("~/.cache/ms-playwright")
    shells = sorted(glob.glob(f"{cache}/chromium_headless_shell-*/chrome-*/chrome-headless-shell"),
                    key=lambda p: int(p.split("chromium_headless_shell-")[1].split("/")[0]))
    if shells:
        return shells[-1]
    for name in ("chromium-browser", "chromium", "google-chrome"):
        p = shutil.which(name)
        if p:
            return p
    raise WebUnavailable("No Chromium found. Set SCREEN_TEXT_CHROME to a Chromium or headless-shell binary.")


def to_url(target: str, allow_remote: bool = False) -> str:
    """A file path becomes a file:// URL. A URL must be local unless allow_remote is set."""
    if "://" not in target:
        p = Path(target).resolve()
        if not p.is_file():
            raise TargetRefused(f"'{target}' is not a file.")
        return p.as_uri()
    u = urlparse(target)
    if u.scheme == "file":
        return target
    if u.scheme not in ("http", "https"):
        raise TargetRefused(f"Only file, http and https targets are allowed, not '{u.scheme}'.")
    if u.hostname not in LOCAL_HOSTS and not allow_remote:
        raise TargetRefused(f"'{u.hostname}' is not a local address. Local pages only, unless --allow-remote is given.")
    return target


# Visible elements that carry text, take input, or draw pixels. Geometry and computed style come
# from the browser itself, so overlap, clipping and contrast are measured, not guessed.
LAYOUT_JS = r"""
(maxItems) => {
  const vw = innerWidth, vh = innerHeight;
  const out = [], els = [];
  const interactive = new Set(['A','BUTTON','INPUT','SELECT','TEXTAREA','SUMMARY','LABEL']);
  const media = new Set(['CANVAS','IMG','SVG','VIDEO','IFRAME']);
  // Computed colours can come back as rgb(), oklch(), color(display-p3 ...): let the browser
  // convert any of them to sRGB by painting one pixel.
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', {willReadFrequently: true});
  const rgb = s => { if (!s) return null; cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = s;
                     cx.fillRect(0, 0, 1, 1); const d = cx.getImageData(0, 0, 1, 1).data;
                     return [d[0], d[1], d[2], d[3] / 255]; };
  const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v/12.92 : ((v+0.055)/1.055)**2.4; };
                     return 0.2126*f(c[0]) + 0.7152*f(c[1]) + 0.0722*f(c[2]); };
  // The first opaque background up the tree; null when an image or gradient comes first (contrast unknown).
  const bgOf = el => { for (let e = el; e; e = e.parentElement) { const c = getComputedStyle(e);
                        if (c.backgroundImage && c.backgroundImage !== 'none') return null;
                        const b = rgb(c.backgroundColor); if (b && b[3] > 0.5) return b; } return [255,255,255]; };
  const hex = c => '#' + c.slice(0,3).map(v => Math.round(v).toString(16).padStart(2,'0')).join('');
  // A "box" is the nearest ancestor drawn as a panel: a border, a shadow, or a background that
  // differs from its parent's. Items name their box, so a model can tell which card a price is in.
  const boxes = [], boxId = new Map();
  const boxOf = el => {
    for (let e = el.parentElement; e && e !== document.body && e !== document.documentElement; e = e.parentElement) {
      if (boxId.has(e)) return boxId.get(e);
      const c = getComputedStyle(e);
      const bw = parseFloat(c.borderTopWidth) + parseFloat(c.borderLeftWidth);
      const bgc = rgb(c.backgroundColor), own = bgc && bgc[3] > 0.5 ? hex(bgc) : null;
      const pb = e.parentElement ? bgOf(e.parentElement) : null, parentBg = pb ? hex(pb) : null;
      if ((bw > 0 && c.borderTopStyle !== 'none') || c.boxShadow !== 'none' || (own && own !== parentBg)) {
        const r = e.getBoundingClientRect();
        if (r.width < 8 || r.height < 8) continue;
        const id = boxes.length + 1;
        boxes.push({id, x: r.left, y: r.top, w: r.width, h: r.height, bg: own,
                    border: bw > 0 && c.borderTopStyle !== 'none' ? c.borderTopWidth + ' ' + hex(rgb(c.borderTopColor)) : null,
                    shadow: c.boxShadow !== 'none'});
        boxId.set(e, id);
        return id;
      }
    }
    return null;
  };
  const ownText = el => [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(' ').replace(/\s+/g,' ').trim();
  for (const el of document.querySelectorAll('body *')) {
    const tag = el.tagName.toUpperCase();
    if (['SCRIPT','STYLE','NOSCRIPT','TEMPLATE','HEAD','META','LINK','OPTION'].includes(tag)) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || +cs.opacity === 0) continue;
    const r = el.getBoundingClientRect();
    const text = ownText(el);
    const isI = interactive.has(tag) || el.getAttribute('role') === 'button' || el.onclick;
    const isM = media.has(tag);
    if (!text && !isI && !isM) continue;
    const flags = [];
    let fold = false;
    if (r.width <= 2 || r.height <= 2) {
      if (!isI) continue;  // visually hidden on purpose (screen-reader text); a hidden control is a bug
      flags.push('ZERO-SIZE');
    }
    if (r.right < 0 || r.bottom < 0 || r.left > vw) flags.push('OUTSIDE-VIEWPORT');
    else if (r.top > vh) fold = true;  // below the fold: normal on a long page, not a bug
    else if (r.left < 0 || r.right > vw + 1) flags.push('CUT-OFF-SIDEWAYS');
    if ((cs.overflow + cs.overflowX + cs.overflowY).includes('hidden') || cs.textOverflow === 'ellipsis') {
      if (el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1) flags.push('TEXT-CLIPPED');
    }
    let fg = rgb(cs.color), bg = bgOf(el), contrast = null;
    if (text && fg && bg) { const a = lum(fg), b = lum(bg); contrast = (Math.max(a,b)+0.05)/(Math.min(a,b)+0.05);
                      if (contrast < 3) flags.push('LOW-CONTRAST ' + contrast.toFixed(1)); }
    let label = text;
    if (!label) label = el.getAttribute('aria-label') || el.getAttribute('alt') || el.getAttribute('placeholder') ||
                        el.getAttribute('title') || el.value || '';
    if (tag === 'SELECT' && el.selectedOptions[0]) label = (label ? label + ' = ' : '') + el.selectedOptions[0].text;
    else if (tag === 'INPUT' && el.value && label !== el.value) label += ' = ' + el.value;
    const role = el.getAttribute('role') || (tag === 'INPUT' ? 'input:' + (el.type || 'text') : tag.toLowerCase());
    // Overlap is judged on what is drawn: a text element's own text runs, not its (often much
    // wider) block box; a control's whole box.
    let c = r;
    if (text && !isI) {
      const rg = document.createRange(); let u = null;
      for (const n of el.childNodes) if (n.nodeType === 3 && n.textContent.trim()) {
        rg.selectNodeContents(n); const b = rg.getBoundingClientRect();
        u = u ? {left: Math.min(u.left, b.left), top: Math.min(u.top, b.top), right: Math.max(u.right, b.right), bottom: Math.max(u.bottom, b.bottom)}
              : {left: b.left, top: b.top, right: b.right, bottom: b.bottom};
      }
      if (u) c = {...u, width: u.right - u.left, height: u.bottom - u.top};
    }
    els.push({el, r: c, field: ['INPUT','TEXTAREA','SELECT'].includes(tag)});
    out.push({role, label: String(label).slice(0, 80), x: r.left, y: r.top, w: r.width, h: r.height,
              fg: fg ? hex(fg) : null, bg: bg ? hex(bg) : null, fold, media: isM, size: cs.fontSize, weight: cs.fontWeight,
              disabled: !!el.disabled, checked: el.checked === true, flags, box: boxOf(el)});
  }
  // Overlap between interactive or text boxes that are not nested in each other.
  // Skipped: media (a canvas or svg under labels is usually the design), and a control lying wholly
  // inside a form field (an inset clear button or icon). Anything else covering text is reported.
  const inside = (p, q) => p.left >= q.left - 4 && p.right <= q.right + 4 && p.top >= q.top - 4 && p.bottom <= q.bottom + 4;
  const nOver = new Array(els.length).fill(0);
  for (let i = 0; i < els.length; i++) for (let j = i + 1; j < els.length; j++) {
    const a = els[i], b = els[j];
    if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
    if (out[i].media || out[j].media || !out[i].label || !out[j].label) continue;
    if ((b.field && inside(a.r, b.r)) || (a.field && inside(b.r, a.r))) continue;
    const ix = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
    const iy = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
    if (ix > 2 && iy > 2) { const s = Math.min(a.r.width*a.r.height, b.r.width*b.r.height);
      if (s > 0 && ix*iy / s > 0.2 && ++nOver[i] <= 3) out[i].flags.push('OVERLAPS "' + out[j].label.slice(0,30) + '"'); }
  }
  const de = document.documentElement;
  return {title: document.title, vw, vh, docW: de.scrollWidth, docH: de.scrollHeight,
          items: out.slice(0, maxItems), total: out.length, boxes};
}
"""


def layout_text(info: dict) -> str:
    vw, vh = info["vw"], info["vh"]
    lines = [f'Page "{info["title"]}", viewport {vw}x{vh}, document {info["docW"]}x{info["docH"]}.']
    if info["docW"] > vw + 1:
        lines.append(f"WARNING: the page is wider than the viewport by {info['docW'] - vw}px (horizontal scroll).")
    boxes = info.get("boxes") or []
    if boxes:
        lines.append("Boxes (panels drawn with a border, shadow or their own background):")
        for b in boxes[:30]:
            look = ", ".join(x for x in (f"border {b['border'][:-7]}{_named(b['border'][-7:])}" if b["border"] else "",
                                         f"background {_named(b['bg'])}" if b["bg"] else "",
                                         "shadow" if b["shadow"] else "") if x)
            lines.append(f"- box {b['id']}: {zone(min(max((b['x'] + b['w'] / 2) / vw, 0), 1), min(max((b['y'] + b['h'] / 2) / vh, 0), 1))}, "
                         f"x {pct(b['x'] / vw)} y {pct(b['y'] / vh)} w {pct(b['w'] / vw)} h {pct(b['h'] / vh)}, {look}")
    lines.append("Elements in page order (x is across, y is down, as % of the viewport):")
    for it in info["items"]:
        cx, cy = (it["x"] + it["w"] / 2) / vw, (it["y"] + it["h"] / 2) / vh
        label = f' "{it["label"]}"' if it["label"] else ""
        state = (" disabled" if it["disabled"] else "") + (" checked" if it["checked"] else "")
        bg = _named(it["bg"]) if it["bg"] else "an image or gradient"
        colour = f" text {_named(it['fg'])} on {bg}" if it["fg"] and it["label"] else f" bg {bg}"
        where = f" [in box {it['box']}]" if it.get("box") else ""
        if it.get("fold"):
            where += " (below the fold)"
        flags = (" !" + ", ".join(it["flags"])) if it["flags"] else ""
        lines.append(f"- {it['role']}{label}{state}{where}: {zone(min(max(cx, 0), 1), min(max(cy, 0), 1))}, "
                     f"x {pct(it['x'] / vw)} y {pct(it['y'] / vh)} w {pct(it['w'] / vw)} h {pct(it['h'] / vh)},"
                     f"{colour}, {it['size']}{flags}")
    if info["total"] > len(info["items"]):
        lines.append(f"[{info['total'] - len(info['items'])} more elements not shown]")
    return "\n".join(lines)


def render(target: str, frames: int = 1, interval_ms: int = 500, width: int = 1280, height: int = 800,
           wait_ms: int = 300, allow_remote: bool = False, max_items: int = 120, actions=None):
    """Returns (list of PIL frames, layout dict, console messages)."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:  # pragma: no cover
        raise WebUnavailable("Page rendering is not installed: run `uv sync --extra web` in projects/screen-text.") from e
    url = to_url(target, allow_remote)
    shots, console = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=find_chrome(), headless=True,
                                    args=["--disable-gpu", "--disable-gpu-compositing", "--use-gl=disabled"])
        try:
            page = browser.new_page(viewport={"width": width, "height": height})
            page.on("console", lambda m: console.append(f"{m.type}: {m.text}"[:200]) if m.type in ("error", "warning") else None)
            page.on("pageerror", lambda e: console.append(f"uncaught: {e}"[:200]))
            page.goto(url, wait_until="load", timeout=15000)
            page.wait_for_timeout(wait_ms)
            for a in actions or []:
                kind, _, arg = a.partition(":")
                if kind == "key":
                    page.keyboard.press(arg)
                elif kind == "click":
                    page.click(arg, timeout=3000)
                elif kind == "wait":
                    page.wait_for_timeout(int(arg))
            info = page.evaluate(LAYOUT_JS, max_items)
            for i in range(frames):
                if i:
                    page.wait_for_timeout(interval_ms)
                shots.append(Image.open(io.BytesIO(page.screenshot())).convert("RGB"))
        finally:
            browser.close()
    return shots, info, console
