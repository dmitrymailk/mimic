<script>
	import { app, closeCase, stepCase, visibleCases, startRun, openBatch, openRows, loadRunDetail } from "../state.svelte.js";
	import { clock, fmtTime, AGENT_RU, STATUS_RU, ACTIVE } from "../util.js";
	import CopyBtn from "./CopyBtn.svelte";
	import Pill from "./Pill.svelte";

	const id = $derived(app.caseCur);
	const c = $derived(id ? (app.data?.cases || []).find((x) => x.id === id) : null);
	const nav = $derived(visibleCases().map((x) => x.id));
	const runs = $derived(id ? (app.data?.runs || []).filter((r) => r.case_id === id) : []);

	function keys(e) {
		if (!app.caseCur || app.lightbox) return;
		if (e.key === "Escape") return closeCase();
		if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
		if (e.key === "ArrowLeft") stepCase(-1);
		if (e.key === "ArrowRight") stepCase(1);
	}
	function goRun(r) {
		closeCase();
		if (r.batch) openBatch(r.batch);
		openRows.add(r.id);
		loadRunDetail(r.id, true);
	}
	const btn = "rounded-lg border border-slate-200 px-2.5 py-1 text-sm hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800";
</script>

<svelte:window onkeydown={keys} />

{#if c}
	<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
	<div class="fixed inset-0 z-30 bg-slate-900/50 backdrop-blur-[1px]" onclick={closeCase}></div>
	<div class="fixed inset-2 z-40 flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl sm:inset-4 dark:border-slate-800 dark:bg-slate-900">
		<div class="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-5 py-3 dark:border-slate-800">
			<div class="min-w-0 flex-1">
				<div class="flex items-center gap-2"><span class="font-mono text-xs font-semibold text-indigo-600 dark:text-indigo-400">{c.id}</span>
					<CopyBtn text={c.id} label="⧉" /><span class="text-xs text-slate-400">{nav.indexOf(c.id) + 1} / {nav.length}</span></div>
				<h3 class="text-base font-semibold leading-snug">{c.title}</h3>
				<div class="mt-0.5 text-xs text-slate-500">{(c.tags || []).join(", ") || "без тегов"} · {app.data.paths.cases}/{c.id}.yaml <CopyBtn text={`${app.data.paths.cases}/${c.id}.yaml`} label="⧉" /></div>
			</div>
			<div class="flex flex-wrap items-center gap-2">
				<button class={btn} title="предыдущий (←)" onclick={() => stepCase(-1)}>←</button>
				<button class={btn} title="следующий (→)" onclick={() => stepCase(1)}>→</button>
				<button class="rounded-lg bg-indigo-600 px-3 py-1 text-sm font-semibold text-white hover:bg-indigo-700" onclick={() => { startRun([c.id]); closeCase(); }}>▶ запустить</button>
				<button class="{btn} text-slate-500" onclick={closeCase}>закрыть ✕</button>
			</div>
		</div>
		<div class="grid min-h-0 flex-1 grid-cols-1 overflow-hidden lg:grid-cols-2">
			<div class="scroll-thin min-h-0 space-y-4 overflow-y-auto border-slate-200 p-5 text-sm lg:border-r dark:border-slate-800">
				<div><div class="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">Адрес</div>
					<a href={(c.url || "").replace("{panel}", location.origin)} target="_blank" rel="noopener" class="break-all text-indigo-700 hover:underline dark:text-indigo-300">{(c.url || "").replace("{panel}", location.origin)}</a></div>
				<div><div class="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">Что делает пользователь</div><div class="whitespace-pre-wrap">{c.steps}</div></div>
				<div><div class="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">Что должно получиться</div><div class="whitespace-pre-wrap">{c.expect || "—"}</div></div>
				{#if c.files?.length}<div><div class="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">Файлы</div>
					{#each c.files as f (f)}<div class="font-mono text-xs {c.missing_files?.includes(f) ? 'text-rose-600' : ''}">📎 {f}{c.missing_files?.includes(f) ? " — нет в папке кейсов" : ""}</div>{/each}</div>{/if}
				{#if c.error}<div class="rounded-lg bg-rose-50 px-3 py-2 text-rose-800 dark:bg-rose-950 dark:text-rose-200">{c.error}</div>{/if}
			</div>
			<div class="scroll-thin min-h-0 overflow-y-auto p-5 text-sm">
				<div class="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-400">Запуски кейса · {runs.length}</div>
				{#each runs as r (r.id)}
					<button onclick={() => goRun(r)} class="mb-2 block w-full rounded-xl border border-slate-200 px-3 py-2 text-left hover:border-indigo-400 dark:border-slate-700">
						<div class="flex flex-wrap items-center gap-2 text-xs">
							<span class="tabular-nums text-slate-500">{clock(r.created)}</span><span class="font-mono text-slate-500">{r.label}</span>
							{#if r.verdict}<Pill text={r.verdict === "pass" ? "судья: пройден" : "судья: не пройден"} kind={r.verdict === "pass" ? "ok" : "bad"} />{/if}
							{#if r.driver_status}<Pill text={AGENT_RU[r.driver_status]} kind="muted" />{:else}<Pill text={STATUS_RU[r.status] || r.status} kind={ACTIVE.has(r.status) ? "run" : "warn"} />{/if}
							<span class="ml-auto text-slate-400">{fmtTime(r.duration)} · {r.steps} ш.</span>
						</div>
						{#if r.verdict_reason || r.error || r.driver_summary}<div class="mt-1 text-[13px] text-slate-600 dark:text-slate-300">{r.verdict_reason || r.error || r.driver_summary}</div>{/if}
					</button>
				{:else}<div class="text-slate-500">ещё не запускался</div>{/each}
			</div>
		</div>
	</div>
{/if}
