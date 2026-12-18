import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
// @ts-ignore plain JS build helper, tested in tests/cssslim.test.ts
import { cssSlim } from "./scripts/cssslim.mjs";
// @ts-ignore plain JS build helper, tested in tests/jsxdirect.test.ts
import { jsxDirect } from "./scripts/jsxdirect.mjs";

declare const process: { env: Record<string, string | undefined> };
const target = process.env.BASIL_URL ?? "http://127.0.0.1:8765";

// TACTWELL_PUBLIC=1 builds the public screen: the features only the private build has are left out of the bundle
export default defineConfig(({ mode }) => ({
  define: { __PRIVATE__: JSON.stringify(false) },
  // cssSlim drops Tailwind's fallbacks for browsers without color-mix/@property (scripts/cssslim.mjs)
  // jsxDirect lets Basil's elements call React's JSX functions without a wrapper (scripts/jsxdirect.mjs)
  plugins: [jsxDirect(), react(), tailwindcss(), cssSlim()],
  server: {
    port: 5173,
    proxy: {
      "/api": target,
      "/media": target,
      "/ws": { target: target.replace(/^http/, "ws"), ws: true },
    },
  },
  // keep the previous build's files: a phone still running the last version loads its lazy pieces from them
  // instead of hanging on the leaf. index.html is replaced every build and served no-cache.
  // Basil runs on current Chrome-family browsers (Android phone, the Tab's WebView, the PC), so the build skips the
  // module-preload polyfill they never use (bundle budget).
  // `--mode beside` builds the hotkey window's page on its own (basil/companion): only this PC ever loads it, so its
  // copy of React stays out of what the phone downloads.
  build: { outDir: "dist", emptyOutDir: false, modulePreload: false, copyPublicDir: mode !== "beside",
    rollupOptions: mode === "beside" ? { input: "beside.html" } : {},
    // the avatar badges stay files of their own, however small
    assetsInlineLimit: (file: string) => (file.includes("avatars") ? false : undefined) },
}));
