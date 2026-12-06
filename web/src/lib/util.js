export async function api(path, opts = {}) {
	const r = await fetch(path, { cache: "no-store", ...opts });
	const j = await r.json().catch(() => ({}));
	if (!r.ok) throw new Error(j.error || r.statusText || `HTTP ${r.status}`);
	return j;
}

const send = (method) => (path, body) =>
	api(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });
export const post = send("POST");
export const del = send("DELETE");

export const ACTIVE = new Set(["queued", "starting", "running"]);
export const fmt = (n, d = 1) => (n === null || n === undefined || Number.isNaN(Number(n))) ? "—" : Number(n).toFixed(d);
export const fmtTime = (s) => (s == null) ? "—" : s < 90 ? `${Math.round(s)} с` : `${Math.floor(s / 60)} м ${String(Math.round(s % 60)).padStart(2, "0")} с`;

export function clock(iso) {
	const t = Date.parse(iso || "");
	return Number.isFinite(t) ? new Date(t).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";
}

export const shot = (runId, rel) => `/files/runs/${encodeURIComponent(runId)}/${rel}`;

export async function copy(text) {
	try {
		await navigator.clipboard.writeText(String(text ?? ""));
		return true;
	} catch {
		return false;
	}
}

export const store = {
	get(k, d) { try { return localStorage.getItem("mimic." + k) ?? d; } catch { return d; } },
	set(k, v) { try { localStorage.setItem("mimic." + k, v); } catch { /* приватное окно */ } },
};

const ADJ = ["brave", "calm", "quick", "sly", "bold", "keen", "shy", "wild", "neat", "loud", "sunny", "misty", "swift", "lucky", "witty"];
const ANIMAL = ["otter", "fox", "lynx", "heron", "panda", "koala", "raven", "gecko", "bison", "puffin", "llama", "moose", "tapir", "walrus", "yak"];
const pick = (a) => a[Math.floor(Math.random() * a.length)];
export const autoLabel = () => `${pick(ADJ)}-${pick(ANIMAL)}-${10 + Math.floor(Math.random() * 90)}`;

export const groupOf = (c) => c.group || (c.tags || [])[0] || "без группы";

export function finalPassed(r) {
	if (!r || ACTIVE.has(r.status)) return null;
	if (r.verdict === "pass") return true;
	if (r.verdict === "fail") return false;
	if (r.status !== "done") return false;
	return r.driver_status === "passed" ? true : r.driver_status ? false : null;
}

export const AGENT_RU = { passed: "агент: как ждали", failed: "агент: расхождение", blocked: "агент: не прошёл" };
export const STATUS_RU = { queued: "в очереди", starting: "запуск", running: "идёт", done: "готово", error: "ошибка", stopped: "остановлен", timeout: "таймаут" };
