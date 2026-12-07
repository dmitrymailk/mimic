<script>
	import { app, openRows, openCase, loadRunDetail, requestJudge, deleteRunRow } from "../state.svelte.js";
	import { ACTIVE, AGENT_RU, STATUS_RU, finalPassed, fmtTime, groupOf } from "../util.js";
	import CopyBtn from "./CopyBtn.svelte";
	import Pill from "./Pill.svelte";
	import ResultDetail from "./ResultDetail.svelte";

	let { rows } = $props();
	const shown = $derived(rows.filter((v) => app.rowFilter === "all" || (app.rowFilter === "fail" ? finalPassed(v) === false : finalPassed(v) === true))
		.slice().sort((a, b) => groupOf(a).localeCompare(groupOf(b), "ru") || String(a.case_id).localeCompare(String(b.case_id))));
	const judged = $derived.by(() => {
		const done = rows.filter((v) => !ACTIVE.has(v.status));
		return { pass: done.filter((v) => v.verdict === "pass").length, fail: done.filter((v) => v.verdict === "fail").length,
			wait: done.filter((v) => !v.verdict && !["queued", "judging"].includes(v.verdict_status)).length,
			judging: rows.filter((v) => ["queued", "judging"].includes(v.verdict_status)).length };
	});
	const waiting = $derived(rows.filter((v) => !ACTIVE.has(v.status) && !v.verdict && !["queued", "judging"].includes(v.verdict_status)).map((v) => v.id));
	const anyOpen = $derived(shown.some((v) => openRows.has(v.id)));
	const allOpen = $derived(shown.length > 0 && app.shotsAll && shown.every((v) => openRows.has(v.id)));
	function toggleAll() {
		app.shotsAll = !allOpen;
		if (allOpen) shown.forEach((v) => openRows.delete(v.id));
		else shown.forEach((v) => { openRows.add(v.id); loadRunDetail(v.id); });
	}
	function toggle(e, id) {
		if (e.target.closest("a, button")) return;
		if (openRows.has(id)) openRows.delete(id);
		else { openRows.add(id); loadRunDetail(id, true); }
	}
</script>

<div class="mb-3 flex flex-wrap items-center gap-2">
	<div class="flex gap-1 rounded-lg bg-slate-100 p-1 text-xs dark:bg-slate-800">
		{#each [["all", "все"], ["fail", "красные"], ["pass", "зелёные"]] as [f, t] (f)}
			<button onclick={() => (app.rowFilter = f)} class="rounded-md px-2.5 py-1 font-medium {app.rowFilter === f ? 'bg-white text-slate-900 shadow-sm dark:bg-slate-700 dark:text-white' : 'text-slate-500'}">{t}</button>
		{/each}
	</div>
	{#if app.rowFilter !== "all"}<span class="text-xs text-slate-500">{shown.length} из {rows.length}</span>{/if}
	{#if shown.length}
		<button onclick={toggleAll} class="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
			title="раскрыть все строки вместе со скриншотами — смотреть запуск подряд">{allOpen ? "▴ свернуть все" : "▾ развернуть все"}</button>
	{/if}
	{#if judged.pass + judged.fail + judged.wait + judged.judging}
		<span class="text-xs text-slate-500">судья:
			<span class="text-emerald-600 dark:text-emerald-400">{judged.pass} ✓</span> ·
			<span class="text-rose-600 dark:text-rose-400">{judged.fail} ✗</span> ·
			<span class={judged.wait ? "text-amber-600 dark:text-amber-400" : ""}>{judged.wait} ждут</span>{#if judged.judging} · <span class="text-violet-600">{judged.judging} оценивает</span>{/if}</span>
	{/if}
	{#if waiting.length}
		<button onclick={() => requestJudge(waiting)} title="позвать судью на все запуски этой таблицы без вердикта"
			class="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-300">⚖ оценить ждущие ({waiting.length})</button>
	{/if}
	<span class="text-xs text-slate-400" title="модель судьи из config.yaml">● судья: {app.data?.engine?.judge_model || "модель по умолчанию"}</span>
	<div class="ml-auto">{#if app.batchId}<a href="#top" onclick={(e) => { e.preventDefault(); app.batchId = null; }} class="text-xs text-indigo-600 hover:underline dark:text-indigo-400">← к текущему запуску</a>{/if}</div>
</div>

<div class="rounded-lg border border-slate-200 dark:border-slate-800 {anyOpen ? '' : 'scroll-thin max-h-[calc(100vh-330px)] overflow-auto'}">
	<table class="w-full table-fixed text-sm">
		<colgroup><col class="w-28" /><col /><col class="w-36" /><col class="w-16" /><col class="w-14" /></colgroup>
		<thead class="{anyOpen ? '' : 'sticky top-0 z-10'} bg-slate-50 text-xs text-slate-500 dark:bg-slate-800 dark:text-slate-400">
			<tr>
				<th class="px-3 py-2 text-left font-medium">Запуск</th><th class="px-3 py-2 text-left font-medium">Кейс</th>
				<th class="px-3 py-2 text-left font-medium">Вердикт</th><th class="px-3 py-2 text-right font-medium">Время</th>
				<th class="px-3 py-2 text-right font-medium">Шаги</th>
			</tr>
		</thead>
		<tbody class="divide-y divide-slate-100 dark:divide-slate-800">
			{#each shown as v (v.id)}
				{@const fp = finalPassed(v)}
				<tr data-run={v.id} class="scroll-mt-16 cursor-pointer align-top transition-colors duration-700 hover:bg-slate-50 dark:hover:bg-slate-800/60 {app.flashRun === v.id ? 'bg-indigo-100 dark:bg-indigo-900/50' : ''}" onclick={(e) => toggle(e, v.id)}>
					<td class="px-3 py-2">
						<div class="flex flex-col items-start gap-1">
							<CopyBtn text={v.id} label="⧉ ID" />
							{#if ACTIVE.has(v.status)}<Pill text={STATUS_RU[v.status]} kind="run" />{:else if v.status !== "done"}<Pill text={STATUS_RU[v.status] || v.status} kind="warn" />{/if}
							{#if !ACTIVE.has(v.status)}<button type="button" onclick={() => deleteRunRow(v.id)} title="убрать кейс из запуска: итоги пересчитаются"
								class="rounded-md px-1.5 py-0.5 text-[11px] text-slate-400 hover:bg-rose-50 hover:text-rose-600 dark:hover:bg-rose-950/40">✕ убрать</button>{/if}
						</div>
					</td>
					<td class="px-3 py-2">
						<div class="font-mono text-xs font-semibold text-slate-700 dark:text-slate-200">
							<a href="#case={v.case_id}" onclick={(e) => { e.preventDefault(); openCase(v.case_id); }} class="hover:underline" title="разбор кейса">{v.case_id}</a>
							<span class="font-sans font-normal text-slate-500">· {v.title}</span>
						</div>
						<div class="flex max-w-[680px] items-start gap-2">
							<div class="flex-1 whitespace-pre-wrap text-xs text-slate-700 dark:text-slate-200">{v.steps_text}</div>
							<CopyBtn text={v.steps_text} label="⧉" />
						</div>
						{#if v.verdict && v.verdict_reason}
							<div class="mt-1 max-w-[680px] rounded-md px-2 py-1 text-[12px] leading-snug {v.verdict === 'pass' ? 'bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-rose-50 text-rose-800 dark:bg-rose-950/40 dark:text-rose-300'}">{v.verdict === "pass" ? "✓" : "✗"} {v.verdict_reason}</div>
						{:else if v.error}
							<div class="mt-1 max-w-[680px] rounded-md bg-amber-50 px-2 py-1 text-[12px] text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">{v.error}</div>
						{:else if ACTIVE.has(v.status) && v.last_step}
							<div class="mt-1 text-[12px] text-slate-500">шаг {v.steps}: {v.last_step}</div>
						{/if}
					</td>
					<td class="px-3 py-2">
						<div class="flex flex-col items-start gap-1">
							{#if v.verdict}<span class="text-sm font-semibold {v.verdict === 'pass' ? 'text-emerald-600' : 'text-rose-600'}">{v.verdict === "pass" ? "✓ пройден" : "✗ не пройден"}</span>
							{:else if ["queued", "judging"].includes(v.verdict_status)}<Pill text="судья смотрит…" kind="info" />
							{:else if fp !== null}<span class="text-xs text-slate-400">судьи нет</span>{/if}
							{#if v.driver_status}<span class="text-[11px] {v.driver_status === 'passed' ? 'text-slate-500' : 'text-amber-600'}">{AGENT_RU[v.driver_status]}</span>{/if}
						</div>
					</td>
					<td class="px-3 py-2 text-right text-xs tabular-nums">{fmtTime(v.duration)}</td>
					<td class="px-3 py-2 text-right text-xs tabular-nums">{v.steps}</td>
				</tr>
				{#if openRows.has(v.id)}
					<tr><td colspan="5" class="min-w-0 break-words bg-slate-50 px-4 py-3 text-xs dark:bg-slate-800/40"><ResultDetail {v} /></td></tr>
				{/if}
			{:else}
				<tr><td colspan="5" class="px-3 py-8 text-center text-xs text-slate-500">пока пусто</td></tr>
			{/each}
		</tbody>
	</table>
</div>
