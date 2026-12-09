import { SvelteMap, SvelteSet } from "svelte/reactivity";
import { ACTIVE, api, autoLabel, copy, del, finalPassed, groupOf, post, store } from "./util.js";

export const app = $state({
	flashRun: null,
	data: null,
	error: null,
	label: store.get("label", "") || autoLabel(),
	parallel: Number(store.get("parallel", "0")) || 0,
	autoJudge: store.get("autoJudge", "") === "" ? null : store.get("autoJudge") === "1",
	uiMode: store.get("uiMode", "bg"),
	stepDelay: Number(store.get("stepDelay", "1")) || 1,
	noDelay: store.get("noDelay", "1") === "1",
	viewport: store.get("viewport", ""),
	splitPct: Number(store.get("splitPct", "40")) || 40,
	caseFilter: "all",
	tagFilter: "",
	slice: store.get("slice", ""),
	query: "",
	batchId: null,
	batch: null,
	rowFilter: "all",
	shotsAll: false,
	caseCur: null,
	lightbox: null,
	toasts: [],
	starting: false,
});

export const selected = new SvelteSet();
export const expanded = new SvelteSet();
export const openRows = new SvelteSet();
export const collapsedGroups = new SvelteSet(JSON.parse(store.get("collapsed", "[]")));
export const runDetails = new SvelteMap();

export function saveCollapsed() { store.set("collapsed", JSON.stringify([...collapsedGroups])); }

let toastSeq = 0;
export function toast(text, kind = "info") {
	const id = ++toastSeq;
	app.toasts = [...app.toasts, { id, text, kind }];
	setTimeout(() => { app.toasts = app.toasts.filter((t) => t.id !== id); }, kind === "bad" ? 7000 : 3500);
}

export const shownBatchId = () => app.batchId || app.data?.active || app.data?.batches?.[0]?.id || null;

export function sliceRuns() {
	const runs = app.data?.runs || [];
	return app.slice ? runs.filter((r) => r.label === app.slice) : runs;
}

export function lastJudgeForCase(id) {
	const rs = sliceRuns().filter((r) => r.case_id === id && r.verdict);
	return rs.length ? { ...rs[0], count: rs.length } : null;
}

export function lastRunForCase(id) {
	return sliceRuns().find((r) => r.case_id === id) || null;
}

export function visibleCases() {
	const q = app.query.trim().toLowerCase();
	return (app.data?.cases || []).filter((c) => {
		if (app.tagFilter && !(c.tags || []).includes(app.tagFilter)) return false;
		if (q && !`${c.title} ${c.id} ${c.steps} ${(c.tags || []).join(" ")}`.toLowerCase().includes(q)) return false;
		if (app.caseFilter === "all") return true;
		const r = lastRunForCase(c.id);
		if (app.caseFilter === "never") return !r;
		if (app.caseFilter === "unjudged") return !!r && !ACTIVE.has(r.status) && !r.verdict;
		const ok = finalPassed(r);
		return app.caseFilter === "pass" ? ok === true : ok === false;
	});
}

export function groupOrder() {
	return [...new Set((app.data?.cases || []).map(groupOf))].sort((a, b) => a.localeCompare(b, "ru"));
}

export async function refresh() {
	try {
		app.data = await api("/api/state");
		app.error = null;
	} catch (e) {
		app.error = e.message;
	}
}

export async function loadBatch() {
	const id = shownBatchId();
	if (!id) {
		app.batch = null;
		return;
	}
	try {
		const b = await api(`/api/batches/${encodeURIComponent(id)}`);
		if (shownBatchId() === id) app.batch = b;
	} catch (e) {
		if (app.batchId === id) app.batchId = null;
		app.batch = null;
	}
}

export async function loadRunDetail(id, force = false) {
	if (!force && runDetails.has(id)) return;
	try {
		runDetails.set(id, await api(`/api/runs/${encodeURIComponent(id)}`));
	} catch {
		runDetails.delete(id);
	}
}

function busy() {
	return (app.batch?.rows || []).some((r) => ACTIVE.has(r.status) || ["queued", "judging"].includes(r.verdict_status));
}

let loadedBuild = null;

function saveView() {
	try {
		sessionStorage.setItem("mimic.view", JSON.stringify({ openRows: [...openRows], expanded: [...expanded], y: scrollY,
			batchId: app.batchId, shotsAll: app.shotsAll, rowFilter: app.rowFilter, caseFilter: app.caseFilter, tagFilter: app.tagFilter, query: app.query }));
	} catch { /* приватное окно */ }
}

function restoreView() {
	let v = null;
	try { v = JSON.parse(sessionStorage.getItem("mimic.view") || "null"); sessionStorage.removeItem("mimic.view"); } catch { v = null; }
	if (!v) return null;
	(v.openRows || []).forEach((id) => openRows.add(id));
	(v.expanded || []).forEach((id) => expanded.add(id));
	Object.assign(app, { batchId: v.batchId ?? app.batchId, shotsAll: !!v.shotsAll, rowFilter: v.rowFilter || "all",
		caseFilter: v.caseFilter || "all", tagFilter: v.tagFilter || "", query: v.query || "" });
	return v;
}

function checkBuild() {
	const b = app.data?.web_build;
	if (!b) return;
	if (loadedBuild === null) loadedBuild = b;
	else if (b !== loadedBuild) {
		saveView();
		location.reload();
	}
}

export async function boot() {
	const view = restoreView();
	const m = location.hash.match(/^#\/(batch|run)\/([^/]+)/);
	if (m && m[1] === "batch") app.batchId = decodeURIComponent(m[2]);
	await refresh();
	if (m && m[1] === "run") {
		const rid = decodeURIComponent(m[2]);
		const r = (app.data?.runs || []).find((x) => x.id === rid);
		if (r?.batch) app.batchId = r.batch;
		openRows.add(rid);
		loadRunDetail(rid, true);
	}
	if (app.parallel === 0) app.parallel = app.data?.settings?.max_parallel || 2;
	if (app.autoJudge === null) app.autoJudge = !!app.data?.settings?.auto_judge;
	await loadBatch();
	checkBuild();
	for (const id of openRows) loadRunDetail(id, true);
	if (view?.y) setTimeout(() => scrollTo(0, view.y), 400);
	addEventListener("beforeunload", saveView);
	let lost = false;
	const tick = async () => {
		await refresh();
		if (app.error) lost = true;
		else if (lost) {
			lost = false;
			toast("Панель перезапустилась — данные обновлены", "info");
		}
		checkBuild();
		await loadBatch();
		for (const id of openRows) {
			const row = (app.batch?.rows || []).find((r) => r.id === id);
			if (row && (ACTIVE.has(row.status) || ["queued", "judging"].includes(row.verdict_status) || runDetails.get(id)?.run?.status !== row.status
				|| runDetails.get(id)?.run?.verdict?.status !== row.verdict_status)) loadRunDetail(id, true);
		}
		setTimeout(tick, busy() || app.data?.active ? 1500 : 4000);
	};
	setTimeout(tick, 1500);
}

export async function openRun(r) {
	app.caseCur = null;
	if (r.batch && app.batchId !== r.batch) {
		app.batchId = r.batch;
		app.batch = null;
		await loadBatch();
	}
	app.rowFilter = "all";
	openRows.clear();
	openRows.add(r.id);
	history.replaceState(null, "", `#/run/${r.id}`);
	app.flashRun = r.id;
	await loadRunDetail(r.id, true);
	for (let k = 0; k < 20; k++) {
		const el = document.querySelector(`[data-run="${CSS.escape(r.id)}"]`);
		if (el) { el.scrollIntoView({ behavior: "smooth", block: "start" }); break; }
		await new Promise((f) => setTimeout(f, 50));
	}
	setTimeout(() => { if (app.flashRun === r.id) app.flashRun = null; }, 1800);
}

export function openBatch(id) {
	app.batchId = id;
	app.batch = null;
	openRows.clear();
	history.replaceState(null, "", id ? `#/batch/${id}` : "#/");
	loadBatch();
	scrollTo({ top: 0, behavior: "smooth" });
}

async function act(fn, ok) {
	try {
		const res = await fn();
		if (ok) toast(ok, "ok");
		await refresh();
		await loadBatch();
		return res;
	} catch (e) {
		toast(e.message, "bad");
		return null;
	}
}

export const selfMode = () => app.data?.engine?.harness === "self";
const shq = (s) => (/^[\w.@%+=:,/-]+$/.test(s) ? s : `'${s.replace(/'/g, "'\\''")}'`);

async function handToAgent(what, cmd) {
	const ok = await copy(`${what}: ${cmd}`);
	toast(ok ? `Скопировано — вставьте агенту в чат: ${cmd}` : `Передайте агенту: ${cmd}`, ok ? "ok" : "warn");
}

export async function startRun(ids) {
	const vis = visibleCases();
	const list = ids || (vis.some((c) => selected.has(c.id)) ? vis.filter((c) => selected.has(c.id)) : vis).filter((c) => !c.error).map((c) => c.id);
	if (!list.length) return toast("Нечего запускать: под фильтр не попал ни один кейс", "warn");
	if (!app.label.trim()) app.label = autoLabel();
	if (selfMode()) return handToAgent("Пройди сам кейсы Mimic в моём браузере", `bin/mimic run ${list.join(" ")} --label ${shq(app.label.trim())}`);
	app.starting = true;
	const body = { case_ids: list, label: app.label.trim(), parallel: Number(app.parallel) || 1, auto_judge: !!app.autoJudge,
		viewport: app.viewport, step_delay: app.noDelay ? 0 : Number(app.stepDelay) || 0, focus: app.uiMode === "focus" && list.length === 1 };
	const res = await act(() => post("/api/batches", body), `Запущено кейсов: ${list.length}`);
	app.starting = false;
	if (res?.id) openBatch(res.id);
}

export async function stopBatch(id) {
	await act(() => post(`/api/batches/${encodeURIComponent(id)}/stop`), "Останавливаю");
}

export async function deleteBatches(ids) {
	if (!ids.length || !confirm(`Удалить запусков: ${ids.length}? Скриншоты и вердикты удалятся тоже.`)) return false;
	let ok = 0;
	for (const id of ids) {
		try {
			await del(`/api/batches/${encodeURIComponent(id)}`);
			ok++;
			if (app.batchId === id) app.batchId = null;
		} catch (e) {
			toast(`${id}: ${e.message}`, "bad");
		}
	}
	toast(`Удалено запусков: ${ok}`, "ok");
	await refresh();
	await loadBatch();
	return true;
}

export async function deleteRunRow(id) {
	if (!confirm("Убрать кейс из запуска? Его скриншоты и вердикт удалятся.")) return;
	openRows.delete(id);
	runDetails.delete(id);
	await act(() => del(`/api/runs/${encodeURIComponent(id)}`), "Кейс убран из запуска");
}

export async function requestJudge(ids) {
	if (!ids.length) return;
	if (selfMode()) return handToAgent("Вынеси вердикт по записи запусков Mimic", `bin/mimic judge ${ids.join(" ")}`);
	await act(() => post("/api/judge", { run_ids: ids }), ids.length > 1 ? `Судья оценит: ${ids.length}` : "Судья смотрит запуск");
	for (const id of ids) if (openRows.has(id)) loadRunDetail(id, true);
}

export async function stopRun(id) {
	await act(() => post(`/api/runs/${encodeURIComponent(id)}/stop`), "Останавливаю");
}

export async function showTab(id) {
	await act(() => post(`/api/runs/${encodeURIComponent(id)}/show`));
}

export async function reloadExtension() {
	await act(() => post("/api/extension/reload"), "Расширение перезагружается");
}

export function openCase(id) { app.caseCur = id; }
export function closeCase() { app.caseCur = null; }
export function stepCase(d) {
	const list = visibleCases().map((c) => c.id);
	const i = list.indexOf(app.caseCur);
	if (i >= 0 && list[i + d]) app.caseCur = list[i + d];
}

export function openLightbox(runId, steps, i) { app.lightbox = { runId, steps, i }; }
export const reportUrl = (q = {}) => "/report.html" + (q.batch ? `?batch=${encodeURIComponent(q.batch)}` : q.label ? `?label=${encodeURIComponent(q.label)}` : "");
