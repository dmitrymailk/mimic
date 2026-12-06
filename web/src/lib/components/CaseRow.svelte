<script>
	import { app, expanded, selected, lastJudgeForCase, lastRunForCase, openCase, startRun, openBatch, openRows, loadRunDetail } from "../state.svelte.js";
	import { clock, STATUS_RU, AGENT_RU, ACTIVE } from "../util.js";
	import CopyBtn from "./CopyBtn.svelte";
	import Pill from "./Pill.svelte";

	let { c } = $props();
	const open = $derived(expanded.has(c.id));
	const judge = $derived(lastJudgeForCase(c.id));
	const last = $derived(lastRunForCase(c.id));
	const history = $derived((app.data?.runs || []).filter((r) => r.case_id === c.id).slice(0, 8));

	function toggle(e) {
		if (e.target.closest("a, button, select, input")) return;
		if (String(window.getSelection?.() || "").length) return;
		open ? expanded.delete(c.id) : expanded.add(c.id);
	}
	function pick(e) { e.currentTarget.checked ? selected.add(c.id) : selected.delete(c.id); }
	function goRun(r) {
		if (r.batch) openBatch(r.batch);
		openRows.add(r.id);
		loadRunDetail(r.id, true);
	}
</script>

<div class="flex gap-2.5 border-b border-slate-100 px-3 py-1.5 hover:bg-indigo-50/40 dark:border-slate-800 dark:hover:bg-slate-800/60 {open ? 'bg-indigo-50/60 dark:bg-slate-800/60' : ''}">
	<input type="checkbox" checked={selected.has(c.id)} onchange={pick} class="mt-0.5 cursor-pointer rounded border-slate-300 text-indigo-600 focus:ring-indigo-500" title="отметить для запуска" />
	<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
	<span class="min-w-0 flex-1 cursor-pointer text-xs leading-snug" onclick={toggle} title="{c.title} — {open ? 'свернуть' : 'развернуть'}">
		<span class="flex flex-wrap items-start gap-x-2 gap-y-1">
			<span class="min-w-[200px] flex-1">
				<span class="block text-[12.5px] font-medium text-slate-900 dark:text-white">{c.title}</span>
				<span class="mt-0.5 block whitespace-pre-wrap text-[12px] leading-snug text-slate-600 dark:text-slate-300">{c.steps}</span>
			</span>
			<span class="flex shrink-0 items-center gap-1">
				<CopyBtn text={c.steps} label="⧉" />
				<button onclick={() => startRun([c.id])} disabled={!!c.error} title="запустить один этот кейс"
					class="rounded-md border border-indigo-300 bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-40 dark:border-indigo-800 dark:bg-indigo-950 dark:text-indigo-300">▶</button>
			</span>
		</span>
		{#if c.files?.length}
			<span class="mt-1 flex flex-wrap gap-1">
				{#each c.files as f (f)}<span class="rounded-md border px-1.5 py-0.5 text-[11px] {c.missing_files?.includes(f) ? 'border-rose-300 text-rose-600' : 'border-slate-200 text-slate-500 dark:border-slate-700'}">📎 {f}</span>{/each}
			</span>
		{/if}
		<span class="mt-1 flex flex-wrap items-center gap-1 text-[11px] text-slate-400">
			<span class="font-mono">{c.id}</span>
			{#each c.tags || [] as t (t)}<span>· {t}</span>{/each}
			· <span class="font-medium text-indigo-600 dark:text-indigo-400">{open ? "▾ свернуть" : "▸ подробнее"}</span>
			{#if c.error}<Pill text="ошибка в YAML" kind="bad" title={c.error} />{/if}
			{#if last && ACTIVE.has(last.status)}<Pill text={STATUS_RU[last.status]} kind="run" />{/if}
			{#if judge}<span title="последний вердикт судьи{app.slice ? ` по метке ${app.slice}` : ''}, {clock(judge.created)}{judge.count > 1 ? ` (оценено запусков: ${judge.count})` : ''}{judge.verdict_reason ? ' — ' + judge.verdict_reason : ''}"><Pill text={`судья ${judge.verdict === "pass" ? "✓" : "✗"} ${clock(judge.created).slice(0, 5)}${judge.count > 1 ? " ×" + judge.count : ""}`} kind={judge.verdict === "pass" ? "ok" : "bad"} /></span>
			{:else if last && last.driver_status}<Pill text={AGENT_RU[last.driver_status] || last.driver_status} kind="muted" />{/if}
		</span>
	</span>
</div>
{#if open}
	<div class="border-b border-slate-100 bg-slate-50/70 px-4 py-3 text-xs dark:border-slate-800 dark:bg-slate-800/40">
		<div class="grid gap-2 sm:grid-cols-2">
			<div><div class="mb-0.5 font-semibold uppercase tracking-wide text-slate-400">ждём</div><div class="whitespace-pre-wrap text-slate-700 dark:text-slate-200">{c.expect || "—"}</div></div>
			<div class="space-y-1">
				<div><span class="text-slate-400">адрес</span> <a href={(c.url || "").replace("{panel}", location.origin)} target="_blank" rel="noopener" class="break-all text-indigo-700 hover:underline dark:text-indigo-300">{(c.url || "").replace("{panel}", location.origin)}</a></div>
				<div class="flex items-center gap-1"><span class="text-slate-400">файл</span> <span class="truncate font-mono">{c.id}.yaml</span><CopyBtn text={`${app.data.paths.cases}/${c.id}.yaml`} label="⧉ путь" /></div>
				<button onclick={() => openCase(c.id)} class="text-indigo-700 hover:underline dark:text-indigo-300">разбор кейса на весь экран ↗</button>
			</div>
		</div>
		{#if history.length}
			<div class="mt-2 font-semibold uppercase tracking-wide text-slate-400">запуски кейса</div>
			<div class="mt-1 space-y-0.5">
				{#each history as r (r.id)}
					<button onclick={() => goRun(r)} class="flex w-full items-center gap-2 rounded px-1 py-0.5 text-left hover:bg-white dark:hover:bg-slate-900">
						<span class="w-24 tabular-nums text-slate-500">{clock(r.created)}</span>
						<span class="w-28 truncate font-mono text-slate-500">{r.label}</span>
						{#if r.verdict}<Pill text={r.verdict === "pass" ? "судья ✓" : "судья ✗"} kind={r.verdict === "pass" ? "ok" : "bad"} />
						{:else if r.driver_status}<Pill text={AGENT_RU[r.driver_status]} kind="muted" />
						{:else}<Pill text={STATUS_RU[r.status] || r.status} kind={ACTIVE.has(r.status) ? "run" : "warn"} />{/if}
						<span class="min-w-0 flex-1 truncate text-slate-500">{r.verdict_reason || r.error || ""}</span>
					</button>
				{/each}
			</div>
		{/if}
	</div>
{/if}
