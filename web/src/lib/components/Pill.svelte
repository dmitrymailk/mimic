<script>
	let { text, kind = "muted", title = "" } = $props();
	const KIND = {
		ok: "bg-emerald-50 text-emerald-700 ring-emerald-200",
		bad: "bg-rose-50 text-rose-700 ring-rose-200",
		warn: "bg-amber-50 text-amber-800 ring-amber-200",
		run: "bg-indigo-50 text-indigo-700 ring-indigo-200",
		info: "bg-violet-50 text-violet-700 ring-violet-200",
		muted: "bg-slate-100 text-slate-600 ring-slate-200",
	};
</script>

<span title={title || undefined}
	class="inline-flex max-w-full items-center gap-1 truncate whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset {KIND[kind] || KIND.muted}">
	{#if kind === "run"}<span class="size-1.5 shrink-0 animate-pulse rounded-full bg-current"></span>{/if}{text}
</span>
