const VERSION = chrome.runtime.getManifest().version;
const DEFAULT_PORT = 17365;
const MAX_BUF = 500;
const GROUP_COLOR = "purple";

const SCAN_FROM = 17365;
const SCAN_TO = 17404;
let homePort = DEFAULT_PORT;
let homeRoot = "";
const bridges = new Map();
let instance = null;
let bridgeState = "off";

const attached = new Set();
const consoleBuf = {};
const networkBuf = {};
const fileChooser = {};
const dialogs = {};
const prepared = new Map();
const opened = {};
const popups = new Map();
const captures = new Map();

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const base = (p) => `http://127.0.0.1:${p}`;
const BUILD_FILES = ["manifest.json", "background.js", "popup.html", "popup.js"];
let build = "";
const bridgeHeaders = () => ({ "X-Mimic": "ext", "X-Mimic-Instance": instance, "X-Mimic-Version": VERSION, "X-Mimic-Build": build,
  "X-Mimic-Home": encodeURIComponent(homeRoot) });
const isHome = (b) => (homeRoot && b.root ? b.root === homeRoot : b.port === homePort);

async function computeBuild() {
  const enc = new TextEncoder();
  const parts = [];
  for (const f of BUILD_FILES) {
    const buf = new Uint8Array(await (await fetch(chrome.runtime.getURL(f), { cache: "no-store" })).arrayBuffer());
    parts.push(enc.encode(f), new Uint8Array([0]), buf, new Uint8Array([0]));
  }
  const all = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let o = 0;
  for (const p of parts) { all.set(p, o); o += p.length; }
  const h = new Uint8Array(await crypto.subtle.digest("SHA-256", all));
  return [...h].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 16);
}

async function homeFile() {
  try {
    const r = await fetch(chrome.runtime.getURL("port.json"), { cache: "no-store" });
    if (!r.ok) return {};
    const j = await r.json();
    return { port: Number(j.bridge) || 0, root: String(j.root || "") };
  } catch (e) {
    return {};
  }
}

async function loadConfig() {
  const s = await chrome.storage.local.get(["bridgePort", "instance"]);
  const home = await homeFile();
  homePort = home.port || Number(s.bridgePort) || DEFAULT_PORT;
  homeRoot = home.root || "";
  instance = s.instance || crypto.randomUUID();
  if (!s.instance) await chrome.storage.local.set({ instance });
  if (!build) {
    const saved = (await chrome.storage.session.get("build")).build;
    build = saved || (await computeBuild().catch(() => ""));
    if (!saved && build) await chrome.storage.session.set({ build });
  }
}

function push(buf, tabId, item) {
  const arr = (buf[tabId] ||= []);
  arr.push(item);
  if (arr.length > MAX_BUF) arr.shift();
}

const utf8 = new TextDecoder();
function decodeB64(b64) {
  return utf8.decode(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)));
}

async function attach(tabId) {
  if (attached.has(tabId)) return;
  try {
    await chrome.debugger.attach({ tabId }, "1.3");
  } catch (e) {
    if (!String(e).includes("Another debugger")) throw e;
  }
  attached.add(tabId);
  for (const d of ["Runtime.enable", "Log.enable", "Network.enable", "Page.enable", "DOM.enable"]) {
    await chrome.debugger.sendCommand({ tabId }, d).catch(() => {});
  }
}

chrome.debugger.onDetach.addListener(({ tabId }) => {
  attached.delete(tabId);
  prepared.delete(tabId);
  delete dialogs[tabId];
});

chrome.tabs.onRemoved.addListener((tabId) => {
  stopPulse(tabId);
  attached.delete(tabId);
  prepared.delete(tabId);
  for (const buf of [consoleBuf, networkBuf, fileChooser, opened, dialogs]) delete buf[tabId];
  captures.delete(tabId);
  for (const k of popups.keys()) if (k.startsWith(`${tabId}:`)) popups.delete(k);
});

chrome.debugger.onEvent.addListener(({ tabId }, method, p) => {
  if (method === "Page.fileChooserOpened") {
    fileChooser[tabId] = p.backendNodeId;
  } else if (method === "Page.javascriptDialogOpening") {
    dialogs[tabId] = { type: p.type, message: p.message, defaultPrompt: p.defaultPrompt || "", url: p.url, ts: Date.now() };
  } else if (method === "Page.javascriptDialogClosed") {
    delete dialogs[tabId];
  } else if (method === "Runtime.bindingCalled" && p.name === OPEN_BINDING) {
    openFromPage(tabId, p.payload).catch((e) =>
      push(consoleBuf, tabId, { level: "error", text: `mimic: вкладка не открылась: ${e?.message || e}`, ts: Date.now() }));
  } else if (method === "Runtime.consoleAPICalled") {
    const text = p.args.map((a) => a.value ?? a.description ?? a.type).join(" ");
    push(consoleBuf, tabId, { level: p.type, text, ts: Date.now() });
  } else if (method === "Runtime.exceptionThrown") {
    const d = p.exceptionDetails;
    push(consoleBuf, tabId, { level: "exception", text: d.exception?.description || d.text, ts: Date.now() });
  } else if (method === "Log.entryAdded") {
    push(consoleBuf, tabId, { level: p.entry.level, text: `${p.entry.text} ${p.entry.url || ""}`.trim(), ts: Date.now() });
  } else if (method === "Network.requestWillBeSent") {
    const m = (networkBuf[tabId] ||= new Map());
    m.set(p.requestId, { id: p.requestId, method: p.request.method, url: p.request.url, type: p.type, ts: Date.now() });
    if (m.size > MAX_BUF) m.delete(m.keys().next().value);
  } else if (method === "Network.responseReceived") {
    const e = networkBuf[tabId]?.get(p.requestId);
    if (e) Object.assign(e, { status: p.response.status, mime: p.response.mimeType });
    if (e && p.response.mimeType === "text/event-stream") {
      e.stream = "";
      chrome.debugger.sendCommand({ tabId }, "Network.streamResourceContent", { requestId: p.requestId })
        .then((r) => { if (r?.bufferedData) e.stream += decodeB64(r.bufferedData); })
        .catch((err) => { e.streamError = String(err?.message || err); });
    }
  } else if (method === "Network.dataReceived") {
    const e = networkBuf[tabId]?.get(p.requestId);
    if (e && e.stream !== undefined && p.data) e.stream += decodeB64(p.data);
  } else if (method === "Network.loadingFailed") {
    const e = networkBuf[tabId]?.get(p.requestId);
    if (e) Object.assign(e, { error: p.errorText, blockedReason: p.blockedReason });
  } else if (method === "Network.loadingFinished") {
    const e = networkBuf[tabId]?.get(p.requestId);
    if (e) Object.assign(e, { finished: true, bytes: p.encodedDataLength, ms: Date.now() - e.ts });
  }
});

const navStarts = [];
const downloadTabs = new Map();
const noHash = (u) => String(u || "").split("#")[0];
chrome.webNavigation?.onBeforeNavigate.addListener(({ tabId, url }) => {
  if (tabId < 0 || !/^https?:/i.test(url)) return;
  navStarts.push({ tabId, url: noHash(url), ts: Date.now() });
  if (navStarts.length > 300) navStarts.shift();
});
chrome.downloads?.onCreated.addListener(async (d) => {
  const urls = [noHash(d.url), noHash(d.finalUrl)];
  const nav = navStarts.findLast((n) => urls.includes(n.url) && Date.now() - n.ts < 120000);
  downloadTabs.set(d.id, { tabId: nav ? nav.tabId : null });
  if (downloadTabs.size > 300) downloadTabs.delete(downloadTabs.keys().next().value);
});

let agentTab = null;
async function resolveTab(tabId) {
  if (tabId) return Number(tabId);
  if (agentTab !== null && (await chrome.tabs.get(agentTab).catch(() => null))) return agentTab;
  throw new Error("no agent tab: open one with `open` or pass tabId");
}

async function focusTab(tabId) {
  for (let i = 0; ; i++) {
    try {
      const t = await chrome.tabs.update(tabId, { active: true });
      await chrome.windows.update(t.windowId, { focused: true });
      return;
    } catch (e) {
      if (i >= 15 || !String(e?.message || e).includes("cannot be edited")) throw e;
      await sleep(200);
    }
  }
}

async function cdp(tabId, method, params = {}) {
  await attach(tabId);
  if (method !== "Page.captureScreenshot") return chrome.debugger.sendCommand({ tabId }, method, params);
  const prev = captures.get(tabId);
  const shot = (prev ? Promise.race([prev, sleep(3000)]) : Promise.resolve())
    .then(() => chrome.debugger.sendCommand({ tabId }, method, params));
  const tail = Promise.race([shot.catch(() => {}), sleep(3000)]);
  captures.set(tabId, tail);
  tail.then(() => { if (captures.get(tabId) === tail) captures.delete(tabId); });
  return shot;
}

async function evaluate(tabId, expression) {
  const r = await cdp(tabId, "Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true, userGesture: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
}

async function waitLoad(tabId, timeout = 15000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {
    const t = await chrome.tabs.get(tabId);
    if (t.status === "complete") return;
    await sleep(200);
  }
}

async function center(tabId, selector) {
  const r = await evaluate(tabId, `(() => {
    const el = document.querySelector(${JSON.stringify(selector)});
    if (!el) return null;
    el.scrollIntoView({block: "nearest", inline: "nearest"});
    const b = el.getBoundingClientRect();
    return {x: b.x + b.width / 2, y: b.y + b.height / 2};
  })()`);
  if (!r) throw new Error(`selector not found: ${selector}`);
  return r;
}

function dialogOpened(tabId, ms = 60000) {
  return new Promise((resolve) => {
    const t0 = Date.now();
    const tick = () => {
      if (dialogs[tabId]) return resolve("dialog");
      if (Date.now() - t0 > ms) return resolve("timeout");
      setTimeout(tick, 50);
    };
    tick();
  });
}

async function input(tabId, method, params) {
  const sent = cdp(tabId, method, params);
  sent.catch(() => {});
  const first = await Promise.race([sent.then(() => "done"), dialogOpened(tabId)]);
  if (first === "done") return sent;
  return null;
}

async function mouseClick(tabId, x, y) {
  await attach(tabId);
  const moved = chrome.debugger.sendCommand({ tabId }, "Input.dispatchMouseEvent", { type: "mouseMoved", x, y });
  moved.catch(() => {});
  for (const type of ["mousePressed", "mouseReleased"]) {
    await input(tabId, "Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
    if (dialogs[tabId]) break;
  }
  await Promise.race([moved, sleep(1000)]);
}

const NO_THROTTLE_JS = `(() => {
  if (window.__noThrottle) return;
  window.__noThrottle = true;
  const realHidden = Object.getOwnPropertyDescriptor(Document.prototype, 'hidden').get;
  window.__noThrottleReallyHidden = () => realHidden.call(document);
  for (const [p, v] of [['hidden', false], ['webkitHidden', false], ['visibilityState', 'visible'], ['webkitVisibilityState', 'visible']])
    Object.defineProperty(Document.prototype, p, { configurable: true, get: () => v });
  window.addEventListener('visibilitychange', (e) => e.stopImmediatePropagation(), true);
  document.addEventListener('visibilitychange', (e) => e.stopImmediatePropagation(), true);
  const src = 'const t=new Map();onmessage=e=>{const [op,id,ms,rep]=e.data;' +
    'if(op==="set"){t.set(id,(rep?setInterval:setTimeout)(()=>{postMessage(id);if(!rep)t.delete(id)},ms))}' +
    'else{const h=t.get(id);if(h!==undefined){clearTimeout(h);clearInterval(h);t.delete(id)}}}';
  let w;
  try { w = new Worker(URL.createObjectURL(new Blob([src], { type: 'text/javascript' }))); } catch (e) { return; }
  const origClearT = window.clearTimeout.bind(window), origClearI = window.clearInterval.bind(window);
  const cbs = new Map();
  let seq = 1e7;
  w.onmessage = (e) => {
    const c = cbs.get(e.data);
    if (!c) return;
    if (!c.rep) cbs.delete(e.data);
    try { typeof c.fn === 'function' ? c.fn(...c.args) : (0, eval)(String(c.fn)); }
    catch (err) { reportError(err); }
  };
  const set = (rep) => (fn, ms, ...args) => {
    const id = ++seq;
    cbs.set(id, { fn, args, rep });
    w.postMessage(['set', id, Math.max(0, Number(ms) || 0), rep]);
    return id;
  };
  const clear = (orig) => (id) => {
    if (cbs.delete(id)) w.postMessage(['clear', id]);
    else orig(id);
  };
  window.setTimeout = set(false);
  window.setInterval = set(true);
  window.clearTimeout = clear(origClearT);
  window.clearInterval = clear(origClearI);
  const raf = window.requestAnimationFrame.bind(window), caf = window.cancelAnimationFrame.bind(window);
  const frames = new Map();
  let rseq = 0;
  window.requestAnimationFrame = (cb) => {
    const id = ++rseq;
    const fire = (ts) => {
      const f = frames.get(id);
      if (!f) return;
      frames.delete(id);
      caf(f.r);
      window.clearTimeout(f.t);
      cb(ts);
    };
    frames.set(id, { r: raf(fire), t: window.setTimeout(() => fire(performance.now()), 50) });
    return id;
  };
  window.cancelAnimationFrame = (id) => {
    const f = frames.get(id);
    if (f) { frames.delete(id); caf(f.r); window.clearTimeout(f.t); }
  };
  const origAnimate = Element.prototype.animate;
  Element.prototype.animate = function (...args) {
    const an = origAnimate.apply(this, args);
    let handler = null, fired = false;
    Object.defineProperty(an, 'onfinish', { configurable: true, get: () => handler, set: (h) => { handler = h; } });
    const fire = (ev) => {
      if (fired || an.playState === 'idle') return;
      fired = true;
      if (typeof handler === 'function') handler.call(an, ev);
    };
    an.addEventListener('finish', fire);
    an.finished.then(() => fire(new Event('finish')), () => {});
    const end = an.effect && an.effect.getComputedTiming().endTime;
    window.setTimeout(() => {
      if (an.playState === 'running' || an.pending) { try { an.finish(); } catch (e) {} }
    }, (Number.isFinite(end) ? end : 0) + 30);
    return an;
  };
})()`;

const OPEN_BINDING = "__mimicOpen";
const NO_POPUP_JS = `(() => {
  const send = window.${OPEN_BINDING};
  if (window.__noPopup || typeof send !== 'function') return;
  window.__noPopup = true;
  const abs = (u) => { try { return new URL(String(u ?? ''), location.href).href; } catch (e) { return 'about:blank'; } };
  const own = (target) => /^_(self|top|parent)$/i.test(target || '');
  const origOpen = window.open;
  window.open = function (url, target, features) {
    if (own(target)) return origOpen.apply(this, arguments);
    const id = Math.random().toString(36).slice(2);
    send(JSON.stringify({ id, url: url ? abs(url) : 'about:blank' }));
    const nav = (u) => send(JSON.stringify({ id, url: abs(u), nav: true }));
    const loc = { assign: nav, replace: nav, reload() {}, toString: () => 'about:blank' };
    Object.defineProperty(loc, 'href', { get: () => 'about:blank', set: nav });
    const w = { closed: false, opener: null, focus() {}, blur() {}, postMessage() {}, close() { w.closed = true; } };
    Object.defineProperty(w, 'location', { get: () => loc, set: nav });
    return w;
  };
  window.addEventListener('click', (e) => {
    if (e.defaultPrevented || e.button !== 0) return;
    const a = e.composedPath().find((n) => n instanceof HTMLAnchorElement || n instanceof HTMLAreaElement);
    if (!a || !a.href || a.hasAttribute('download')) return;
    const target = a.getAttribute('target') ?? document.querySelector('base[target]')?.getAttribute('target');
    if (!target || own(target)) return;
    e.preventDefault();
    send(JSON.stringify({ id: Math.random().toString(36).slice(2), url: a.href }));
  });
})()`;

const tabLocalJs = (own, copy) => `(() => {
  if (window.__tabLocal) return;
  window.__tabLocal = true;
  const own = ${JSON.stringify(own)}, copy = ${JSON.stringify(copy)};
  let local, tab;
  try { local = window.localStorage; tab = window.sessionStorage; } catch (e) { return; }
  const S = Storage.prototype, get = S.getItem, set = S.setItem, del = S.removeItem;
  const is = (list, k) => list.some((p) => k.startsWith(p));
  const to = (st, k) => {
    k = String(k);
    if (st !== local) return st;
    if (is(copy, k) && get.call(tab, '__tabcopy:' + k) === null) {
      const v = get.call(local, k);
      if (v !== null) set.call(tab, k, v);
      set.call(tab, '__tabcopy:' + k, '1');
    }
    return is(own, k) || is(copy, k) ? tab : st;
  };
  S.getItem = function (k) { return get.call(to(this, k), k); };
  S.setItem = function (k, v) { return set.call(to(this, k), k, v); };
  S.removeItem = function (k) { return del.call(to(this, k), k); };
})()`;

async function openFromPage(tabId, payload) {
  const { id, url, nav } = JSON.parse(payload);
  if (!/^(https?:|about:blank|blob:)/.test(url)) return;
  const key = `${tabId}:${id}`;
  if (nav) {
    const t = await popups.get(key);
    if (t) await chrome.tabs.update(t, { url });
    return;
  }
  const created = (async () => {
    const src = await chrome.tabs.get(tabId);
    const t = await chrome.tabs.create({ url, active: false, windowId: src.windowId, index: src.index + 1, openerTabId: tabId });
    if (src.groupId !== chrome.tabGroups.TAB_GROUP_ID_NONE) await chrome.tabs.group({ groupId: src.groupId, tabIds: [t.id] }).catch(() => {});
    push(opened, tabId, { id: t.id, url, ts: Date.now() });
    return t.id;
  })();
  popups.set(key, created);
  await created;
}

let groupQueue = Promise.resolve();
async function retryEdits(fn) {
  for (let i = 0; ; i++) {
    try {
      return await fn();
    } catch (e) {
      if (i >= 25 || !String(e?.message || e).includes("cannot be edited")) throw e;
      await sleep(200);
    }
  }
}

function openBackground(args) {
  const run = groupQueue.then(() => retryEdits(() => openBackgroundNow(args)));
  groupQueue = run.catch(() => {});
  return run;
}

async function openBackgroundNow({ url, windowId, group }) {
  let groupId;
  if (group) {
    const [g] = await chrome.tabGroups.query({ title: group });
    if (g) ({ id: groupId, windowId } = g);
  }
  if (windowId === undefined) windowId = (await chrome.windows.getLastFocused({ windowTypes: ["normal"] })).id;
  const t = await chrome.tabs.create({ url, active: false, windowId });
  await chrome.tabs.update(t.id, { autoDiscardable: false });
  if (group) {
    groupId = await chrome.tabs.group(groupId === undefined ? { tabIds: [t.id], createProperties: { windowId } } : { tabIds: [t.id], groupId });
    await chrome.tabGroups.update(groupId, { title: group, color: GROUP_COLOR, collapsed: true });
  }
  await waitLoad(t.id);
  return { id: t.id, windowId, groupId };
}

const PULSE_MS = 200;
const heartbeats = new Map();
function stopPulse(id) {
  clearInterval(heartbeats.get(id));
  heartbeats.delete(id);
}
function startPulse(id, ms) {
  stopPulse(id);
  let busy = false;
  heartbeats.set(id, setInterval(async () => {
    if (busy || dialogs[id]) return;
    busy = true;
    try {
      if ((await chrome.tabs.get(id)).active) {
        const v = await cdp(id, "Runtime.evaluate", { expression: "!!(window.__noThrottleReallyHidden && window.__noThrottleReallyHidden())", returnByValue: true });
        if (!v?.result?.value) return;
      }
      await Promise.race([cdp(id, "Page.captureScreenshot", { format: "jpeg", quality: 1, optimizeForSpeed: true }), sleep(2500)]);
    } catch (e) {
      if (String(e?.message || e).match(/No tab|detached|not attached/i)) stopPulse(id);
    } finally { busy = false; }
  }, ms || PULSE_MS));
}

let runsState = null;
async function loadRuns() {
  if (runsState === null) runsState = (await chrome.storage.session.get("runs")).runs || {};
  return runsState;
}

function publish() {
  const list = [...bridges.values()];
  bridgeState = list.some((b) => b.state === "on") ? "on" : list.some((b) => b.state === "busy") ? "busy" : "off";
  chrome.storage.session.set({ bridge: { state: bridgeState, at: Date.now(), port: homePort,
    copies: list.map((b) => ({ port: b.port, state: b.state, root: b.root, panel: b.panel, home: isHome(b) })) } });
  paintBadge();
}

function setState(b, state) {
  if (b.state !== state) {
    b.state = state;
    publish();
  }
}

function paintBadge() {
  if (bridgeState !== "on") {
    chrome.action.setBadgeText({ text: bridgeState === "busy" ? "BUSY" : "OFF" });
    chrome.action.setBadgeBackgroundColor({ color: bridgeState === "busy" ? "#a60" : "#a33" });
    return;
  }
  const active = Object.values(runsState || {}).filter((r) => r.state === "running").length;
  chrome.action.setBadgeText({ text: active ? String(active) : "ON" });
  chrome.action.setBadgeBackgroundColor({ color: active ? "#4f46e5" : "#2a7" });
}

async function setStatus({ run, title, step, msg, state, tab }) {
  if (!run) return "ignored";
  const runs = await loadRuns();
  const r = runs[run] || { run, title: title || run, started: Date.now(), log: [] };
  Object.assign(r, { updated: Date.now() });
  if (title) r.title = title;
  if (step !== undefined && step !== null) r.step = step;
  if (state) r.state = state;
  if (tab) r.tab = tab;
  if (msg) {
    r.msg = msg;
    r.log = [...(r.log || []), { t: Date.now(), msg }].slice(-30);
  }
  runs[run] = r;
  const keys = Object.keys(runs).sort((a, b) => runs[b].updated - runs[a].updated);
  for (const k of keys.slice(20)) delete runs[k];
  runsState = runs;
  await chrome.storage.session.set({ runs });
  paintBadge();
  return "ok";
}

const handlers = {
  ping: async () => ({ pong: true, version: VERSION }),
  status: setStatus,
  reloadExtension: async () => {
    stopping = true;
    setTimeout(() => {
      for (const b of bridges.values()) b.abort?.abort();
      chrome.runtime.reload();
    }, 200);
    return "reloading";
  },
  tabs: async () => {
    const groups = new Map((await chrome.tabGroups.query({})).map((g) => [g.id, g.title]));
    return (await chrome.tabs.query({})).map((t) => ({ id: t.id, windowId: t.windowId, active: t.active, title: t.title,
      url: t.url, status: t.status, group: groups.get(t.groupId) }));
  },
  downloads: async ({ since, tabId }) => {
    const items = await chrome.downloads.search({ startedAfter: new Date(Number(since) || 0).toISOString(), orderBy: ["startTime"] });
    return items.map((d) => ({
      id: d.id, url: d.url, mime: d.mime || null, file: String(d.filename || "").split(/[\\/]/).pop() || null,
      state: d.state, error: d.error || null, bytes: [d.fileSize, d.totalBytes, d.bytesReceived].find((n) => n > 0) || 0,
      startTime: d.startTime, endTime: d.endTime || null, tabId: downloadTabs.get(d.id)?.tabId ?? null,
    })).filter((d) => !tabId || d.tabId === Number(tabId));
  },
  windows: async () =>
    (await chrome.windows.getAll()).map((w) => ({ id: w.id, focused: w.focused, state: w.state, type: w.type })),
  opened: async ({ tabId, close }) => {
    const id = await resolveTab(tabId);
    const out = opened[id] || [];
    if (close) {
      await Promise.all(out.map((t) => chrome.tabs.remove(t.id).catch(() => {})));
      delete opened[id];
    }
    return out;
  },
  open: async ({ url, focus, background, windowId, group }) => {
    if (background && !focus) {
      const r = await openBackground({ url, windowId, group });
      agentTab = r.id;
      return r;
    }
    const t = await chrome.tabs.create({ url, active: true });
    if (focus) await chrome.windows.update(t.windowId, { focused: true });
    agentTab = t.id;
    await waitLoad(t.id);
    return { id: t.id, windowId: t.windowId };
  },
  navigate: async ({ tabId, url }) => {
    const id = await resolveTab(tabId);
    await chrome.tabs.update(id, { url });
    await sleep(300);
    await waitLoad(id, 30000);
    const t = await chrome.tabs.get(id);
    return { id, url: t.url, title: t.title };
  },
  reload: async ({ tabId }) => {
    const id = await resolveTab(tabId);
    await chrome.tabs.reload(id, { bypassCache: true });
    await sleep(300);
    await waitLoad(id);
    return { id };
  },
  back: async ({ tabId }) => {
    const id = await resolveTab(tabId);
    await chrome.tabs.goBack(id);
    await sleep(300);
    await waitLoad(id);
    return "ok";
  },
  windowState: async ({ tabId, state }) => {
    const t = await chrome.tabs.get(await resolveTab(tabId));
    await chrome.windows.update(t.windowId, { state });
    return "ok";
  },
  noThrottle: async ({ tabId, reload, off, pulseMs, tabLocal = [], tabCopy = [] }) => {
    const id = await resolveTab(tabId);
    if (off) {
      stopPulse(id);
      return "ok";
    }
    const sig = JSON.stringify([tabLocal, tabCopy]);
    if (prepared.get(id)?.sig !== sig) {
      for (const identifier of prepared.get(id)?.scripts || []) {
        await cdp(id, "Page.removeScriptToEvaluateOnNewDocument", { identifier }).catch(() => {});
      }
      await cdp(id, "Page.enable");
      await cdp(id, "Runtime.addBinding", { name: OPEN_BINDING });
      const scripts = [];
      const own = tabLocal.length || tabCopy.length ? [tabLocalJs(tabLocal, tabCopy)] : [];
      for (const source of [NO_THROTTLE_JS, NO_POPUP_JS, ...own]) {
        scripts.push((await cdp(id, "Page.addScriptToEvaluateOnNewDocument", { source })).identifier);
      }
      await cdp(id, "Emulation.setFocusEmulationEnabled", { enabled: true });
      await chrome.tabs.update(id, { autoDiscardable: false });
      prepared.set(id, { sig, scripts });
    }
    startPulse(id, pulseMs);
    if (reload) {
      await chrome.tabs.reload(id);
      await sleep(300);
      await waitLoad(id);
    }
    return "ok";
  },
  activate: async ({ tabId, raise }) => {
    const id = await resolveTab(tabId);
    if (raise === false) await chrome.tabs.update(id, { active: true });
    else await focusTab(id);
    return "ok";
  },
  close: async ({ tabId }) => {
    const id = Number(tabId);
    stopPulse(id);
    await chrome.tabs.remove(id);
    return "ok";
  },
  eval: async ({ tabId, expression }) => evaluate(await resolveTab(tabId), expression),
  cdp: async ({ tabId, method, params }) => cdp(await resolveTab(tabId), method, params || {}),
  html: async ({ tabId, selector }) =>
    evaluate(await resolveTab(tabId), `(document.querySelector(${JSON.stringify(selector || "html")}) || {}).outerHTML`),
  screenshot: async ({ tabId, fullPage }) => {
    const id = await resolveTab(tabId);
    const params = { format: "png" };
    if (fullPage) {
      const m = await cdp(id, "Page.getLayoutMetrics");
      const s = m.cssContentSize || m.contentSize;
      params.clip = { x: 0, y: 0, width: s.width, height: Math.min(s.height, 16000), scale: 1 };
      params.captureBeyondViewport = true;
    }
    return (await cdp(id, "Page.captureScreenshot", params)).data;
  },
  viewShot: async ({ tabId }) => {
    const id = await resolveTab(tabId);
    const t = await chrome.tabs.get(id);
    if (!t.active) return (await cdp(id, "Page.captureScreenshot", { format: "png" })).data;
    const url = await chrome.tabs.captureVisibleTab(t.windowId, { format: "png" });
    return url.slice(url.indexOf(",") + 1);
  },
  click: async ({ tabId, selector, x, y }) => {
    const id = await resolveTab(tabId);
    const p = selector ? await center(id, selector) : { x: Number(x), y: Number(y) };
    await mouseClick(id, p.x, p.y);
    return p;
  },
  type: async ({ tabId, selector, text, clear }) => {
    const id = await resolveTab(tabId);
    if (selector) {
      const found = await evaluate(id, `(() => { const el = document.querySelector(${JSON.stringify(selector)});
        if (!el) return false;
        el.focus(); if (${!!clear}) { if ('value' in el) el.value = ''; else el.textContent = ''; } return true; })()`);
      if (!found) throw new Error(`selector not found: ${selector}`);
    }
    await cdp(id, "Input.insertText", { text });
    return "ok";
  },
  key: async ({ tabId, key, modifiers, commands }) => {
    const id = await resolveTab(tabId);
    const codes = { Enter: 13, Tab: 9, Escape: 27, Backspace: 8, Delete: 46, Space: 32, Home: 36, End: 35, PageUp: 33, PageDown: 34,
      ArrowUp: 38, ArrowDown: 40, ArrowLeft: 37, ArrowRight: 39 };
    const bits = { Alt: 1, Control: 2, Meta: 4, Shift: 8 };
    const mods = (modifiers || []).reduce((m, k) => m | (bits[k] || 0), 0);
    const ch = key.length === 1 ? key.toUpperCase() : null;
    const base = {
      key: key === "Space" ? " " : ch && mods & 8 ? ch : key,
      code: ch ? (/\d/.test(ch) ? `Digit${ch}` : `Key${ch}`) : key,
      windowsVirtualKeyCode: ch ? ch.charCodeAt(0) : codes[key] || 0,
      modifiers: mods,
    };
    const text = key === "Enter" ? "\r" : key === "Space" ? " " : ch && !(mods & 7) ? base.key : undefined;
    await input(id, "Input.dispatchKeyEvent", { type: text ? "keyDown" : "rawKeyDown", ...base, text, commands: commands || undefined });
    if (!dialogs[id]) await input(id, "Input.dispatchKeyEvent", { type: "keyUp", ...base });
    return "ok";
  },
  scroll: async ({ tabId, dy }) => evaluate(await resolveTab(tabId), `window.scrollBy(0, ${Number(dy) || 600}); window.scrollY`),
  waitFor: async ({ tabId, selector, timeout }) => {
    const id = await resolveTab(tabId);
    const t0 = Date.now();
    while (Date.now() - t0 < (timeout || 10000)) {
      if (await evaluate(id, `!!document.querySelector(${JSON.stringify(selector)})`)) return true;
      await sleep(250);
    }
    throw new Error(`timeout waiting for ${selector}`);
  },
  chooseFiles: async ({ tabId, arm, files, timeout, selector }) => {
    const id = await resolveTab(tabId);
    if (selector) {
      const { root } = await cdp(id, "DOM.getDocument", { depth: 0 });
      const { nodeId } = await cdp(id, "DOM.querySelector", { nodeId: root.nodeId, selector });
      if (!nodeId) throw new Error(`no file input: ${selector}`);
      await cdp(id, "DOM.setFileInputFiles", { files, nodeId });
      return "ok";
    }
    if (arm) {
      delete fileChooser[id];
      await cdp(id, "Page.setInterceptFileChooserDialog", { enabled: true });
      return "armed";
    }
    const t0 = Date.now();
    while (!fileChooser[id]) {
      if (Date.now() - t0 > (timeout || 10000)) {
        await cdp(id, "Page.setInterceptFileChooserDialog", { enabled: false }).catch(() => {});
        throw new Error("окно выбора файла не открылось");
      }
      await sleep(100);
    }
    const backendNodeId = fileChooser[id];
    delete fileChooser[id];
    try {
      await cdp(id, "DOM.setFileInputFiles", { files, backendNodeId });
    } finally {
      await cdp(id, "Page.setInterceptFileChooserDialog", { enabled: false });
    }
    return "ok";
  },
  dialog: async ({ tabId, accept, text }) => {
    const id = await resolveTab(tabId);
    const d = dialogs[id] || null;
    if (accept === undefined || accept === null) return d;
    if (!d) throw new Error("открытого диалога нет");
    await chrome.debugger.sendCommand({ tabId: id }, "Page.handleJavaScriptDialog", { accept: !!accept, promptText: text || "" });
    delete dialogs[id];
    return "ok";
  },
  attach: async ({ tabId }) => (await attach(await resolveTab(tabId)), "attached"),
  detach: async ({ tabId }) => {
    const id = await resolveTab(tabId);
    await chrome.debugger.detach({ tabId: id }).catch(() => {});
    attached.delete(id);
    return "detached";
  },
  query: async ({ tabId, selector }) => {
    const [r] = await chrome.scripting.executeScript({
      target: { tabId: await resolveTab(tabId) },
      args: [selector || "body"],
      func: (sel) => {
        const els = [...document.querySelectorAll(sel)];
        return { count: els.length, text: els.slice(0, 5).map((e) => e.innerText.slice(0, 300)),
          url: location.href, visibility: document.visibilityState };
      },
    });
    return r.result;
  },
  console: async ({ tabId, clear }) => {
    const id = await resolveTab(tabId);
    await attach(id);
    const out = consoleBuf[id] || [];
    if (clear) consoleBuf[id] = [];
    return out;
  },
  network: async ({ tabId, clear, filter }) => {
    const id = await resolveTab(tabId);
    await attach(id);
    let out = [...(networkBuf[id]?.values() || [])].map(({ stream, ...e }) =>
      stream === undefined ? e : { ...e, streamBytes: stream.length });
    if (filter) out = out.filter((e) => e.url.includes(filter));
    if (clear) networkBuf[id] = new Map();
    return out;
  },
  responseBody: async ({ tabId, requestId }) => {
    const id = await resolveTab(tabId);
    const e = networkBuf[id]?.get(requestId);
    if (e?.stream !== undefined) return { body: e.stream, streamed: true, streamError: e.streamError };
    return cdp(id, "Network.getResponseBody", { requestId });
  },
};

const NO_FOCUS = new Set(["ping", "status", "tabs", "windows", "open", "close", "reloadExtension", "windowState", "downloads", "dialog"]);

async function run(cmd) {
  const h = handlers[cmd.action];
  if (!h) return { id: cmd.id, ok: false, error: `unknown action: ${cmd.action}` };
  const args = cmd.args || {};
  try {
    if (!NO_FOCUS.has(cmd.action) && args.focus === true) {
      args.tabId = await resolveTab(args.tabId);
      await focusTab(args.tabId);
    }
    return { id: cmd.id, ok: true, result: await h(args) };
  } catch (e) {
    return { id: cmd.id, ok: false, error: String(e?.message || e) };
  }
}

let stopping = false;

async function probe(p) {
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), 800);
  try {
    const r = await fetch(`${base(p)}/health`, { cache: "no-store", signal: ac.signal });
    if (!r.ok) return null;
    const j = await r.json();
    return j && typeof j === "object" && "panel" in j ? j : null;
  } catch (e) {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

function post(b, res) {
  fetch(`${base(b.port)}/result`, { method: "POST", headers: { ...bridgeHeaders(), "Content-Type": "application/json" },
    body: JSON.stringify(res) }).catch(() => {});
}

async function pollBridge(b) {
  while (!stopping && bridges.get(b.port) === b) {
    try {
      b.abort = new AbortController();
      const r = await fetch(`${base(b.port)}/poll`, { cache: "no-store", signal: b.abort.signal, headers: bridgeHeaders() });
      b.misses = 0;
      if (r.status === 409) {
        setState(b, "busy");
        await sleep(10000);
        continue;
      }
      if (r.status !== 200 && r.status !== 204) {
        setState(b, "off");
        await sleep(3000);
        continue;
      }
      setState(b, "on");
      if (r.status === 204) continue;
      const cmd = await r.json();
      if (cmd.action === "reloadExtension" && !isHome(b)) {
        post(b, { id: cmd.id, ok: true, result: "ignored: extension belongs to another Mimic copy" });
        continue;
      }
      run(cmd).then((res) => post(b, res));
    } catch (e) {
      setState(b, "off");
      b.misses = (b.misses || 0) + 1;
      if (!isHome(b) && b.misses >= 3) {
        bridges.delete(b.port);
        publish();
        return;
      }
      await sleep(2000);
    }
  }
}

function track(p, h) {
  const known = bridges.get(p);
  if (known) {
    if (h) Object.assign(known, { root: h.root || known.root, panel: h.panel || known.panel });
    return;
  }
  const b = { port: p, state: "off", root: h?.root || null, panel: h?.panel || null, abort: null, misses: 0 };
  bridges.set(p, b);
  pollBridge(b);
}

let discovering = false;
async function discover() {
  if (discovering || stopping) return;
  discovering = true;
  try {
    await loadConfig();
    await loadRuns();
    const ports = [];
    for (let p = SCAN_FROM; p <= SCAN_TO; p++) ports.push(p);
    if (!ports.includes(homePort)) ports.push(homePort);
    const found = await Promise.all(ports.map(async (p) => [p, await probe(p)]));
    for (const [p, h] of found) if (h) track(p, h);
    track(homePort, null);
  } finally {
    discovering = false;
  }
  publish();
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.bridgePort) discover();
});

chrome.alarms.create("keepalive", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(() => discover());
chrome.runtime.onStartup.addListener(() => discover());
chrome.runtime.onInstalled.addListener(() => discover());
chrome.runtime.onMessage.addListener((m, _sender, reply) => {
  if (m === "wake") discover();
  if (m === "clear") {
    runsState = {};
    chrome.storage.session.set({ runs: {} }).then(() => (paintBadge(), reply("ok")));
    return true;
  }
});
discover();
