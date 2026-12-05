import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import VueI18nPlugin from '@intlify/unplugin-vue-i18n/vite'
import { fileURLToPath } from 'node:url'
import tailwindcss from '@tailwindcss/postcss'
import autoprefixer from 'autoprefixer'

export default defineConfig({
  // Outside node_modules: worktrees symlink that directory to the main checkout's,
  // so a cache under it is shared by every vite on the machine. One server
  // re-optimizing there deletes the pre-bundle another is still serving, and each
  // lazy import of those deps answers 504 "Outdated Optimize Dep" until a restart.
  cacheDir: process.env.REGIN_VITE_CACHE_DIR || '.vite',
  plugins: [
    vue(),
    // Precompiles the locale JSON to message functions, so the bundle ships the
    // runtime-only vue-i18n build without the message compiler.
    VueI18nPlugin({
      include: [fileURLToPath(new URL('./src/locales/**', import.meta.url))],
      strictMessage: true,
      escapeHtml: false,
    }),
  ],
  css: {
    postcss: {
      plugins: [tailwindcss(), autoprefixer()],
    },
  },
  server: {
    port: 5173,
    // Wildcard binding covers both loopback families, so it cannot matter whether a
    // browser resolves `localhost` to ::1 or 127.0.0.1. Binding one family instead
    // lets a second `vite` take the other and coexist silently on the same port —
    // the HMR socket then lands on whichever server did not serve the page, which
    // reads as "broken on some browsers only". strictPort makes that second instance
    // fail loudly instead.
    host: true,
    strictPort: true,
    // A dead HMR socket leaves the client's `ws` undefined, but forwardConsole still
    // routes window.onerror/onunhandledrejection through it. The resulting TypeError
    // is itself an unhandled rejection, which re-enters the same handler: an infinite
    // console loop. Dropping that one leg needs logLevels restated too — `enabled` is
    // `unhandledErrors || logLevels.length > 0`, so omitting them turns forwarding off
    // wholesale and the terminal stops seeing console output at all.
    forwardConsole: { unhandledErrors: false, logLevels: ['error', 'warn'] },
    proxy: {
      // Overridden to the E2E server by playwright's webServer env, so the
      // suite's browser traffic cannot reach the dev stack's database.
      // A regex key, not a bare prefix: vite matches a plain '/api' as a path
      // PREFIX, so the document request for the /api-keys page was proxied to
      // Flask and answered with the built index.html, whose asset URLs 404 on
      // the dev origin — a blank page with no app JS.
      '^/api/': {
        target: process.env.REGIN_API_TARGET || 'http://localhost:8321',
        changeOrigin: true,
        // The pane terminal is a WebSocket under /api; without this the
        // upgrade is answered by vite's own HMR server and never reaches Flask.
        ws: true,
      },
    },
  },
  build: {
    outDir: '../web/static/dist',
    emptyOutDir: true,
    chunkSizeWarningLimit: 1500,
    rolldownOptions: {
      output: {
        // A lazy locale chunk is named for its locale, so "zh-CN is not in the
        // entry bundle" is checkable from the file list alone.
        chunkFileNames(chunk) {
          const m = chunk.facadeModuleId?.match(/\/locales\/([^/]+)\/([^/]+)\.json$/)
          return m ? `assets/locale-${m[1]}-${m[2]}-[hash].js` : 'assets/[name]-[hash].js'
        },
      },
    },
  },
})
