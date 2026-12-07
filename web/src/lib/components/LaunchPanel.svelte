<script>
	import { app, selected, collapsedGroups, saveCollapsed, visibleCases, groupOrder, lastRunForCase, startRun, stopBatch } from "../state.svelte.js";
	import { autoLabel, fmtTime, finalPassed, groupOf, ACTIVE } from "../util.js";
	import CaseRow from "./CaseRow.svelte";

	const vis = $derived(visibleCases());
	const all = $derived(app.data?.cases || []);
	const groups = $derived(groupOrder().map((g) => [g, vis.filter((c) => groupOf(c) === g)]).filter((x) => x[1].length));
	const tags = $derived([...new Set(all.flatMap((c) => c.tags || []))].sort());
	const labels = $derived([...new Set((app.data?.batches || []).map((b) => b.label).filter(Boolean))]);
	const active = $derived(app.data?.active);
	const FILTERS = [["all", "все"], ["fail", "красные"], ["pass", "зелёные"], ["unjudged", "без судьи"], ["never", "не запускались"]];
	const count = (k) => {
		if (k === "all") return all.length;
		return all.filter((c) => {
			const r = lastRunForCase(c.id);
			if (k === "never") return !r;
			if (k === "unjudged") return !!r && !ACTIVE.has(r.status) && !r.verdict;
			const ok = finalPassed(r);
			return k === "pass" ? ok === true : ok === false;
		}).length;
	};
	const estimate = $derived.by(() => {
		const picked = vis.filter((c) => selected.has(c.id));
		const list = picked.length ? picked : vis;
		const lanes = Math.max(1, Math.min(8, Number(app.parallel) || 1));
		const durs = list.map((c) => { const r = lastRunForCase(c.id); return r && r.duration ? r.duration : 60; });
		return { picked: picked.length, total: list.length, sec: durs.reduce((a, b) => a + b, 0) / lanes, lanes };
	});

	$effect(() => { localStorage.setItem("mimic.label", app.label); });
	$effect(() => { localStorage.setItem("mimic.parallel", String(app.parallel)); });
	$effect(() => { localStorage.setItem("mimic.autoJudge", app.autoJudge ? "1" : "0"); });
	$effect(() => { localStorage.setItem("mimic.uiMode", app.uiMode); });
	$effect(() => { localStorage.setItem("mimic.stepDelay", String(app.stepDelay)); });
	$effect(() => { localStorage.setItem("mimic.noDelay", app.noDelay ? "1" : "0"); });
	$effect(() => { localStorage.setItem("mimic.viewport", app.viewport); });
	$effect(() => { localStorage.setItem("mimic.slice", app.slice); });

	function toggleGroup(e, g) {
		if (e.target.closest("a, button, input, label")) return;
		collapsedGroups.has(g) ? collapsedGroups.delete(g) : collapsedGroups.add(g);
		saveCollapsed();
	}
	const link = (fn) => (e) => { e.preventDefault(); fn(); };
	const groupState = (items) => { const n = items.filter((c) => selected.has(c.id)).length; return n === 0 ? "none" : n === items.length ? "all" : "some"; };
	function toggleGroupPick(items) {
		if (groupState(items) === "all") items.forEach((c) => selected.delete(c.id));
		else items.forEach((c) => selected.add(c.id));
	}
	const groupStats = (items) => {
		const rs = items.map((c) => lastRunForCase(c.id)).filter(Boolean);
		return { pass: rs.filter((r) => finalPassed(r) === true).length, fail: rs.filter((r) => finalPassed(r) === false).length };
	};
	const seg = (on) => on ? "bg-white shadow-sm text-slate-900 dark:bg-slate-700 dark:text-white" : "text-slate-500 hover:text-slate-800 dark:hover:text-slate-200";
	const input = "rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100";
	const chip = (on) => `rounded-full border px-2 py-0.5 ${on ? "border-indigo-500 bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300" : "border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"}`;
</script>

<section class="flex h-full flex-col rounded-xl border border-slate-200 bg-white p-3 shadow-sm dark:border-slate-800 dark:bg-slate-900">
	<div class="mb-2 flex gap-2">
		<input bind:value={app.label} onblur={() => { if (!app.label.trim()) app.label = autoLabel(); }}
			type="text" placeholder="метка запуска, напр. baseline" title="метка запуска: остаётся, пока вы её не смените (вписать свою или 🎲)"
			class="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-800" />
		<button type="button" onclick={() => { app.label = autoLabel(); }} title="новая случайная метка"
			class="rounded-lg border border-slate-200 px-3 text-sm hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800">🎲</button>
	</div>
	<div class="mb-2 flex flex-wrap items-center gap-3 text-xs text-slate-500 dark:text-slate-400">
		<label class="flex items-center gap-1.5">параллельно <input bind:value={app.parallel} type="number" min="1" max="8" class="w-12 {input}" /></label>
		<label class="ml-auto flex items-center gap-1.5" title="после каждого кейса судья сам оценит запуск; снято — вердикт по кнопке «⚖ оценить»">
			<input bind:checked={app.autoJudge} type="checkbox" class="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500" /> вызывать судью после запуска</label>
	</div>

	<div class="mb-2 flex flex-wrap items-center gap-3 rounded-lg bg-slate-50 px-2 py-1.5 text-xs text-slate-500 dark:bg-slate-800/60 dark:text-slate-400">
		<span class="font-medium">вкладка:</span>
		<div class="grid grid-cols-2 gap-1 rounded-md bg-slate-100 p-0.5 dark:bg-slate-800">
			<button onclick={() => (app.uiMode = "bg")} class="rounded px-2 py-0.5 font-medium {seg(app.uiMode === 'bg')}" title="фоновая вкладка группы «Mimic», фокус не перехватывается">в фоне</button>
			<button onclick={() => (app.uiMode = "focus")} class="rounded px-2 py-0.5 font-medium {seg(app.uiMode === 'focus')}" title="вкладка выходит вперёд один раз в начале; только для одного кейса">вкладка впереди</button>
		</div>
		<label class="flex items-center gap-1.5" title="пауза с рамкой вокруг элемента перед каждым кликом — чтобы проследить глазами">пауза перед кликом
			<input bind:value={app.stepDelay} disabled={app.noDelay} type="number" min="0.25" max="10" step="0.25" class="w-16 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-sm text-slate-900 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100" /> с</label>
		<label class="flex items-center gap-1.5"><input bind:checked={app.noDelay} type="checkbox" class="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500" /> без задержки</label>
		<span class="flex items-center gap-1.5" title="размер страницы во вкладке запуска: скриншот — ровно такой кадр">скриншоты
			<span class="grid grid-cols-3 gap-1 rounded-md bg-slate-100 p-0.5 dark:bg-slate-800">
				{#each [["", "окно"], ["1920x1080", "1920×1080"], ["1280x720", "1280×720"]] as [v, t] (v)}
					<button onclick={() => (app.viewport = v)} class="rounded px-2 py-0.5 font-medium {seg(app.viewport === v)}">{t}</button>
				{/each}
			</span>
		</span>
	</div>

	<div class="mb-2 flex flex-wrap items-center gap-1 text-xs">
		<span class="mr-1 text-slate-500">кейсы:</span>
		{#each FILTERS as [k, t] (k)}
			<button onclick={() => (app.caseFilter = k)} class={chip(app.caseFilter === k)}>{t} <span class="text-slate-400">{count(k)}</span></button>
		{/each}
	</div>
	{#if labels.length}
		<div class="mb-2 flex flex-wrap items-center gap-1 text-xs" title="по каким запускам считать «красные / зелёные» и плашку судьи у кейса: все вперемешку или одна метка">
			<span class="mr-1 text-slate-500">судья по:</span>
			<button onclick={() => (app.slice = "")} class={chip(!app.slice)}>всем запускам</button>
			{#each labels as l (l)}<button onclick={() => (app.slice = app.slice === l ? "" : l)} class="{chip(app.slice === l)} max-w-[160px] truncate font-mono" title="метка {l}">{l}</button>{/each}
		</div>
	{/if}
	{#if tags.length}
		<div class="mb-2 flex flex-wrap gap-1 text-xs">
			{#each tags as t (t)}<button onclick={() => (app.tagFilter = app.tagFilter === t ? "" : t)} class={chip(app.tagFilter === t)}>#{t}</button>{/each}
		</div>
	{/if}
	<input bind:value={app.query} placeholder="поиск: название, шаги, id" class="mb-2 {input}" />

	<div class="mb-1 flex flex-wrap items-center justify-between gap-x-2 gap-y-1 whitespace-nowrap">
		<span class="text-xs font-medium text-slate-500 dark:text-slate-400">Кейсы <span class="font-normal">{vis.length} из {all.length}</span></span>
		<div class="flex flex-wrap gap-x-3 gap-y-1 text-xs">
			<a href="#top" onclick={link(() => { groupOrder().forEach((g) => collapsedGroups.add(g)); saveCollapsed(); })} class="text-indigo-600 hover:underline dark:text-indigo-400">свернуть все</a>
			<a href="#top" onclick={link(() => { collapsedGroups.clear(); saveCollapsed(); })} class="text-indigo-600 hover:underline dark:text-indigo-400">развернуть все</a>
			<span class="text-slate-300">|</span>
			<a href="#top" onclick={link(() => vis.forEach((c) => selected.add(c.id)))} class="text-indigo-600 hover:underline dark:text-indigo-400">все видимые</a>
			<a href="#top" onclick={link(() => selected.clear())} class="text-indigo-600 hover:underline dark:text-indigo-400">снять</a>
		</div>
	</div>

	<div class="scroll-thin min-h-0 flex-1 overflow-auto rounded-lg border border-slate-200 dark:border-slate-700">
		{#each groups as [g, items] (g)}
			{@const closed = collapsedGroups.has(g)}
			{@const st = groupStats(items)}
			<section>
				<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
				<div onclick={(e) => toggleGroup(e, g)} title="{closed ? 'развернуть' : 'свернуть'} группу"
					class="sticky top-0 z-10 flex cursor-pointer select-none items-center gap-2 border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-slate-500 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400 dark:hover:bg-slate-700">
					<span class="w-3 text-sm leading-none text-slate-500">{closed ? "▸" : "▾"}</span>
					<input type="checkbox" checked={groupState(items) === "all"} indeterminate={groupState(items) === "some"}
						onchange={() => toggleGroupPick(items)} onclick={(e) => e.stopPropagation()} title="выбрать все кейсы группы ({items.length})"
						class="cursor-pointer rounded border-slate-300 text-indigo-600 focus:ring-indigo-500" />
					<span class="font-mono normal-case tracking-normal">{g}</span>
					<span class="ml-auto flex items-center gap-1.5 normal-case tracking-normal">
						{#if st.pass + st.fail}<span class="text-emerald-600">{st.pass}✓</span><span class="text-rose-600">{st.fail}✗</span>{/if}
						<span class="font-normal text-slate-400">{items.length}</span>
					</span>
				</div>
				{#if !closed}{#each items as c (c.id)}<CaseRow {c} />{/each}{/if}
			</section>
		{:else}
			<div class="px-3 py-6 text-center text-xs text-slate-500">{all.length ? "под фильтр не попал ни один кейс" : "кейсов нет — попросите агента написать их"}</div>
		{/each}
	</div>

	<div class="mt-2 rounded-lg bg-slate-50 px-3 py-1.5 text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">
		{#if estimate.picked}Выбрано <b>{estimate.picked}</b>{:else}Ничего не отмечено — пойдут все видимые: <b>{vis.length}</b>{/if}
		кейсов · <span class="text-slate-500">≈ {fmtTime(estimate.sec)} · вкладок {estimate.lanes}</span>
		{#if app.uiMode === "focus" && estimate.total > 1}<span class="block text-amber-700 dark:text-amber-400">«вкладка впереди» — только для одного кейса; эти пойдут в фоне</span>{/if}
	</div>

	<div class="mt-2 flex gap-2">
		<button onclick={() => startRun()} disabled={app.starting} class="flex-1 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-40">Запустить</button>
		<button onclick={() => stopBatch(active)} disabled={!active} class="rounded-lg border border-rose-300 px-4 py-2.5 text-sm font-semibold text-rose-600 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-40 dark:border-rose-800 dark:text-rose-400 dark:hover:bg-rose-950">Остановить</button>
	</div>
</section>
