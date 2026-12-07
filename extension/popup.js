const DEFAULT_PORT = 17365;
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const STATE_RU = { running: "идёт", passed: "пройден", failed: "упал", blocked: "не дошёл", done: "готово",
  error: "ошибка", timeout: "таймаут", stopped: "остановлен" };
const CONN_RU = { on: "мост подключён", off: "нет связи с мостом", busy: "мост занят другим браузером" };

let state = { runs: {}, bridge: null };
let port = DEFAULT_PORT;

const ago = (ms) => {
  const s = Math.max(0, Math.round((Date.now() - ms) / 1000));
  return s < 60 ? `${s} с` : `${Math.floor(s / 60)} мин`;
};

function render() {
  const b = state.bridge?.state || "off";
  $("dot").className = "dot " + b;
  $("conn").textContent = CONN_RU[b] || b;
  const runs = Object.values(state.runs || {}).sort((a, b) => b.updated - a.updated);
  $("runs").innerHTML = runs.length
    ? runs.map((r) => `<div class="run">
        <div class="top"><span class="title" title="${esc(r.title)}">${esc(r.title)}</span>
          <span class="pill ${esc(r.state)}">${esc(STATE_RU[r.state] || r.state || "")}</span>
          ${r.state === "running" && r.tab ? `<button class="small show" data-tab="${r.tab}">Показать</button>` : ""}</div>
        <div class="msg">${r.step ? `шаг ${r.step} · ` : ""}${esc(r.msg || "")} · ${ago(r.updated)} назад</div>
      </div>`).join("")
    : '<p class="hint">Запусков пока не было. Запускайте кейсы в панели.</p>';
  for (const el of document.querySelectorAll(".show")) {
    el.addEventListener("click", async () => {
      const t = await chrome.tabs.update(Number(el.dataset.tab), { active: true }).catch(() => null);
      if (t) await chrome.windows.update(t.windowId, { focused: true });
    });
  }
}

const folder = (root) => String(root || "").split("/").filter(Boolean).pop() || "Mimic";

function renderCopies() {
  const copies = state.bridge?.copies || [];
  $("copies-title").textContent = `Копии Mimic на этом компьютере · ${copies.length}`;
  $("copies").innerHTML = copies.length
    ? copies.map((c, i) => `<div class="copy"><span class="dot ${esc(c.state)}"></span>
        <span class="name" title="${esc(c.root || "")}">${esc(folder(c.root))}</span>
        ${c.home ? '<span class="home">своя</span>' : ""}
        <button class="small open-copy" data-i="${i}">панель</button></div>`).join("")
    : '<p class="hint">Mimic не запущен: bin/mimic up в папке проекта.</p>';
  for (const el of document.querySelectorAll(".open-copy")) {
    el.addEventListener("click", () => openPanel(copies[Number(el.dataset.i)]?.panel));
  }
}

async function openPanel(url) {
  url = url || (state.bridge?.copies || []).find((c) => c.home)?.panel || `http://127.0.0.1:${port + 1}/`;
  const [tab] = await chrome.tabs.query({ url: url.replace(/\/?$/, "/*") });
  if (tab) {
    await chrome.tabs.update(tab.id, { active: true });
    await chrome.windows.update(tab.windowId, { focused: true });
  } else {
    await chrome.tabs.create({ url });
  }
  window.close();
}

$("panel").addEventListener("click", () => openPanel());
$("clear").addEventListener("click", () => chrome.runtime.sendMessage("clear"));

chrome.storage.session.get(["runs", "bridge"]).then((s) => {
  state = { runs: s.runs || {}, bridge: s.bridge || null };
  port = Number(state.bridge?.port) || DEFAULT_PORT;
  render();
  renderCopies();
});
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "session") return;
  if (changes.runs) state.runs = changes.runs.newValue || {};
  if (changes.bridge) state.bridge = changes.bridge.newValue || null;
  render();
  renderCopies();
});
setInterval(render, 5000);
chrome.runtime.sendMessage("wake").catch(() => {});
