<script>
	import { app } from "../state.svelte.js";
	const KIND = {
		ok: "border-emerald-300 bg-emerald-50 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-100",
		bad: "border-rose-300 bg-rose-50 text-rose-900 dark:bg-rose-950 dark:text-rose-100",
		warn: "border-amber-300 bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-100",
		info: "border-slate-200 bg-white text-slate-800 dark:bg-slate-900 dark:text-slate-100",
	};
</script>

<div class="pointer-events-none fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2">
	{#each app.toasts as t (t.id)}
		<div class="pointer-events-auto rounded-xl border px-3.5 py-2.5 text-sm shadow-lg {KIND[t.kind] || KIND.info}">{t.text}</div>
	{/each}
</div>
