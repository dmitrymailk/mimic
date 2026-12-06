<script>
	import { app, shownBatchId } from "../state.svelte.js";
	import CopyBtn from "./CopyBtn.svelte";
	import Pill from "./Pill.svelte";

	let { collapsed, onToggle } = $props();
	const d = $derived(app.data);
	const h = $derived(d?.health);
	const active = $derived(d?.active ? (d.batches || []).find((b) => b.id === d.active) : null);
</script>

<header class="sticky top-0 z-20 border-b border-slate-200/80 bg-white dark:border-slate-800 dark:bg-slate-900">
	<div class="flex flex-wrap items-center gap-x-5 gap-y-2 px-4 py-2">
		<button onclick={onToggle} title="{collapsed ? 'развернуть' : 'свернуть'} панель запуска (⌘B / Ctrl+B)"
			class="rounded-md border border-slate-200 p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:border-slate-700 dark:hover:bg-slate-800 dark:hover:text-white">
			<svg viewBox="0 0 16 16" class="h-4 w-4" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true">
				<rect x="1.5" y="2.5" width="13" height="11" rx="1.5" /><path d="M6 2.5v11" />
				{#if !collapsed}<path d="M1.5 2.5h4.5v11H1.5z" fill="currentColor" fill-opacity="0.25" />{/if}
			</svg>
		</button>
		<a href="#/" class="flex items-center gap-2" title="Mimic {d?.version || ''}">
			<img src="/favicon.svg" alt="" class="size-7" />
			<span class="wordmark text-[24px] leading-none text-ink dark:text-white">mimic</span>
		</a>
		{#if d}
			<span class="rounded-md bg-indigo-50 px-2 py-0.5 font-mono text-xs font-semibold text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300" title={d.paths.cases}>кейсов · {d.cases.length}</span>
			<div class="flex flex-wrap items-center gap-2 text-xs">
				<span class="flex items-center gap-1.5 rounded-full border border-slate-200 px-2.5 py-1 dark:border-slate-700" title={h.extension ? `версия ${h.version}${h.outdated ? " — обновляется" : ""}` : "расширение не подключено"}>
					<span class="inline-block h-2 w-2 rounded-full {h.extension ? (h.outdated ? 'bg-amber-500' : 'bg-emerald-500') : 'bg-rose-500'}"></span> расширение</span>
				<span class="flex items-center gap-1.5 rounded-full border border-slate-200 px-2.5 py-1 dark:border-slate-700" title={d.engine.error || `судья: ${d.engine.judge_model || "та же модель"} · скриншоты судье: ${d.engine.vision ? "да" : "нет"}`}>
					<span class="inline-block h-2 w-2 rounded-full {d.engine.error ? 'bg-rose-500' : 'bg-emerald-500'}"></span> {d.engine.label}</span>
				<span class="flex items-center gap-1 text-slate-400" title={d.config.path}>config.yaml <CopyBtn text={d.config.path} label="⧉" /></span>
			</div>
		{:else if app.error}
			<Pill text="панель недоступна: {app.error}" kind="bad" />
		{/if}
		<div class="ml-auto">
			{#if active}
				<div class="flex items-center gap-2 text-xs"><Pill text="запуск идёт" kind="run" />
					<span class="font-medium">{active.label}</span><span class="text-slate-500">{active.done}/{active.total}</span>
					{#if shownBatchId() !== active.id}<a href="#/batch/{active.id}" onclick={(e) => { e.preventDefault(); app.batchId = null; }} class="text-indigo-600 hover:underline">открыть</a>{/if}
				</div>
			{/if}
		</div>
	</div>
</header>
