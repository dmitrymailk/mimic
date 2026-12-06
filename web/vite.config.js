import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";
import tailwindcss from "@tailwindcss/vite";

const PANEL = process.env.MIMIC_PANEL || "http://127.0.0.1:17366";

export default defineConfig({
	plugins: [svelte(), tailwindcss()],
	build: { outDir: "dist", emptyOutDir: true },
	server: { port: 5173, proxy: { "/api": PANEL, "/files": PANEL, "/demo": PANEL } },
});
