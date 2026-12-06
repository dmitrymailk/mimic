<script>
	import { app, reloadExtension } from "../state.svelte.js";
	import CopyBtn from "./CopyBtn.svelte";

	const d = $derived(app.data);
	const h = $derived(d.health);
	const outdated = $derived(h.extension && h.version && h.extension_expected && h.version !== h.extension_expected);
	const show = $derived(!h.extension || !!d.engine.error || !!d.config.error || outdated || h.other_browsers > 0);
</script>

{#if show}
	<section class="border-b bg-indigo-50/60 px-5 py-4 dark:bg-indigo-500/[.06]">
		<h2 class="text-sm font-semibold">{h.extension ? "Нужно внимание" : "Осталось чуть-чуть до первого прогона"}</h2>
		<ol class="mt-2 list-decimal space-y-2.5 pl-5 text-sm leading-relaxed">
			{#if !h.extension}
				<li>
					<b>Поставьте расширение Mimic в Chrome.</b> Откройте <code class="font-mono">chrome://extensions</code>
					<CopyBtn text="chrome://extensions" />, включите «Режим разработчика» (справа сверху), нажмите
					«Загрузить распакованное» и выберите папку <code class="break-all font-mono">{d.paths.extension}</code>
					<CopyBtn text={d.paths.extension} />. Значок Mimic покажет <b>ON</b>, и эта строка пропадёт сама.
					<div class="mt-1 text-xs text-slate-500">Расширение управляет вкладками этого браузера по командам Mimic
						с вашего компьютера. Надёжнее держать его в отдельном профиле Chrome, без важных сессий.</div>
				</li>
			{/if}
			{#if outdated}
				<li>Расширение устарело (v{h.version}, в папке v{h.extension_expected}).
					<button class="btn ml-1" onclick={reloadExtension}>Перезагрузить расширение</button></li>
			{/if}
			{#if h.other_browsers > 0}
				<li>Mimic подключён ещё в {h.other_browsers} браузере — оставьте расширение в одном: команды обслуживает тот, что подключился первым.</li>
			{/if}
			{#if d.config.error}
				<li><b>Настройки:</b> {d.config.error}</li>
			{/if}
			{#if d.engine.error}
				<li><b>Модель:</b> {d.engine.error}. Настройки — <code class="font-mono">{d.config.path}</code>
					<CopyBtn text={d.config.path} />, ключи — <code class="font-mono">{d.config.secrets}</code>; агент поправит их, если попросить.</li>
			{/if}
		</ol>
	</section>
{/if}
