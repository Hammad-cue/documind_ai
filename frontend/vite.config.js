import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'

// In development the API is reached through this server (/api -> Django), as nginx does in Docker. The app and the
// API then share one origin, so the session cookie can be HttpOnly and SameSite=Strict.
const backend = { target: 'http://127.0.0.1:8000', changeOrigin: false }

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  server: {
    proxy: { '/api': backend, '/media/avatars': backend },
  },
})
