from __future__ import annotations

import base64
import io
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from mimic.bridge import BridgeError, call

GROUP = "Mimic"
STEP_DELAY = float(os.environ.get("MIMIC_STEP_DELAY") or 0)


class ActionError(Exception):
    pass


def js(body: str, args: Any = None) -> str:
    return f"(() => {{ const ARGS = {json.dumps(args, ensure_ascii=False)}; {body} }})()"


DEEP = r"""
const deepRoots = () => {
  const roots = [document];
  for (let i = 0; i < roots.length; i++)
    for (const e of roots[i].querySelectorAll('*')) if (e.shadowRoot) roots.push(e.shadowRoot);
  return roots;
};
const byRef = (ref) => {
  for (const r of deepRoots()) { const el = r.querySelector(`[data-mimic-ref="${ref}"]`); if (el) return el; }
  return null;
};
"""

SNAPSHOT_JS = DEEP + r"""
const [maxText, maxEls] = ARGS;
const SEL = 'a[href],button,input,textarea,select,summary,label,[role=button],[role=link],[role=tab],[role=menuitem],' +
  '[role=menuitemcheckbox],[role=menuitemradio],[role=checkbox],[role=radio],[role=switch],[role=option],' +
  '[role=combobox],[role=textbox],[role=searchbox],[role=slider],[contenteditable=""],[contenteditable=true],' +
  '[onclick],[tabindex]:not([tabindex="-1"]),[aria-haspopup],[aria-controls]';
const pointerish = (e) => {
  if (e.closest(SEL) || e.children.length > 3) return false;
  const p = e.parentElement;
  return getComputedStyle(e).cursor === 'pointer' && !(p && getComputedStyle(p).cursor === 'pointer');
};
const shown = (e) => {
  const r = e.getBoundingClientRect();
  if (r.width < 1 || r.height < 1) return false;
  const s = getComputedStyle(e);
  return s.visibility !== 'hidden' && s.display !== 'none' && Number(s.opacity) > 0.02;
};
const clip = (s, n) => { s = String(s || '').replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n - 1) + '…' : s; };
const name = (e) => {
  const a = e.getAttribute('aria-label'); if (a) return a;
  const lb = e.getAttribute('aria-labelledby');
  if (lb) { const t = lb.split(/\s+/).map((id) => document.getElementById(id)?.innerText || '').join(' ').trim(); if (t) return t; }
  if (e.labels && e.labels.length) { const t = [...e.labels].map((l) => l.innerText).join(' ').trim(); if (t) return t; }
  const tag = e.tagName.toLowerCase();
  if (tag !== 'input' && tag !== 'textarea' && tag !== 'select') { const t = (e.innerText || '').trim(); if (t) return t; }
  return e.getAttribute('placeholder') || e.getAttribute('title') || e.getAttribute('alt') ||
    e.querySelector?.('img[alt]')?.alt || e.getAttribute('name') || '';
};
window.__mimicSeq = window.__mimicSeq || 0;
const seen = new Set(), out = [];
const candidates = [];
for (const root of deepRoots()) {
  for (const e of root.querySelectorAll(SEL)) candidates.push(e);
  for (const e of root.querySelectorAll('div,span,li,img,svg,i')) if (pointerish(e)) candidates.push(e);
}
for (const e of candidates) {
  if (seen.has(e)) continue;
  seen.add(e);
  const tag = e.tagName.toLowerCase(), type = (e.getAttribute('type') || '').toLowerCase();
  if (tag === 'input' && type === 'hidden') continue;
  const isFile = tag === 'input' && type === 'file';
  if (!isFile && !shown(e)) continue;
  if (tag === 'label' && !name(e)) continue;
  if (e.closest('#__mimic-outline')) continue;
  let ref = e.getAttribute('data-mimic-ref');
  if (!ref) { ref = String(++window.__mimicSeq); e.setAttribute('data-mimic-ref', ref); }
  const b = e.getBoundingClientRect();
  const item = { ref: Number(ref), tag, role: e.getAttribute('role') || '', name: clip(name(e), 80),
    inView: b.bottom > 0 && b.top < innerHeight && b.right > 0 && b.left < innerWidth };
  if (type) item.type = type;
  if (isFile) { item.file = true; item.hidden = !shown(e); item.multiple = e.multiple; }
  if (tag === 'input' || tag === 'textarea') { if (!['checkbox', 'radio', 'file'].includes(type)) item.value = clip(e.value, 60); }
  if (e.isContentEditable && tag !== 'input' && tag !== 'textarea') item.value = clip(e.innerText, 60);
  if (type === 'checkbox' || type === 'radio') item.checked = e.checked;
  const ac = e.getAttribute('aria-checked'); if (ac) item.checked = ac === 'true';
  const ae = e.getAttribute('aria-expanded'); if (ae) item.expanded = ae === 'true';
  if (tag === 'select') { item.value = clip(e.options[e.selectedIndex]?.text, 40);
    item.options = [...e.options].slice(0, 15).map((o) => clip(o.text, 30)); }
  if (e.disabled || e.getAttribute('aria-disabled') === 'true') item.disabled = true;
  if (tag === 'a') item.href = clip(e.getAttribute('href'), 80);
  out.push(item);
}
out.sort((a, b) => (b.inView - a.inView));
const text = document.body ? document.body.innerText : '';
return { url: location.href, title: document.title, text: text.length > maxText ? text.slice(0, maxText) + '\n…(текст обрезан)' : text,
  textLength: text.length, scrollY: Math.round(scrollY),
  scrollMax: Math.round(((document.scrollingElement || document.documentElement || {}).scrollHeight || 0) - innerHeight),
  elements: out.slice(0, maxEls), more: Math.max(0, out.length - maxEls) };
"""

LOCATE_JS = DEEP + r"""
const [ref] = ARGS;
const el = byRef(ref);
if (!el) return null;
el.scrollIntoView({ block: 'nearest', inline: 'nearest' });
const r = el.getBoundingClientRect();
const lx = r.x + r.width / 2, ly = r.y + r.height / 2;
const vv = window.visualViewport;
const x = vv ? (lx - vv.offsetLeft) * vv.scale : lx, y = vv ? (ly - vv.offsetTop) * vv.scale : ly;
const root = el.getRootNode();
const hit = (root.elementFromPoint ? root : document).elementFromPoint(lx, ly);
const covered = hit && !el.contains(hit) && !hit.contains(el)
  ? String(hit.getAttribute('aria-label') || hit.innerText || hit.tagName).replace(/\s+/g, ' ').trim().slice(0, 60) : null;
return { x, y, lx, ly, left: r.left, top: r.top, w: r.width, h: r.height, tag: el.tagName.toLowerCase(),
  type: (el.getAttribute('type') || '').toLowerCase(), editable: !!el.isContentEditable,
  label: String(el.getAttribute('aria-label') || el.innerText || el.value || el.getAttribute('placeholder') || el.tagName)
    .replace(/\s+/g, ' ').trim().slice(0, 60), covered, size: r.width >= 1 && r.height >= 1 };
"""

OUTLINE_JS = DEEP + r"""
const [ref] = ARGS;
const el = byRef(ref);
if (!el) return false;
let h = document.getElementById('__mimic-outline');
if (!h) {
  h = document.createElement('div');
  h.id = '__mimic-outline';
  h.style.cssText = 'position:fixed;inset:0;z-index:2147483647;pointer-events:none';
  h.attachShadow({ mode: 'open' }).innerHTML = '<div id=o style="position:fixed;display:none;' +
    'border:3px solid #6366f1;border-radius:8px;box-shadow:0 0 0 4px rgba(99,102,241,.28)"></div>';
  document.documentElement.appendChild(h);
}
const o = h.shadowRoot.getElementById('o');
const place = () => {
  const b = el.isConnected ? el.getBoundingClientRect() : null;
  if (!b || b.width < 1 || b.height < 1) { o.style.display = 'none'; return; }
  Object.assign(o.style, { display: 'block', left: (b.left - 5) + 'px', top: (b.top - 5) + 'px',
    width: (b.width + 4) + 'px', height: (b.height + 4) + 'px' });
};
place();
const until = performance.now() + 2500;
clearInterval(h._i);
h._i = setInterval(() => {
  if (performance.now() > until) { clearInterval(h._i); o.style.display = 'none'; } else place();
}, 40);
return true;
"""

SETTLE_JS = r"""
const [quietMs, maxMs] = ARGS;
const t0 = performance.now();
let last = t0;
const mo = new MutationObserver(() => { last = performance.now(); });
mo.observe(document.documentElement, { subtree: true, childList: true, attributes: true, characterData: true });
const moving = () => document.getAnimations().some((a) => a.playState === 'running'
  && a.effect?.getComputedTiming?.().iterations !== Infinity);
if (!window.__mimicNet) {
  const net = window.__mimicNet = new Map(); let n = 0;
  const of = window.fetch;
  window.fetch = function (...a) { const id = ++n; net.set(id, performance.now());
    return of.apply(this, a).finally(() => net.delete(id)); };
  const os = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function (...a) { const id = ++n; net.set(id, performance.now());
    this.addEventListener('loadend', () => net.delete(id)); return os.apply(this, a); };
}
const loading = () => [...window.__mimicNet.values()].some((t) => performance.now() - t < 1500);
return new Promise((res) => {
  const tick = () => {
    const now = performance.now();
    if ((now - last >= quietMs && !moving() && !loading()) || now - t0 >= maxMs) { mo.disconnect(); res(Math.round(now - t0)); }
    else setTimeout(tick, 40);
  };
  setTimeout(tick, 40);
});
"""

FOCUS_SELECT_JS = DEEP + r"""
const [ref] = ARGS;
const el = byRef(ref);
if (!el) return false;
el.focus();
if (typeof el.select === 'function' && ('value' in el)) { el.select(); return true; }
if (el.isContentEditable) {
  const range = document.createRange(); range.selectNodeContents(el);
  const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range);
}
return true;
"""

SELECT_JS = DEEP + r"""
const [ref, value] = ARGS;
const el = byRef(ref);
if (!el || el.tagName.toLowerCase() !== 'select') return { error: 'это не выпадающий список <select>' };
const want = String(value).trim().toLowerCase();
const opt = [...el.options].find((o) => o.value.toLowerCase() === want || o.text.trim().toLowerCase() === want)
  || [...el.options].find((o) => o.text.trim().toLowerCase().includes(want));
if (!opt) return { error: 'нет такого варианта; есть: ' + [...el.options].map((o) => o.text.trim()).join(', ') };
el.focus();
el.value = opt.value;
el.dispatchEvent(new Event('input', { bubbles: true }));
el.dispatchEvent(new Event('change', { bubbles: true }));
return { chosen: opt.text.trim() };
"""

SCROLL_JS = DEEP + r"""
const [dir, ref] = ARGS;
if (ref) { const el = byRef(ref); if (!el) return null; el.scrollIntoView({ block: 'center' }); return { to: 'element' }; }
const scrollable = (e) => { const s = getComputedStyle(e);
  return /(auto|scroll)/.test(s.overflowY) && e.scrollHeight > e.clientHeight + 20; };
let el = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
while (el && el !== document.body && el !== document.documentElement && !scrollable(el)) el = el.parentElement;
const box = el && el !== document.body && el !== document.documentElement ? el : document.scrollingElement;
const step = Math.round((box === document.scrollingElement ? innerHeight : box.clientHeight) * 0.8);
const before = box.scrollTop;
if (dir === 'up') box.scrollTop -= step; else if (dir === 'top') box.scrollTop = 0;
else if (dir === 'bottom') box.scrollTop = box.scrollHeight; else box.scrollTop += step;
return { moved: Math.round(box.scrollTop - before), top: Math.round(box.scrollTop),
  max: Math.round(box.scrollHeight - box.clientHeight) };
"""

HAS_TEXT_JS = r"""
const [needle] = ARGS;
return (document.body ? document.body.innerText : '').toLowerCase().includes(String(needle).toLowerCase());
"""

CALIBRATE_JS = r"""
window.__mimicCal = null;
addEventListener('mousemove', (e) => { window.__mimicCal = [e.clientX, e.clientY]; }, { capture: true, once: true });
return location.origin;
"""

EDIT_COMMANDS = {"a": "selectAll", "c": "copy", "v": "paste", "x": "cut", "z": "undo"}


IPHONE = {"width": 390, "height": 844,
          "ua": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 "
                "(KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1"}


def parse_viewport(spec: str | None) -> tuple[int, int] | None:
    m = re.fullmatch(r"\s*(\d{3,4})\s*[x×]\s*(\d{3,4})\s*", spec or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def group_name() -> str:
    from mimic import config

    name = config.root().name
    return GROUP if name.lower() == "mimic" else f"{GROUP} · {name}"


class Tab:
    def __init__(self, tab_id: int, device: str = "") -> None:
        self.id = int(tab_id)
        self.device = device
        self.scale = (1.0, 1.0)
        self.scale_origin: str | None = None

    @classmethod
    def open(cls, url: str, *, background: bool = True, viewport: str | None = None, device: str = "") -> "Tab":
        r = call("open", url="about:blank", background=background, group=group_name() if background else None, timeout=40)
        tab = cls(r["id"], device)
        call("noThrottle", tabId=tab.id, timeout=30)
        size = parse_viewport(viewport)
        if device == "mobile":
            d = IPHONE
            for method, params in (
                ("Emulation.setDeviceMetricsOverride", {"width": d["width"], "height": d["height"], "deviceScaleFactor": 0,
                                                        "mobile": True, "screenWidth": d["width"], "screenHeight": d["height"]}),
                ("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}),
                ("Emulation.setUserAgentOverride", {"userAgent": d["ua"], "platform": "iPhone"}),
            ):
                call("cdp", tabId=tab.id, method=method, params=params, timeout=15)
        elif size:
            w, h = size
            call("cdp", tabId=tab.id, method="Emulation.setDeviceMetricsOverride",
                 params={"width": w, "height": h, "deviceScaleFactor": 0, "mobile": False,
                         "screenWidth": w, "screenHeight": h})
        tab.navigate(url)
        return tab

    def ev(self, body: str, args: Any = None, timeout: float = 30) -> Any:
        return call("eval", tabId=self.id, expression=js(body, args), timeout=timeout)

    def dialog(self) -> dict[str, Any] | None:
        try:
            return call("dialog", tabId=self.id, timeout=10)
        except BridgeError:
            return None

    def ensure_no_dialog(self) -> None:
        d = self.dialog()
        if d:
            raise ActionError(f"на странице открыт диалог браузера ({d.get('type')}): «{d.get('message', '')}». "
                              "Сначала ответь на него инструментом dialog.")

    def settle(self, quiet_ms: int = 300, max_ms: int = 4000) -> None:
        try:
            self.ev(SETTLE_JS, [quiet_ms, max_ms], timeout=max_ms / 1000 + 6)
        except BridgeError:
            time.sleep(0.6)

    def snapshot(self, max_text: int = 6000, max_elements: int = 150) -> dict[str, Any]:
        self.ensure_no_dialog()
        return self.ev(SNAPSHOT_JS, [max_text, max_elements], timeout=30)

    def locate(self, ref: int) -> dict[str, Any]:
        self.ensure_no_dialog()
        loc = self.ev(LOCATE_JS, [int(ref)])
        if not loc:
            raise ActionError(f"элемента [{ref}] больше нет на странице: возьми свежий snapshot")
        return loc

    def outline(self, ref: int) -> None:
        try:
            self.ev(OUTLINE_JS, [int(ref)], timeout=10)
        except BridgeError:
            pass

    def calibrate(self) -> tuple[float, float]:
        try:
            origin = self.ev("return location.origin", timeout=10)
        except BridgeError:
            return self.scale
        if origin == self.scale_origin:
            return self.scale
        try:
            self.ev(CALIBRATE_JS, timeout=10)
            probe = 40.0
            call("cdp", tabId=self.id, method="Input.dispatchMouseEvent",
                 params={"type": "mouseMoved", "x": probe, "y": probe}, timeout=8)
            got = None
            for _ in range(20):
                got = self.ev("return window.__mimicCal", timeout=5)
                if got:
                    break
                time.sleep(0.1)
        except BridgeError:
            got = None
        if got and got[0] > 0 and got[1] > 0:
            fx, fy = got[0] / probe, got[1] / probe
            self.scale = (1.0 if abs(fx - 1) < 0.03 else fx, 1.0 if abs(fy - 1) < 0.03 else fy)
        self.scale_origin = origin
        return self.scale

    def point(self, x: float, y: float) -> tuple[float, float]:
        fx, fy = self.calibrate()
        return x / fx, y / fy

    def steady(self, ref: int, tries: int = 4) -> dict[str, Any]:
        loc = self.locate(ref)
        for _ in range(tries):
            time.sleep(0.15)
            again = self.locate(ref)
            if abs(again["x"] - loc["x"]) < 2 and abs(again["y"] - loc["y"]) < 2:
                return again
            self.settle(quiet_ms=250, max_ms=2500)
            loc = self.locate(ref)
        return loc

    def click(self, ref: int) -> dict[str, Any]:
        loc = self.steady(ref)
        if not loc.get("size"):
            raise ActionError(f"элемент [{ref}] невидим (нулевой размер), по нему нельзя кликнуть")
        self.outline(ref)
        if STEP_DELAY:
            time.sleep(STEP_DELAY)
        x, y = self.point(loc["x"], loc["y"])
        if self.device == "mobile":
            self.tap(x, y)
        else:
            call("click", tabId=self.id, x=x, y=y, timeout=30)
        return loc

    def tap(self, x: float, y: float) -> None:
        point = {"x": x, "y": y, "radiusX": 4, "radiusY": 4, "force": 1, "id": 1}
        call("cdp", tabId=self.id, method="Input.dispatchTouchEvent", params={"type": "touchStart", "touchPoints": [point]}, timeout=15)
        call("cdp", tabId=self.id, method="Input.dispatchTouchEvent", params={"type": "touchEnd", "touchPoints": []}, timeout=15)

    def type(self, ref: int, text: str, *, clear: bool = True, submit: bool = False) -> dict[str, Any]:
        loc = self.click(ref)
        if clear:
            self.ev(FOCUS_SELECT_JS, [int(ref)])
            if not text:
                self.press("Backspace")
        if text:
            call("cdp", tabId=self.id, method="Input.insertText", params={"text": text}, timeout=30)
        if submit:
            self.press("Enter")
        return loc

    def press(self, key: str, modifiers: list[str] | None = None) -> None:
        self.ensure_no_dialog()
        mods = [m for m in (modifiers or []) if m in ("Meta", "Control", "Shift", "Alt")]
        commands = None
        if len(key) == 1 and ({"Meta", "Control"} & set(mods)) and key.lower() in EDIT_COMMANDS:
            commands = [EDIT_COMMANDS[key.lower()]]
        call("key", tabId=self.id, key=key, modifiers=mods, commands=commands, timeout=30)

    def select(self, ref: int, value: str) -> dict[str, Any]:
        self.locate(ref)
        self.outline(ref)
        res = self.ev(SELECT_JS, [int(ref), value])
        if res.get("error"):
            raise ActionError(res["error"])
        return res

    def scroll(self, direction: str = "down", ref: int | None = None) -> dict[str, Any]:
        self.ensure_no_dialog()
        res = self.ev(SCROLL_JS, [direction, ref])
        if res is None:
            raise ActionError(f"элемента [{ref}] больше нет на странице")
        return res

    def upload(self, ref: int, files: list[str]) -> None:
        loc = self.locate(ref)
        if loc["tag"] == "input" and loc["type"] == "file":
            call("chooseFiles", tabId=self.id, selector=f'[data-mimic-ref="{int(ref)}"]', files=files, timeout=30)
            return
        call("chooseFiles", tabId=self.id, arm=True, timeout=15)
        self.click(ref)
        call("chooseFiles", tabId=self.id, files=files, timeout=20)

    def run_js(self, code: str, args: dict[str, Any] | None = None, timeout: float = 30) -> Any:
        from mimic import toolbox

        self.ensure_no_dialog()
        return call("eval", tabId=self.id, expression=toolbox.wrap(code, args or {}), timeout=timeout)

    def answer_dialog(self, accept: bool, text: str = "") -> dict[str, Any]:
        d = self.dialog()
        if not d:
            raise ActionError("открытого диалога нет")
        call("dialog", tabId=self.id, accept=accept, text=text, timeout=10)
        return d

    def navigate(self, url: str) -> None:
        call("navigate", tabId=self.id, url=url, timeout=60)

    def back(self) -> None:
        call("back", tabId=self.id, timeout=30)
        time.sleep(0.5)

    def wait_text(self, text: str, seconds: float) -> bool:
        deadline = time.time() + seconds
        while True:
            try:
                if self.dialog():
                    return False
                if self.ev(HAS_TEXT_JS, [text], timeout=10):
                    return True
            except BridgeError:
                pass
            if time.time() >= deadline:
                return False
            time.sleep(0.7)

    def screenshot(self) -> bytes:
        data = call("screenshot", tabId=self.id, timeout=40)
        return base64.b64decode(data)

    def close(self) -> None:
        try:
            call("close", tabId=self.id, timeout=15)
        except BridgeError:
            pass


def save_shot(png: bytes, stem: Path, max_w: int = 1600, thumb_w: int = 360) -> tuple[Path, Path | None]:
    try:
        from PIL import Image
    except ImportError:
        path = stem.with_suffix(".png")
        path.write_bytes(png)
        return path, None
    im = Image.open(io.BytesIO(png)).convert("RGB")
    if im.width > max_w:
        im = im.resize((max_w, round(im.height * max_w / im.width)), Image.Resampling.LANCZOS)
    path = stem.with_suffix(".jpg")
    im.save(path, "JPEG", quality=82, optimize=True)
    thumb = stem.with_name(stem.name + ".thumb.jpg")
    t = im.copy()
    t.thumbnail((thumb_w, thumb_w * 3))
    t.save(thumb, "JPEG", quality=70, optimize=True)
    return path, thumb


FONTS = {
    False: ["/System/Library/Fonts/Supplemental/Arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/TTF/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "C:/Windows/Fonts/arial.ttf"],
    True: ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
           "C:/Windows/Fonts/arialbd.ttf"],
}


def _font(size: int, bold: bool = False):
    from PIL import ImageFont

    for path in FONTS[bold] + FONTS[False]:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def _wrap(text: str, font, width: float) -> list[str]:
    out: list[str] = []
    for para in (text or "").splitlines() or [""]:
        line = ""
        for word in para.split(" "):
            probe = f"{line} {word}".strip()
            if line and font.getlength(probe) > width:
                out.append(line)
                line = word
            else:
                line = probe
        out.append(line)
    return out[:12] + (["…"] if len(out) > 12 else [])


def dialog_shot(page_png: bytes | None, dialog: dict[str, Any]) -> bytes:
    from urllib.parse import urlparse

    from PIL import Image, ImageDraw, ImageFilter

    if page_png:
        base = Image.open(io.BytesIO(page_png)).convert("RGB")
    else:
        base = Image.new("RGB", (1280, 800), "white")
    im = Image.blend(base, Image.new("RGB", base.size, (0, 0, 0)), 0.38)
    k = max(1.0, base.width / 1280)
    px = lambda v: round(v * k)  # noqa: E731
    title_f, text_f, btn_f = _font(px(15), True), _font(px(14)), _font(px(13), True)
    kind = dialog.get("type") or "alert"
    host = urlparse(dialog.get("url") or "").hostname or "страница"
    title = "Покинуть сайт?" if kind == "beforeunload" else f"Сайт {host} сообщает"
    box_w = min(px(448), base.width - px(32))
    pad = px(24)
    lines = _wrap(dialog.get("message") or "", text_f, box_w - 2 * pad)
    line_h = px(20)
    field_h = px(32) + px(12) if kind == "prompt" else 0
    box_h = pad + px(22) + px(10) + line_h * len(lines) + field_h + px(24) + px(32) + pad
    x0, y0 = (base.width - box_w) // 2, px(16)
    shadow = Image.new("L", im.size, 0)
    ImageDraw.Draw(shadow).rounded_rectangle((x0, y0 + px(6), x0 + box_w, y0 + box_h + px(6)), px(10), fill=120)
    shadow = shadow.filter(ImageFilter.GaussianBlur(px(12)))
    im = Image.composite(Image.new("RGB", im.size, (0, 0, 0)), im, shadow)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((x0, y0, x0 + box_w, y0 + box_h), px(10), fill="white")
    y = y0 + pad
    d.text((x0 + pad, y), title, font=title_f, fill=(32, 33, 36))
    y += px(22) + px(10)
    for line in lines:
        d.text((x0 + pad, y), line, font=text_f, fill=(60, 64, 67))
        y += line_h
    if kind == "prompt":
        y += px(6)
        d.rounded_rectangle((x0 + pad, y, x0 + box_w - pad, y + px(32)), px(4), outline=(26, 115, 232), width=px(2))
        d.text((x0 + pad + px(10), y + px(8)), dialog.get("defaultPrompt") or "", font=text_f, fill=(32, 33, 36))
        y += px(32) + px(6)
    y += px(24)
    buttons = [("OK", True)] if kind == "alert" else [("Отмена", False), ("OK", True)]
    right = x0 + box_w - pad
    for label, primary in reversed(buttons):
        w = max(px(64), round(btn_f.getlength(label)) + px(32))
        rect = (right - w, y, right, y + px(32))
        if primary:
            d.rounded_rectangle(rect, px(16), fill=(26, 115, 232))
        else:
            d.rounded_rectangle(rect, px(16), fill="white", outline=(218, 220, 224), width=max(1, px(1)))
        tw = btn_f.getlength(label)
        d.text((rect[0] + (w - tw) / 2, y + px(8)), label, font=btn_f, fill="white" if primary else (26, 115, 232))
        right -= w + px(8)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def describe(snap: dict[str, Any]) -> str:
    lines = [f"URL: {snap.get('url', '')}", f"Заголовок: {snap.get('title', '')}"]
    if snap.get("scrollMax", 0) > 0:
        lines.append(f"Прокрутка: {snap.get('scrollY', 0)} из {snap.get('scrollMax', 0)} px")
    lines += ["", "--- Текст страницы ---", (snap.get("text") or "").strip() or "(пусто)", "",
              "--- Элементы (ref: что) — * вне экрана ---"]
    for e in snap.get("elements") or []:
        kind = e.get("role") or e.get("tag")
        if e.get("type") and e.get("tag") == "input":
            kind = f"input[{e['type']}]"
        parts = [f"[{e['ref']}]{'' if e.get('inView') else '*'} {kind}"]
        if e.get("name"):
            parts.append(f"«{e['name']}»")
        if "value" in e:
            parts.append(f"значение=«{e['value']}»")
        if "checked" in e:
            parts.append("отмечен" if e["checked"] else "не отмечен")
        if "expanded" in e:
            parts.append("раскрыт" if e["expanded"] else "свёрнут")
        if e.get("options"):
            parts.append("варианты: " + " | ".join(e["options"]))
        if e.get("disabled"):
            parts.append("недоступен")
        if e.get("file"):
            parts.append("поле файла" + (" (скрытое — загружай через upload)" if e.get("hidden") else ""))
        if e.get("href"):
            parts.append(f"→ {e['href']}")
        lines.append(" ".join(parts))
    if snap.get("more"):
        lines.append(f"…и ещё {snap['more']} элементов (прокрути или смотри текст)")
    return "\n".join(lines)
