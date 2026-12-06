from __future__ import annotations

import base64
import html
import io
from datetime import datetime
from typing import Any

from mimic import __version__, cases, runner

STYLE = """
:root{--ink:#0e1421;--muted:#64748b;--line:#e2e8f0;--bg:#f8fafc;--accent:#4f46e5;--ok:#047857;--bad:#be123c;--warn:#b45309}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:1100px;margin:0 auto;padding:32px 20px 60px}
h1{margin:0;font-size:28px;letter-spacing:-.02em}h1 b{text-shadow:.07em .06em 0 #818cf8}
.sub{color:var(--muted);margin:4px 0 20px}
.tiles{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:20px}
.tile{background:#fff;border:1px solid var(--line);border-radius:12px;padding:10px 16px;min-width:120px}
.tile b{display:block;font-size:22px}.tile span{color:var(--muted);font-size:12px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12px;color:var(--muted);font-weight:600;background:#f1f5f9}
.pill{display:inline-block;border-radius:999px;padding:1px 8px;font-size:11px;font-weight:600;white-space:nowrap}
.ok{background:#d1fae5;color:var(--ok)}.bad{background:#ffe4e6;color:var(--bad)}.warn{background:#fef3c7;color:var(--warn)}
.muted{background:#f1f5f9;color:var(--muted)}
code{font:12px ui-monospace,Menlo,monospace}button.id{font:11px ui-monospace,Menlo,monospace;border:1px solid var(--line);
background:#fff;border-radius:6px;padding:1px 6px;cursor:pointer;color:var(--muted)}
tr.row{cursor:pointer}tr.row:hover{background:#f8fafc}
tr.detail td{background:#fbfdff;padding:14px 16px}tr.detail.hidden{display:none}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:12px}
.box{background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px 12px;white-space:pre-wrap}
.box h4{margin:0 0 4px;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.steps{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px}
figure{margin:0;background:#fff;border:1px solid var(--line);border-radius:10px;overflow:hidden}
figure img{width:100%;display:block;cursor:zoom-in}figcaption{padding:6px 8px;font-size:12px}
figcaption.err{color:var(--bad)}
#lb{position:fixed;inset:0;background:rgba(8,10,16,.92);display:none;align-items:center;justify-content:center;z-index:9}
#lb img{max-width:96vw;max-height:94vh}
"""

SCRIPT = """
document.querySelectorAll('tr.row').forEach(r=>r.addEventListener('click',e=>{
  if(e.target.closest('button'))return;document.getElementById('d-'+r.dataset.id).classList.toggle('hidden')}));
document.querySelectorAll('button.id').forEach(b=>b.addEventListener('click',async()=>{
  try{await navigator.clipboard.writeText(b.dataset.id);b.textContent='скопировано ✓'}catch(e){b.textContent=b.dataset.id}
  setTimeout(()=>b.textContent='⧉ '+b.dataset.id.slice(-20),1500)}));
const lb=document.getElementById('lb');
document.querySelectorAll('figure img').forEach(i=>i.addEventListener('click',()=>{lb.querySelector('img').src=i.src;lb.style.display='flex'}));
lb.addEventListener('click',()=>lb.style.display='none');
"""


def _img(path, width: int = 960) -> str | None:
    try:
        from PIL import Image

        im = Image.open(path).convert("RGB")
        if im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=62, optimize=True)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except (OSError, ValueError):
        return None


def _pill(r: dict[str, Any]) -> str:
    v = r.get("verdict") or {}
    if v.get("status") == "done":
        return '<span class="pill ok">пройден</span>' if v["verdict"] == "pass" else '<span class="pill bad">не пройден</span>'
    drv = (r.get("driver") or {}).get("status")
    if r.get("status") != "done":
        return f'<span class="pill warn">{html.escape(r.get("status") or "")}</span>'
    label = {"passed": "агент: ок", "failed": "агент: расхождение", "blocked": "агент: не прошёл"}.get(drv, "без судьи")
    return f'<span class="pill muted">{label}</span>'


def select(label: str | None = None) -> list[str]:
    runs = runner.list_runs(limit=5000)
    if label:
        return [r["id"] for r in runs if r.get("label") == label and r["status"] in runner.FINAL]
    seen, out = set(), []
    for r in runs:
        if r["status"] in runner.FINAL and r["case_id"] not in seen:
            seen.add(r["case_id"])
            out.append(r["id"])
    return out


def build(run_ids: list[str], title: str) -> str:
    runs = [runner.load(rid) for rid in run_ids]
    runs.sort(key=lambda r: (0 if (r.get("verdict") or {}).get("verdict") == "fail" else 1, r["case"]["title"]))
    passed = sum(1 for r in runs if (r.get("verdict") or {}).get("verdict") == "pass")
    failed = sum(1 for r in runs if (r.get("verdict") or {}).get("verdict") == "fail")
    unjudged = len(runs) - passed - failed
    known = {c["id"] for c in cases.list_all()}
    never = sorted(known - {r["case_id"] for r in runs})
    rows = []
    for r in runs:
        rid = r["id"]
        v = r.get("verdict") or {}
        drv = r.get("driver") or {}
        reason = v.get("reason") or r.get("error") or drv.get("summary") or ""
        dur = ""
        try:
            dur = f"{(datetime.fromisoformat(r['finished']) - datetime.fromisoformat(r['started'])).total_seconds():.0f} с"
        except (KeyError, TypeError, ValueError):
            pass
        rows.append(
            f'<tr class="row" data-id="{rid}"><td><b>{html.escape(r["case"]["title"])}</b><br><code>{r["case_id"]}</code></td>'
            f'<td>{_pill(r)}</td><td>{html.escape(reason[:240])}</td><td>{dur}</td>'
            f'<td><button class="id" data-id="{rid}">⧉ {rid[-20:]}</button></td></tr>')
        figs = []
        d = runner.run_dir(rid)
        for st in runner.steps(rid):
            src = _img(d / st["shot"]) if st.get("shot") else None
            cap = f'{st["n"]}. {html.escape(st.get("caption") or "")}'
            err = f'<br>{html.escape(st["error"])}' if st.get("error") else ""
            img = f'<img src="{src}" alt="" loading="lazy">' if src else ""
            figs.append(f'<figure>{img}<figcaption class="{"err" if st.get("error") else ""}">{cap}{err}</figcaption></figure>')
        case = r["case"]
        rows.append(
            f'<tr class="detail hidden" id="d-{rid}"><td colspan="5"><div class="cols">'
            f'<div class="box"><h4>Что делает пользователь</h4>{html.escape(case["steps"])}</div>'
            f'<div class="box"><h4>Что должно получиться</h4>{html.escape(case.get("expect") or "—")}</div></div>'
            f'<div class="cols"><div class="box"><h4>Итог агента · {html.escape(drv.get("status") or "—")}</h4>'
            f'{html.escape(drv.get("summary") or r.get("error") or "—")}</div>'
            f'<div class="box"><h4>Судья · {html.escape(v.get("model") or "—")}</h4>{html.escape(v.get("reason") or v.get("error") or "не оценивался")}</div></div>'
            f'<div class="steps">{"".join(figs) or "скриншотов нет"}</div></td></tr>')
    never_html = ""
    if never:
        never_html = "<h3>Ни разу не запускались</h3><p>" + ", ".join(f"<code>{html.escape(c)}</code>" for c in never) + "</p>"
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Mimic — {html.escape(title)}</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>{STYLE}</style></head><body><main>
<h1><b>mimic</b> · отчёт</h1><p class="sub">{html.escape(title)} · собран {datetime.now():%d.%m.%Y %H:%M} · Mimic {__version__}</p>
<div class="tiles"><div class="tile"><b>{len(runs)}</b><span>кейсов в отчёте</span></div>
<div class="tile"><b style="color:var(--ok)">{passed}</b><span>судья: пройден</span></div>
<div class="tile"><b style="color:var(--bad)">{failed}</b><span>судья: не пройден</span></div>
<div class="tile"><b>{unjudged}</b><span>без вердикта</span></div></div>
<table><thead><tr><th>Кейс</th><th>Итог</th><th>Причина</th><th>Время</th><th>ID прогона</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="5">Законченных прогонов нет</td></tr>'}</tbody></table>
{never_html}<p class="sub">Клик по строке — шаги со скриншотами. ID прогона — для агента: <code>mimic show &lt;id&gt;</code>.</p>
</main><div id="lb"><img alt=""></div><script>{SCRIPT}</script></body></html>"""


def render(label: str | None = None, batch: str | None = None) -> tuple[str, str]:
    if batch:
        from mimic import batches

        b = batches.load(batch)
        ids = [r for r in b["runs"] if (runner.summary(r) or {}).get("status") in runner.FINAL]
        title = f"прогон «{b['label']}» · {b['created'][:16].replace('T', ' ')}"
        tag = b["label"]
    else:
        ids = select(label)
        title = f"метка «{label}»" if label else "последний прогон каждого кейса"
        tag = label or "latest"
    name = f"mimic-report-{tag.replace(' ', '_').replace(':', '-').replace('/', '-')}.html"
    return build(ids, title), name
