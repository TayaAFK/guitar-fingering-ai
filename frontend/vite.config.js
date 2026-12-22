import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000'
  const proxy = Object.fromEntries(
    ['/upload', '/status', '/result', '/notes'].map((path) => [path, { target, changeOrigin: true }]),
  )
  return { plugins: [react()], server: { proxy } }
})
