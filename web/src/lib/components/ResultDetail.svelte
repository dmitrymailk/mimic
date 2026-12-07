<script>
	import { runDetails, requestJudge, showTab, stopRun } from "../state.svelte.js";
	import { ACTIVE, AGENT_RU, clock } from "../util.js";
	import CopyBtn from "./CopyBtn.svelte";
	import StepsSlider from "./StepsSlider.svelte";

	let { v } = $props();
	const d = $derived(runDetails.get(v.id));
	const r = $derived(d?.run);
	const steps = $derived(d?.steps || []);
	const tr = $derived(d?.transcript || []);
	const jsteps = $derived(d?.judge_steps || []);
	const jtr = $derived(d?.judge_transcript || []);
	let siteOpen = $state(false);
	let atJ = $state(null);
	const j = $derived(r?.verdict);
	const active = $derived(ACTIVE.has(v.status));
	let shotsOpen = $state(true);
	let at = $state(null);
	function jump(n) {
		const k = steps.findIndex((s) => s.n === n);
		if (k >= 0) { at = k; shotsOpen = true; }
	}
	const args = (input) => Object.entries(input || {}).filter(([k]) => k !== "what").map(([k, x]) => `${k}=${JSON.stringify(x)}`).join(", ");
	const judgeText = $derived(j?.status === "done" ? `Запуск Mimic ${v.id} (${v.case_id}): судья — ${j.verdict === "pass" ? "пройден" : "не пройден"}. ${j.reason}` : "");
</script>

{#if !d}
	<span class="text-slate-400">загрузка…</span>
{:else}
	{#if j?.status === "done"}
		<div class="mb-3 rounded-xl px-4 py-3 ring-1 {j.verdict === 'pass' ? 'bg-emerald-50 ring-emerald-200 dark:bg-emerald-950/40 dark:ring-emerald-900' : 'bg-rose-50 ring-rose-200 dark:bg-rose-950/40 dark:ring-rose-900'}">
			<div class="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-[13px] font-semibold {j.verdict === 'pass' ? 'text-emerald-800 dark:text-emerald-300' : 'text-rose-800 dark:text-rose-300'}">
				<span>Вердикт судьи: {j.verdict === "pass" ? "✓ тест пройден" : "✗ тест не пройден"}</span>
				<span class="text-[11px] font-normal text-slate-500">{clock(j.at)} · {j.by === "agent" ? "вынес агент обвязки" : j.engine || j.model}{j.by !== "agent" && j.vision === false ? " · без картинок" : ""}</span>
				<span class="ml-auto"><CopyBtn text={judgeText} label="⧉ ответ судьи" /></span>
			</div>
			<div class="mt-1 text-[13px] leading-snug text-slate-800 dark:text-slate-100">{j.reason}</div>
			{#if j.checked}
				<div class="mt-1 text-[12px] leading-snug text-slate-600 dark:text-slate-300"><b class="font-semibold">Проверил на сайте:</b> {j.checked}</div>
			{/if}
			{#if j.evidence_steps?.length}
				<div class="mt-1.5 flex flex-wrap items-center gap-1 text-[11px] text-slate-500">доказательства:
					{#each j.evidence_steps as n (n)}<button onclick={() => jump(n)} class="rounded-md border border-slate-300 bg-white/70 px-1.5 hover:bg-white dark:border-slate-600 dark:bg-slate-900/40">шаг {n}</button>{/each}
				</div>
			{/if}
		</div>
	{#if jsteps.length}
		<div class="-mt-1 mb-3">
			<button class="mb-1.5 text-[12px] font-semibold text-slate-500 hover:text-slate-800 dark:hover:text-slate-200" onclick={() => (siteOpen = !siteOpen)}>
				{siteOpen ? "▾" : "▸"} Что судья смотрел на сайте · {jsteps.length}</button>
			{#if siteOpen}<StepsSlider runId={v.id} steps={jsteps} bind:at={atJ} />{/if}
		</div>
	{/if}
	{:else if j && ["queued", "judging"].includes(j.status)}
		<div class="mb-3 rounded-xl bg-violet-50 px-4 py-2.5 text-[12.5px] text-violet-900 ring-1 ring-violet-200 dark:bg-violet-950/40 dark:text-violet-200 dark:ring-violet-900">
			{j.status === "queued" ? "Судья в очереди…" : "Судья смотрит запись запуска…"}</div>
	{:else if j?.status === "error"}
		<div class="mb-3 rounded-xl bg-amber-50 px-4 py-2.5 text-[12.5px] text-amber-900 ring-1 ring-amber-200 dark:bg-amber-950/40 dark:text-amber-200 dark:ring-amber-900">Судья не справился: {j.error}</div>
	{:else if !active}
		<div class="mb-3 rounded-xl bg-amber-50 px-4 py-2.5 text-[12.5px] text-amber-900 ring-1 ring-amber-200 dark:bg-amber-950/40 dark:text-amber-200 dark:ring-amber-900">
			Судья ещё не смотрел этот запуск — «⚖ оценить» ниже, или скопируйте ID запуска агенту.</div>
	{/if}

	<div class="mb-3 rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-900">
		<div class="mb-1 flex flex-wrap items-center gap-1.5">
			<span class="mr-auto text-[11px] font-semibold uppercase tracking-wide text-slate-400">Итог агента{r.driver ? ` · ${AGENT_RU[r.driver.status] || r.driver.status}` : ""}</span>
			<CopyBtn text={v.id} label="⧉ ID для агента" />
			<CopyBtn text={`bin/mimic show ${v.id}`} label="⧉ mimic show" />
			{#if active}
				<button onclick={() => showTab(v.id)} class="rounded-md border px-1.5 py-0.5 text-[11px] text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-white/10">👁 вкладка</button>
				<button onclick={() => stopRun(v.id)} class="rounded-md border border-rose-300 px-1.5 py-0.5 text-[11px] text-rose-600 hover:bg-rose-50 dark:border-rose-800">остановить</button>
			{:else}
				<button onclick={() => requestJudge([v.id])} disabled={j && ["queued", "judging"].includes(j.status)}
					class="rounded-md border border-amber-300 px-1.5 py-0.5 text-[11px] text-amber-800 hover:bg-amber-50 disabled:opacity-40 dark:border-amber-800 dark:text-amber-300 dark:hover:bg-amber-950">⚖ {j?.status === "done" ? "переоценить" : "оценить"}</button>
			{/if}
		</div>
		{#if r.driver}<div class="whitespace-pre-wrap text-[13px]">{r.driver.summary}</div>{/if}
		{#if r.error}<div class="mt-1 whitespace-pre-wrap text-[13px] text-rose-700 dark:text-rose-300">{r.error}</div>{/if}
		{#if !r.driver && !r.error}<div class="text-slate-400">{active ? "агент ещё работает…" : "итога нет"}</div>{/if}
		<div class="mt-1.5 text-[11px] text-slate-400">{r.engine || ""}{r.actual_model ? ` · ${r.actual_model}` : ""}{r.stats?.turns ? ` · ходов ${r.stats.turns}` : ""}</div>
	</div>

	{#if steps.length}
		<div class="mb-2">
			<button class="mb-1.5 text-[12px] font-semibold text-slate-500 hover:text-slate-800 dark:hover:text-slate-200" onclick={() => (shotsOpen = !shotsOpen)}>
				{shotsOpen ? "▾" : "▸"} Шаги со скриншотами · {steps.length}</button>
			{#if shotsOpen}<StepsSlider runId={v.id} {steps} bind:at />{/if}
		</div>
	{/if}
	{#snippet trace(list)}
		<ol class="scroll-thin mt-1 max-h-[420px] space-y-1 overflow-y-auto rounded-lg border border-slate-200 bg-white p-2 text-[12.5px] dark:border-slate-700 dark:bg-slate-900">
			{#each list as e, k (k)}
				{#if e.kind === "text"}<li class="whitespace-pre-wrap rounded bg-slate-50 px-2 py-1 dark:bg-slate-800">💬 {e.text}</li>
				{:else if e.kind === "tool"}<li class="font-mono text-[11.5px] text-violet-700 dark:text-violet-300">→ {e.name}({args(e.input)})</li>
				{:else if e.kind === "result"}<li class="truncate font-mono text-[11px] {e.error ? 'text-rose-600' : 'text-slate-500'}" title={e.text}>{e.error ? "✗" : "✓"} {(e.text || "").split("\n")[0]}</li>
				{:else if e.kind === "retry"}<li class="text-[11px] text-amber-600">↻ API: {e.error} (HTTP {e.status}), попытка {e.attempt}/{e.max}</li>
				{:else if e.kind === "init"}<li class="text-[11px] text-slate-400">{e.model ? `модель ${e.model}` : "старт"}{e.mcp ? ` · MCP ${e.mcp}` : ""}</li>
				{:else if e.kind === "end"}<li class="text-[11px] text-slate-400">конец{e.turns ? ` · ходов ${e.turns}` : ""}{e.cost_usd ? ` · $${e.cost_usd.toFixed(3)}` : ""}{e.error ? ` · ${e.error}` : ""}</li>{/if}
			{/each}
		</ol>
	{/snippet}
	{#if tr.length}
		<details>
			<summary class="py-0.5 text-[12px] text-slate-500 hover:text-slate-800">для отладки: ход агента — {tr.filter((e) => e.kind === "tool").length} действий, мысли и ответы инструментов</summary>
			{@render trace(tr)}
		</details>
	{/if}
	{#if jtr.length}
		<details>
			<summary class="py-0.5 text-[12px] text-slate-500 hover:text-slate-800">для отладки: ход судьи — {jtr.filter((e) => e.kind === "tool").length} действий</summary>
			{@render trace(jtr)}
		</details>
	{/if}
{/if}
