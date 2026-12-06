<script>
	import { onMount } from "svelte";
	import { app, boot } from "./lib/state.svelte.js";
	import { store } from "./lib/util.js";
	import CaseDrawer from "./lib/components/CaseDrawer.svelte";
	import CurrentRun from "./lib/components/CurrentRun.svelte";
	import Header from "./lib/components/Header.svelte";
	import LaunchPanel from "./lib/components/LaunchPanel.svelte";
	import Lightbox from "./lib/components/Lightbox.svelte";
	import Onboarding from "./lib/components/Onboarding.svelte";
	import RunsHistory from "./lib/components/RunsHistory.svelte";
	import Toasts from "./lib/components/Toasts.svelte";

	const SPLIT_DEFAULT = 40;
	let mainEl = $state(null);
	let wide = $state(typeof matchMedia !== "undefined" && matchMedia("(min-width: 1024px)").matches);
	let collapsed = $state(store.get("sidebarCollapsed", "0") === "1");

	onMount(() => {
		const mq = matchMedia("(min-width: 1024px)");
		const onMq = () => { wide = mq.matches; };
		mq.addEventListener("change", onMq);
		boot();
		return () => mq.removeEventListener("change", onMq);
	});

	function toggle() {
		collapsed = !collapsed;
		store.set("sidebarCollapsed", collapsed ? "1" : "0");
	}
	function keys(e) {
		if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "b"
			&& !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) {
			e.preventDefault();
			toggle();
		}
	}
	function drag(e) {
		e.preventDefault();
		const rect = mainEl.getBoundingClientRect();
		document.body.style.cursor = "col-resize";
		document.body.style.userSelect = "none";
		const move = (ev) => { app.splitPct = Math.max(25, Math.min(80, ((ev.clientX - rect.left) / rect.width) * 100)); };
		const up = () => {
			removeEventListener("mousemove", move);
			removeEventListener("mouseup", up);
			document.body.style.cursor = "";
			document.body.style.userSelect = "";
			store.set("splitPct", app.splitPct.toFixed(1));
		};
		addEventListener("mousemove", move);
		addEventListener("mouseup", up);
	}
	function resetSplit() { app.splitPct = SPLIT_DEFAULT; store.set("splitPct", String(SPLIT_DEFAULT)); }
</script>

<svelte:window onkeydown={keys} />

<Header {collapsed} onToggle={toggle} />
{#if app.data}<Onboarding />{/if}

<main bind:this={mainEl} class="grid grid-cols-1 gap-4 px-4 py-4 lg:gap-0"
	style={wide ? (collapsed ? "grid-template-columns: 36px 12px minmax(0, 1fr)" : `grid-template-columns: minmax(0, ${app.splitPct}%) 16px minmax(0, 1fr)`) : ""}>
	{#if collapsed}
		<button onclick={toggle} title="развернуть панель запуска (⌘B / Ctrl+B)"
			class="hidden h-[calc(100vh-72px)] flex-col items-center gap-3 rounded-xl border border-slate-200 bg-white py-3 text-slate-500 shadow-sm hover:bg-slate-50 hover:text-slate-900 lg:sticky lg:top-[56px] lg:flex lg:self-start dark:border-slate-800 dark:bg-slate-900 dark:hover:bg-slate-800">
			<span class="text-sm">▸</span>
			<span class="text-[11px] font-medium [writing-mode:vertical-rl]">запуск кейсов</span>
		</button>
		<div></div>
	{:else}
		<aside class="lg:sticky lg:top-[56px] lg:h-[calc(100vh-72px)] lg:self-start">
			{#if app.data}<LaunchPanel />{/if}
		</aside>
		<!-- svelte-ignore a11y_no_static_element_interactions -->
		<div class="group relative hidden cursor-col-resize select-none lg:block" title="перетащите, чтобы поменять ширину колонок; двойной клик — по умолчанию" onmousedown={drag} ondblclick={resetSplit}>
			<div class="absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-slate-200 group-hover:w-1 group-hover:bg-indigo-400 dark:bg-slate-800"></div>
		</div>
	{/if}
	<div class="min-w-0 space-y-4">
		{#if app.data}
			<CurrentRun />
			<RunsHistory />
		{:else}
			<div class="p-6 text-sm text-slate-500">{app.error ? `Панель не отвечает: ${app.error}` : "Загрузка…"}</div>
		{/if}
	</div>
</main>

<Lightbox />
<CaseDrawer />
<Toasts />
