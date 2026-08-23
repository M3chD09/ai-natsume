import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { load } from 'js-yaml'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const DEFAULT_PORT = 8766

// 与 desktop/main.js readConfiguredPort() 保持同一解析顺序：
// NATSUME_SERVER_PORT 环境变量 > config.yaml server.port > 默认 8766
function backendPort() {
    const envPort = Number(process.env.NATSUME_SERVER_PORT)
    if (Number.isInteger(envPort) && envPort > 0 && envPort < 65536) return envPort
    try {
        const cfg = load(fs.readFileSync(path.join(__dirname, 'config.yaml'), 'utf-8'))
        const port = cfg?.server?.port
        const p = typeof port === 'number' ? port : Number(port)
        if (Number.isInteger(p) && p > 0 && p < 65536) return p
    } catch {
        // 配置缺失/损坏时使用默认端口
    }
    return DEFAULT_PORT
}

const PORT = backendPort()

export default defineConfig({
    plugins: [vue()],
    root: path.join(__dirname, 'frontend'),
    base: './',
    publicDir: 'public', // frontend/public（内含 assets/ 与 favicon.ico，URL 保持 /assets/... 不变）
    server: {
        port: 5173,
        strictPort: true, // 5173 被占用时直接失败，保证 dev URL 稳定
        proxy: {
            '/api': {
                target: `http://127.0.0.1:${PORT}`,
                changeOrigin: true, // Host → 127.0.0.1:<port>
                configure(proxy) {
                    // 后端 security.py 的 CSRF 校验要求 Origin 与 Host 派生 origin 一致；
                    // changeOrigin 只改 Host、不改 Origin，必须手动改写，否则所有 POST 返回 403。
                    proxy.on('proxyReq', (proxyReq) => {
                        proxyReq.setHeader('Origin', `http://127.0.0.1:${PORT}`)
                    })
                },
            },
        },
    },
    build: {
        outDir: path.join(__dirname, 'dist', 'frontend'),
        emptyOutDir: true, // outDir 在 root 之外，Vite 默认不清空，必须显式开启
        assetsDir: 'build', // 打包产物进 dist/frontend/build/，与 public 的 assets/ 分开
        rollupOptions: {
            input: {
                main: path.join(__dirname, 'frontend', 'index.html'),
                mascot: path.join(__dirname, 'frontend', 'mascot.html'),
            },
        },
    },
})
