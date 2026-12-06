<script>
	import { copy } from "../util.js";
	let { text = "", label = "копировать" } = $props();
	let shown = $state(null);

	async function go(e) {
		e.preventDefault();
		e.stopPropagation();
		shown = (await copy(text)) ? "скопировано ✓" : "не вышло";
		setTimeout(() => { shown = null; }, 1500);
	}
</script>

<button type="button" onclick={go}
	class="rounded-md border px-1.5 py-0.5 align-middle text-[11px] text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-white/10">{shown || label}</button>
