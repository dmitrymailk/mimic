<script>
	import { app } from "../state.svelte.js";
	import { shot } from "../util.js";

	const lb = $derived(app.lightbox);
	const st = $derived(lb ? lb.steps[lb.i] : null);
	let zoom = $state(false);
	const close = () => { app.lightbox = null; zoom = false; };
	const go = (d) => { if (lb) lb.i = Math.max(0, Math.min(lb.steps.length - 1, lb.i + d)); };

	function keys(e) {
		if (!app.lightbox) return;
		if (e.key === "Escape") { e.stopPropagation(); close(); }
		if (e.key === "ArrowRight") { e.preventDefault(); go(1); }
		if (e.key === "ArrowLeft") { e.preventDefault(); go(-1); }
	}
</script>

<svelte:window onkeydowncapture={keys} />

{#if lb && st}
	<div class="fixed inset-0 z-50 flex flex-col bg-[#0b0a10]/95 text-slate-200">
		<div class="flex items-center gap-3 px-4 py-2">
			<button class="btn" disabled={lb.i === 0} onclick={() => go(-1)}>←</button>
			<button class="btn" disabled={lb.i === lb.steps.length - 1} onclick={() => go(1)}>→</button>
			<span class="text-sm font-semibold tabular-nums">шаг {st.n} из {lb.steps.length}</span>
			<span class="min-w-0 flex-1 truncate text-sm text-slate-300">{st.caption}</span>
			<span class="hidden text-xs text-slate-500 sm:inline">клик — 100% / вписать · Esc — закрыть</span>
			<button class="btn" onclick={close}>Закрыть</button>
		</div>
		<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
		<div class="flex min-h-0 flex-1 overflow-auto p-3 {zoom ? 'items-start justify-start' : 'items-center justify-center'}"
			onclick={(e) => { if (e.target === e.currentTarget) close(); }}>
			{#if st.shot}
				<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
				<img src={shot(lb.runId, st.shot)} alt={st.caption} onclick={() => (zoom = !zoom)}
					class={zoom ? "max-w-none cursor-zoom-out" : "max-h-full max-w-full cursor-zoom-in object-contain"} />
			{:else}
				<div class="text-slate-500">скриншота нет</div>
			{/if}
		</div>
	</div>
{/if}
