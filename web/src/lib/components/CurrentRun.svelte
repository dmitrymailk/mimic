<script>
	import { app, shownBatchId, reportUrl, stopBatch } from "../state.svelte.js";
	import { ACTIVE, clock, finalPassed, fmt, fmtTime, groupOf } from "../util.js";
	import Pill from "./Pill.svelte";
	import VerdictsTable from "./VerdictsTable.svelte";

	const b = $derived(app.batch?.batch);
	const rows = $derived(app.batch?.rows || []);
	const fresh = $derived(!!b && b.id === app.data?.active);
	const judged = $derived.by(() => {
		const done = rows.filter((v) => !ACTIVE.has(v.status));
		return { done: done.length, passed: done.filter((v) => finalPassed(v) === true).length,
			pass: done.filter((v) => v.verdict === "pass").length, fail: done.filter((v) => v.verdict === "fail").length,
			wait: done.filter((v) => !v.verdict).length, agent: done.filter((v) => v.driver_status === "passed").length };
	});
	const passedSub = $derived(judged.pass + judged.fail
		? `судья: ${judged.pass} ✓ · ${judged.fail} ✗${judged.wait ? ` · ${judged.wait} ждут` : ""} · агент ${judged.agent}/${judged.done}`
		: judged.done ? "по итогу агента, судья ещё не смотрел" : "");
	const tiles = $derived(b ? [
		["прошло", `${judged.passed}`, `/${b.total}`, passedSub],
		["p50 кейса", fmtTime(b.p50_sec), "", ""],
		["стена", fmtTime(b.wall_sec), "", ""],
		["стоимость", b.cost_usd == null ? "—" : "$" + fmt(b.cost_usd, 3), "", b.cost_usd == null ? "подписка или нет данных" : ""],
	] : []);
	const pct = $derived(b && b.total ? Math.round((100 * b.done) / b.total) : 0);
	const progress = $derived(!b ? "Запуска ещё не было. Выберите кейсы слева и нажмите «Запустить»."
		: b.running ? `${b.done}/${b.total}${b.current ? ` · сейчас ${b.current.title}${b.current.steps ? ` · шаг ${b.current.steps}` : ""}` : ""}`
			: `готово за ${fmtTime(b.wall_sec)}${b.errors ? ` · ошибок ${b.errors}` : ""}`);
	const byGroup = $derived.by(() => {
		const g = {};
		for (const v of rows.filter((x) => !ACTIVE.has(x.status))) {
			const t = (g[groupOf(v)] ||= { cases: 0, passed: 0 });
			t.cases += 1;
			t.passed += finalPassed(v) ? 1 : 0;
		}
		return Object.entries(g).map(([t, r]) => [t, { ...r, score: r.cases ? r.passed / r.cases : null }]).sort((a, z) => (a[1].score ?? 1) - (z[1].score ?? 1));
	});
	const p = $derived(b?.params || {});
	const meta = $derived(b ? [b.engine, p.parallel ? `параллельно ${p.parallel}` : "", p.auto_judge ? "судья после запуска" : "",
		p.viewport ? `страница ${p.viewport}` : "", p.step_delay ? `пауза ${p.step_delay} с` : "", b.origin === "cli" ? "из терминала" : ""].filter(Boolean).join(" · ") : "");
</script>

<section class="rounded-xl border border-slate-200 bg-white p-3 shadow-sm dark:border-slate-800 dark:bg-slate-900">
	<div class="mb-2 flex flex-wrap items-center justify-between gap-2">
		<h2 class="text-sm font-semibold">{#if b}Запуск <span class="font-mono text-indigo-700 dark:text-indigo-300">«{b.label}»</span>{:else}Текущий запуск{/if}</h2>
		{#if b}
			<div class="flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
				{#if b.running}<Pill text="идёт" kind="run" />{:else}<Pill text={app.batchId && !fresh ? "архив" : "завершён"} kind={app.batchId && !fresh ? "info" : "ok"} />{/if}
				<span>{clock(b.created)} · {meta}</span>
				<a href={reportUrl({ batch: b.id })} target="_blank" rel="noopener" class="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700" title="этот запуск одной HTML-страницей со скриншотами">👁 HTML-сводка</a>
				{#if b.running}<button onclick={() => stopBatch(b.id)} class="rounded-lg border border-rose-300 px-2.5 py-1 font-semibold text-rose-600 hover:bg-rose-50 dark:border-rose-800">Остановить</button>{/if}
			</div>
		{/if}
	</div>
	{#if tiles.length}
		<div class="mb-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
			{#each tiles as [label, value, small, sub] (label)}
				<div class="rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 dark:border-slate-800 dark:bg-slate-800/60">
					<div class="text-[11px] font-medium uppercase tracking-wide text-slate-500 dark:text-slate-400">{label}</div>
					<div class="text-base font-semibold tabular-nums">{value}{#if small}<span class="text-sm font-normal text-slate-500">{small}</span>{/if}</div>
					{#if sub}<div class="text-[11px] text-slate-500">{sub}</div>{/if}
				</div>
			{/each}
		</div>
	{/if}
	<div class="mb-1 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400"><span>{progress}</span><span>{b ? `${pct}%` : ""}</span></div>
	<div class="mb-3 h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"><div class="h-full rounded-full bg-indigo-600 transition-[width] duration-500" style="width:{pct}%"></div></div>

	{#if b}<VerdictsTable {rows} />{/if}

	{#if byGroup.length > 1}
		<div class="mt-4">
			<div class="mb-1.5 text-xs font-medium text-slate-500 dark:text-slate-400">По группам</div>
			<div class="grid grid-cols-2 gap-1.5 sm:grid-cols-3 xl:grid-cols-6">
				{#each byGroup as [t, r] (t)}
					{@const sc = r.score == null ? 0 : r.score}
					<div class="rounded-lg border border-slate-200 px-2.5 py-1.5 dark:border-slate-800">
						<div class="flex items-center justify-between text-[11px]"><span class="truncate font-mono">{t}</span><span class="tabular-nums text-slate-500">{r.passed}/{r.cases}</span></div>
						<div class="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"><div class="h-full {sc >= 0.999 ? 'bg-emerald-500' : sc >= 0.7 ? 'bg-amber-500' : 'bg-rose-500'}" style="width:{Math.round(100 * sc)}%"></div></div>
					</div>
				{/each}
			</div>
		</div>
	{/if}
</section>
