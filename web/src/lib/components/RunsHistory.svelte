<script>
	import { SvelteSet } from "svelte/reactivity";
	import { app, openBatch, deleteBatches, reportUrl, shownBatchId } from "../state.svelte.js";
	import { clock, fmtTime, fmt } from "../util.js";

	const th = "px-3 py-2 font-medium";
	const picked = new SvelteSet();
	let labelFilter = $state("");
	const all = $derived(app.data?.batches || []);
	const rows = $derived(labelFilter ? all.filter((r) => r.label === labelFilter) : all);
	const allPicked = $derived(rows.length > 0 && rows.every((r) => picked.has(r.id)));
	const idle = (rs) => rs.filter((r) => !r.running);

	function toggleAll(e) {
		if (e.currentTarget.checked) rows.forEach((r) => picked.add(r.id));
		else picked.clear();
	}
	async function remove(rs) {
		const ids = idle(rs).map((r) => r.id);
		if (await deleteBatches(ids)) ids.forEach((id) => picked.delete(id));
	}
	const stop = (e) => e.stopPropagation();
</script>

<section class="rounded-xl border border-slate-200 bg-white p-3 shadow-sm dark:border-slate-800 dark:bg-slate-900">
	<div class="mb-2 flex flex-wrap items-center gap-3">
		<h2 class="text-sm font-semibold">История запусков</h2>
		{#if all.length}
			<a href={reportUrl({ label: labelFilter })} target="_blank" rel="noopener"
				title={labelFilter ? `сводка по метке «${labelFilter}»: последний запуск каждого кейса под ней` : "готовая сводка одной страницей: по каждому кейсу — его последний запуск"}
				class="rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950 dark:text-indigo-300">📋 {labelFilter ? `сводка по метке ${labelFilter}` : "сводка по последним запускам"}</a>
		{/if}
		{#if labelFilter}
			<span class="inline-flex items-center gap-1 rounded-full border border-indigo-300 bg-white px-2.5 py-0.5 text-xs text-indigo-700 dark:border-indigo-800 dark:bg-slate-900 dark:text-indigo-300">
				метка: <b>{labelFilter}</b> · {rows.length}
				<button onclick={() => (labelFilter = "")} title="снять фильтр по метке" class="ml-0.5 rounded px-1 text-indigo-400 hover:bg-indigo-50 hover:text-indigo-700 dark:hover:bg-slate-800">✕</button>
			</span>
		{/if}
		{#if picked.size}
			<button onclick={() => remove(all.filter((r) => picked.has(r.id)))}
				class="rounded-lg border border-rose-300 px-3 py-1 text-xs font-semibold text-rose-600 hover:bg-rose-50 dark:border-rose-800 dark:text-rose-400 dark:hover:bg-rose-950">🗑 удалить выбранные ({picked.size})</button>
			<button onclick={() => picked.clear()} class="text-xs text-slate-500 hover:text-slate-800">снять выбор</button>
		{/if}
		<span class="ml-auto text-xs text-slate-500 dark:text-slate-400">~/.mimic/batches · клик по строке открывает отчёт</span>
		{#if all.length}
			<button onclick={() => remove(all)} title="удалить из истории все законченные запуски"
				class="rounded-lg border border-rose-300 bg-rose-50 px-3 py-1 text-xs font-semibold text-rose-700 hover:bg-rose-100 dark:border-rose-800 dark:bg-rose-950 dark:text-rose-300">🗑 очистить всё ({idle(all).length})</button>
		{/if}
	</div>
	<div class="scroll-thin overflow-auto rounded-lg border border-slate-200 dark:border-slate-800">
		<table class="w-full text-sm">
			<thead class="bg-slate-50 text-xs text-slate-500 dark:bg-slate-800 dark:text-slate-400">
				<tr>
					<th class="w-8 px-3 py-2"><input type="checkbox" checked={allPicked} onchange={toggleAll} title="выбрать все" class="cursor-pointer rounded border-slate-300 text-indigo-600 focus:ring-indigo-500" /></th>
					<th class="{th} text-left">Начало</th><th class="{th} text-left">Метка</th><th class="{th} text-left">Модель</th>
					<th class="{th} text-right">Прошло</th><th class="{th} text-right">p50</th><th class="{th} text-right">Стена</th><th class="{th} text-right">$</th><th class="w-8"></th>
				</tr>
			</thead>
			<tbody class="divide-y divide-slate-100 dark:divide-slate-800">
				{#each rows as r (r.id)}
					<tr class="group cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/60 {picked.has(r.id) ? 'bg-rose-50/40 dark:bg-rose-950/20' : ''} {shownBatchId() === r.id ? 'bg-indigo-50/50 dark:bg-indigo-950/20' : ''}" onclick={() => openBatch(r.id)}>
						<td class="px-3 py-2"><input type="checkbox" checked={picked.has(r.id)} onclick={stop}
							onchange={(e) => (e.currentTarget.checked ? picked.add(r.id) : picked.delete(r.id))} class="cursor-pointer rounded border-slate-300 text-indigo-600 focus:ring-indigo-500" /></td>
						<td class="px-3 py-2 text-xs tabular-nums">{clock(r.created)}</td>
						<td class="px-3 py-2 font-medium">
							<button type="button" onclick={(e) => { stop(e); labelFilter = labelFilter === r.label ? "" : r.label; }}
								title={labelFilter === r.label ? "снять фильтр по метке" : `только запуски с меткой «${r.label}»; затем «📋 сводка по метке»`}
								class="text-left text-indigo-700 underline decoration-indigo-300 decoration-dotted underline-offset-4 hover:decoration-solid dark:text-indigo-300">{r.label}</button>
							{#if r.running}<span class="ml-1.5 text-[11px] font-normal text-amber-600">идёт {r.done}/{r.total}</span>{/if}
						</td>
						<td class="max-w-[220px] truncate px-3 py-2 text-xs text-slate-500" title={r.engine || ""}>{(r.engine || "").split(" · ").pop()}</td>
						<td class="px-3 py-2 text-right tabular-nums">
							{r.pass}/{r.total} {r.total && r.pass === r.total ? "🟢" : ""}
							{#if r.pass + r.fail + r.wait}
								<div class="whitespace-nowrap text-[10.5px] text-slate-400">судья <span class="text-emerald-600 dark:text-emerald-400">{r.pass}✓</span> <span class="text-rose-600 dark:text-rose-400">{r.fail}✗</span>{#if r.wait} <span class="text-amber-600 dark:text-amber-400">{r.wait} ждут</span>{/if}</div>
							{/if}
						</td>
						<td class="px-3 py-2 text-right text-xs tabular-nums">{fmt(r.p50_sec, 0)}</td>
						<td class="px-3 py-2 text-right text-xs tabular-nums">{fmtTime(r.wall_sec)}</td>
						<td class="px-3 py-2 text-right text-xs tabular-nums">{r.cost_usd == null ? "—" : fmt(r.cost_usd, 3)}</td>
						<td class="px-2 py-2 text-right">
							<button onclick={(e) => { stop(e); remove([r]); }} disabled={r.running} title={r.running ? "идёт — удалять можно после конца" : "удалить из истории"}
								class="rounded-md px-1.5 py-0.5 text-slate-300 hover:bg-rose-50 hover:text-rose-600 group-hover:text-slate-500 disabled:opacity-30 dark:hover:bg-rose-950">✕</button>
						</td>
					</tr>
				{:else}
					<tr><td colspan="9" class="px-3 py-6 text-center text-xs text-slate-500">запусков пока не было</td></tr>
				{/each}
			</tbody>
		</table>
	</div>
</section>
