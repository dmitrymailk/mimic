<script>
	import { tick } from "svelte";
	import { openLightbox } from "../state.svelte.js";
	import { shot } from "../util.js";

	let { runId, steps, at = $bindable(null) } = $props();
	const i = $derived(Math.max(0, Math.min(steps.length - 1, at ?? steps.length - 1)));
	const st = $derived(steps[i]);
	let strip = $state(null);
	let root = $state(null);

	function go(k) {
		at = Math.max(0, Math.min(steps.length - 1, k));
		root?.focus({ preventScroll: true });
	}
	function keys(e) {
		if (e.key === "ArrowRight") { e.preventDefault(); go(i + 1); }
		if (e.key === "ArrowLeft") { e.preventDefault(); go(i - 1); }
	}
	$effect(() => {
		const k = i;
		tick().then(() => {
			const el = strip?.querySelector(`[data-k="${k}"]`);
			if (!el || !strip) return;
			const left = el.offsetLeft - strip.offsetLeft, right = left + el.offsetWidth;
			if (left < strip.scrollLeft) strip.scrollLeft = left;
			else if (right > strip.scrollLeft + strip.clientWidth) strip.scrollLeft = right - strip.clientWidth;
		});
	});
</script>

{#if st}
	<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_static_element_interactions -->
	<div bind:this={root} tabindex="0" class="outline-none" onkeydown={keys}>
		<div class="mb-2 flex flex-wrap items-center gap-2">
			<button class="btn px-2.5" disabled={i === 0} onclick={() => go(i - 1)} aria-label="Предыдущий шаг">←</button>
			<button class="btn px-2.5" disabled={i === steps.length - 1} onclick={() => go(i + 1)} aria-label="Следующий шаг">→</button>
			<span class="text-xs font-semibold tabular-nums">шаг {st.n} из {steps.length}</span>
			<span class="text-xs tabular-nums text-slate-400">{Math.round(st.t || 0)} с</span>
			<span class="min-w-0 flex-1 truncate text-sm" title={st.caption}>{st.caption}</span>
		</div>
		{#if st.error}<div class="mb-2 rounded-lg bg-rose-50 px-3 py-1.5 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{st.error}</div>{/if}
		<div class="flex justify-center rounded-xl bg-ink p-2">
			{#if st.shot}
				<button class="contents" onclick={() => openLightbox(runId, steps, i)} title="На весь экран">
					<img src={shot(runId, st.shot)} alt="шаг {st.n}" class="max-h-[520px] w-auto cursor-zoom-in rounded-md object-contain" />
				</button>
			{:else}
				<div class="py-16 text-sm text-slate-400">скриншота нет</div>
			{/if}
		</div>
		{#if st.url}<div class="mt-1 truncate text-[11px] text-slate-400">{st.url}</div>{/if}
		<div bind:this={strip} class="scroll-thin mt-2 flex gap-1.5 overflow-x-auto pb-1">
			{#each steps as x, k (x.n)}
				<button data-k={k} title="{x.n}. {x.caption}" onclick={() => go(k)}
					class="relative shrink-0 overflow-hidden rounded-md {k === i ? 'ring-2 ring-indigo-500' : 'opacity-70 ring-1 ring-slate-300 hover:opacity-100 dark:ring-white/15'}">
					{#if x.thumb}
						<img src={shot(runId, x.thumb)} alt="" class="h-14 w-24 object-cover object-top" loading="lazy" />
					{:else}
						<div class="grid h-14 w-24 place-items-center bg-slate-100 text-[10px] text-slate-400 dark:bg-white/5">{x.n}</div>
					{/if}
					{#if x.error}<span class="absolute right-1 top-1 size-2 rounded-full bg-rose-500"></span>{/if}
				</button>
			{/each}
		</div>
	</div>
{/if}
