import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue()],
  server: {
    /**
     * Dev 默认同源：`/api` → HTTP、`/ws/*` → WebSocket，均转发到本机 FastAPI :8000，
     * 与 `api.ts` 中空 `getApiBaseUrl()` + `wsUrlFromHttpBase('', '/ws/...')` 行为一致。
     */
    proxy: {
      '^/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '^/ws': {
        target: 'ws://127.0.0.1:8000',
        ws: true,
        changeOrigin: true,
      },
    },
  },
})
