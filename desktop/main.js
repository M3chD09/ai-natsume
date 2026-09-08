/**
 * AI Natsume — Electron 主进程
 *
 * 职责：
 * 1. 启动/管理 Python 后端子进程
 * 2. 创建桌宠窗口（透明无边框置顶）
 * 3. 创建聊天窗口（完整 UI，按需打开）
 * 4. IPC 处理（拖拽、右键菜单、表情切换等）
 * 5. 系统托盘管理
 * 6. 退出时的资源清理
 */

const {
    app,
    BrowserWindow,
    ipcMain,
    Menu,
    nativeImage,
    Notification,
    Tray,
    dialog,
    screen,
    shell,
} = require('electron')
const { spawn } = require('child_process')
const path = require('path')
const http = require('http')
const net = require('net')
const fs = require('fs')
const yaml = require('js-yaml')

// ========== 配置常量 ==========

const PROJECT_ROOT = path.resolve(__dirname, '..')
const BACKEND_HOST = '127.0.0.1'
const DEFAULT_BACKEND_PORT = 8766
let backendPort = DEFAULT_BACKEND_PORT // 可能被随机端口覆盖
const POLL_INTERVAL = 500 // 轮询后端就绪间隔（ms）
const POLL_TIMEOUT = 30000 // 等待后端超时（ms）
const MAX_BACKEND_RESTARTS = 3 // 后端崩溃后最多自动重启次数
const MAX_CHAT_LOAD_RETRIES = 3 // 聊天窗口加载失败最多重试次数
const MAX_MASCOT_LOAD_RETRIES = 3 // 桌宠窗口加载失败最多重试次数

// 表情配置 — 从后端 GET /api/expressions 拉取（单一数据源），不再硬编码
let emotionsConfig = [{ id: 'default', label: '😐 默认' }]

// ========== 状态 ==========

let mascotWindow = null // 桌宠窗口
let chatWindow = null // 聊天窗口
let backendProcess = null // Python 后端子进程
let tray = null // 系统托盘
let backendRestartCount = 0 // 后端自动重启计数
let backendFailed = false // 后端启动失败标记
let backendErrorReason = '' // 后端启动失败原因

// ========== 后端进程管理 ==========

/**
 * 查找空闲端口（打包模式使用随机端口，避免冲突）
 */
function findFreePort() {
    return new Promise((resolve, reject) => {
        const srv = net.createServer()
        srv.listen(0, '127.0.0.1', () => {
            const port = srv.address().port
            srv.close(() => resolve(port))
        })
        srv.on('error', reject)
    })
}

/**
 * 获取当前后端 URL
 */
function getBackendUrl() {
    return `http://${BACKEND_HOST}:${backendPort}`
}

const VITE_DEV_SERVER_URL = process.env.VITE_DEV_SERVER_URL || ''

/**
 * 渲染进程页面 URL：开发用 Vite dev server（HMR），否则由后端提供静态页面
 * @param {string} relPath - 相对路径，如 ""（聊天页）或 "mascot.html"（桌宠页）
 */
function getRendererUrl(relPath = '') {
    if (VITE_DEV_SERVER_URL) {
        return `${VITE_DEV_SERVER_URL}/${relPath}`
    }
    return `${getBackendUrl()}/${relPath}`
}

/**
 * 纵深防御：限制渲染进程只能导航到本应用的页面。
 * 禁止 window.open；will-navigate 仅放行 Vite dev server 与后端 origin，
 * 防止被注入的内容把窗口导去任意远程页面（桌宠窗口透明置顶，易被复用钓鱼）。
 */
function hardenWebContents(win) {
    win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
    win.webContents.on('will-navigate', (event, url) => {
        const allowed = [getBackendUrl()]
        if (VITE_DEV_SERVER_URL) allowed.push(VITE_DEV_SERVER_URL.replace(/\/$/, ''))
        if (!allowed.some((base) => url.startsWith(`${base}/`) || url === base)) {
            event.preventDefault()
        }
    })
}

/**
 * 读取 config.yaml 中的 server.port（开发模式使用，与后端保持一致）
 * 用 js-yaml 解析（手写正则对缩进/引号敏感），缺省或解析失败时返回 DEFAULT_BACKEND_PORT
 */
function readConfiguredPort() {
    const envPort = Number(process.env.NATSUME_SERVER_PORT)
    if (Number.isInteger(envPort) && envPort > 0 && envPort < 65536) return envPort

    try {
        const cfg = yaml.load(fs.readFileSync(path.join(PROJECT_ROOT, 'config.yaml'), 'utf-8'))
        const port = cfg?.server?.port
        // 兼容 "8766"（YAML 引号字符串）与 8766（数字）两种写法
        const p = typeof port === 'number' ? port : Number(port)
        if (Number.isInteger(p) && p > 0 && p < 65536) return p
    } catch {
        // 配置缺失/损坏时使用默认端口
    }
    return DEFAULT_BACKEND_PORT
}

// backend.log 大小上限：超过后轮转为 .old（保留上一份，不无限增长）
const BACKEND_LOG_MAX_BYTES = 5 * 1024 * 1024

/**
 * 追加一行后端日志（打包版无控制台，日志落盘便于排查）
 */
function writeBackendLog(line) {
    try {
        const logPath = path.join(app.getPath('userData'), 'backend.log')
        try {
            if (fs.existsSync(logPath) && fs.statSync(logPath).size > BACKEND_LOG_MAX_BYTES) {
                fs.renameSync(logPath, `${logPath}.old`) // 已存在的 .old 直接覆盖
            }
        } catch {
            // 轮转失败不影响追加写入
        }
        fs.appendFileSync(logPath, `[${new Date().toISOString()}] ${line}\n`)
    } catch {
        // 日志写入失败不影响主流程
    }
}

/**
 * 退出应用（托盘菜单 / 桌宠右键菜单共用）
 */
function quitApp() {
    app.isQuitting = true
    app.quit()
}

/**
 * 后端启动失败时弹原生错误框 + 托盘通知（打包用户无控制台，必须有可见提示）
 */
function showBackendError(reason) {
    console.error('[Backend] 启动失败:', reason)
    backendFailed = true
    backendErrorReason = reason
    writeBackendLog(`启动失败: ${reason}`)
    try {
        dialog.showErrorBox(
            '后端服务启动失败',
            `${reason}\n\n请检查：\n• LLM/Image/TTS 的 base_url 与 API Key（设置 → LLM）\n• 端口 ${backendPort} 是否被占用\n• 网络连接\n\n详细日志：${path.join(app.getPath('userData'), 'backend.log')}`,
        )
    } catch {
        // 无 GUI 环境时仅记录
    }
    try {
        if (Notification.isSupported()) {
            new Notification({ title: 'AI Natsume', body: `后端服务启动失败：${reason}` }).show()
        }
    } catch {
        // 忽略通知失败
    }
}

/**
 * 启动 Python 后端（或 PyInstaller 打包的后端）
 */
async function startBackend() {
    // 检查是否已有后端在运行
    const running = await probeBackend()
    if (running) {
        console.log('[Backend] 已有后端在运行，跳过启动')
        await loadEmotions() // 复用现有后端时也需拉取表情列表，否则右键菜单表情缺失
        return
    }

    // 判断后端路径：
    //   打包模式（electron-builder）→ extraResources/backend/
    //   开发模式 → dist/backend/（PyInstaller 输出目录）
    const isPackaged = app.isPackaged
    const backendDir = isPackaged
        ? path.join(process.resourcesPath, 'backend')
        : path.join(PROJECT_ROOT, 'dist', 'backend')

    const backendExe =
        process.platform === 'win32'
            ? path.join(backendDir, 'natsume-backend.exe')
            : path.join(backendDir, 'natsume-backend')

    // 重置启动失败标记（自动重启 / 手动重试时复用本函数）
    backendFailed = false
    backendErrorReason = ''

    // 构建后端命令行参数
    const backendArgs = ['--no-browser'] // Electron 模式下不打开浏览器
    if (isPackaged) {
        // 打包模式：随机端口避免冲突
        backendPort = await findFreePort()
        backendArgs.push('--port', String(backendPort))
    } else {
        // 开发模式：读取 config.yaml 的 server.port，与后端保持一致
        backendPort = readConfiguredPort()
    }

    // 检查打包后的后端 EXE 是否存在
    if (!fs.existsSync(backendExe)) {
        // 打包后 EXE 不存在 → 回退到 Python 开发模式
        console.log('[Backend] 未找到打包后端，尝试 Python 开发模式')
        const pythonCmd =
            process.platform === 'win32'
                ? path.join(PROJECT_ROOT, '.venv', 'Scripts', 'python.exe')
                : path.join(PROJECT_ROOT, '.venv', 'bin', 'python3')
        const scriptPath = path.join(PROJECT_ROOT, 'run.py')

        console.log(`[Backend] 启动 (Python): ${pythonCmd} ${scriptPath} ${backendArgs.join(' ')}`)
        backendProcess = spawn(pythonCmd, [scriptPath, ...backendArgs], {
            cwd: PROJECT_ROOT,
            stdio: ['ignore', 'pipe', 'pipe'],
            windowsHide: true,
            env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
        })
    } else {
        console.log(`[Backend] 启动 (打包): ${backendExe} ${backendArgs.join(' ')}`)
        backendProcess = spawn(backendExe, backendArgs, {
            cwd: backendDir,
            stdio: ['ignore', 'pipe', 'pipe'],
            windowsHide: true,
        })
    }

    backendProcess.stdout.on('data', (data) => {
        const text = data.toString().trim()
        if (text) {
            console.log(`[Backend] ${text}`)
            writeBackendLog(text)
        }
    })

    backendProcess.stderr.on('data', (data) => {
        const text = data.toString().trim()
        if (text) {
            console.log(`[Backend:err] ${text}`)
            writeBackendLog(`[err] ${text}`)
        }
    })

    backendProcess.on('error', (err) => {
        // error 事件是异步回调，throw 会变成未捕获异常直接崩主进程 → 改为标记失败 + 弹窗提示
        backendProcess = null
        showBackendError(err.message)
    })

    backendProcess.on('exit', (code) => {
        console.log(`[Backend] 进程退出 (code: ${code})`)
        writeBackendLog(`进程退出 (code: ${code})`)
        backendProcess = null
        if (!app.isQuitting && backendRestartCount < MAX_BACKEND_RESTARTS) {
            // 运行中崩溃 → 自动重启（限次数）
            backendRestartCount++
            console.log(`[Backend] 尝试自动重启 (${backendRestartCount}/${MAX_BACKEND_RESTARTS})`)
            writeBackendLog(`自动重启 ${backendRestartCount}/${MAX_BACKEND_RESTARTS}`)
            startBackend().catch((err) => {
                console.error('[Backend] 自动重启失败:', err.message)
                showBackendError(`自动重启失败：${err.message}`)
            })
        } else if (!app.isQuitting) {
            try {
                if (Notification.isSupported()) {
                    new Notification({
                        title: 'AI Natsume',
                        body: '后端服务已停止运行，可通过托盘菜单「重试启动后端」重新拉起',
                    }).show()
                }
            } catch {
                // 忽略通知失败
            }
        }
    })

    // 等待后端就绪
    await waitForBackend()
    backendRestartCount = 0 // 启动成功，重置重启计数
    console.log(`[Backend] 就绪 → ${getBackendUrl()}`)

    // 后端就绪后拉取表情列表（放这里：后端重启后自动刷新，而非只在启动时拉一次）
    await loadEmotions()
}

/**
 * 探测一次后端是否就绪
 * 除 HTTP 200 外还校验响应体含本应用特征字段，避免把恰好占用同端口
 * 的其他进程误认为后端（打包模式端口随机，此分支主要服务于开发态）。
 */
function probeBackend() {
    return new Promise((resolve) => {
        const req = http.get(`${getBackendUrl()}/api/status`, (res) => {
            if (res.statusCode !== 200) {
                res.resume()
                resolve(false)
                return
            }
            let body = ''
            res.on('data', (chunk) => (body += chunk))
            res.on('end', () => {
                try {
                    const data = JSON.parse(body)
                    // /api/status 特有的键；llm_loaded 恒存在（true/false）
                    resolve(typeof data.llm_loaded === 'boolean' && typeof data.llm_type === 'string')
                } catch {
                    resolve(false)
                }
            })
        })
        req.on('error', () => resolve(false))
        req.setTimeout(2000, () => {
            req.destroy()
            resolve(false) // 超时时明确 resolve
        })
    })
}

/**
 * 轮询等待后端就绪（或确认已有后端在运行）
 */
async function waitForBackend() {
    const startTime = Date.now()
    while (Date.now() - startTime <= POLL_TIMEOUT) {
        // spawn error 已标记失败 → 立即结束轮询，避免干等 30s 再报"超时"
        if (backendFailed) throw new Error(backendErrorReason || '后端进程启动失败')
        if (await probeBackend()) {
            return true
        }
        await new Promise((r) => setTimeout(r, POLL_INTERVAL))
    }
    throw new Error('后端启动超时')
}

/**
 * 停止后端进程
 */
function stopBackend() {
    if (backendProcess) {
        console.log('[Backend] 正在停止...')
        const proc = backendProcess
        backendProcess = null
        if (process.platform === 'win32') {
            // Windows 上需要强制 kill 进程树
            spawn('taskkill', ['/pid', String(proc.pid), '/f', '/t'], {
                windowsHide: true,
            })
        } else {
            proc.kill('SIGTERM')
            // 3 秒后仍未退出则强制 SIGKILL
            setTimeout(() => {
                if (proc.exitCode === null) proc.kill('SIGKILL')
            }, 3000)
        }
    }
}

/**
 * 窗口加载失败重试（双窗口共用）：主框架导航失败且非 ERR_ABORTED 时，
 * 延迟 2s 重新加载，最多重试 maxRetries 次；计数在加载成功后重置。
 * @param {BrowserWindow} win
 * @param {() => string} getUrl - 每次重试时取最新 URL
 * @param {object} opts
 * @param {string} opts.logTag - 日志前缀（如 "Mascot"）
 * @param {number} opts.maxRetries
 * @param {() => void} [opts.onExhausted] - 重试耗尽时的回调（弹错误框等）
 */
function setupLoadRetry(win, getUrl, { logTag, maxRetries, onExhausted }) {
    let retries = 0
    win.webContents.on('did-finish-load', () => {
        retries = 0 // 加载成功 → 重置计数，下次失败可再次自愈
    })
    win.webContents.on('did-fail-load', async (_event, errorCode, errorDescription, _validatedURL, isMainFrame) => {
        // 仅主框架导航失败且非“导航被中断”(ERR_ABORTED) 时才重试，避免子资源/中断触发整页重载
        if (!isMainFrame || errorCode === -3) return
        console.error(`[${logTag}] 页面加载失败:`, errorCode, errorDescription)
        if (retries >= maxRetries) {
            retries = 0 // 重置，允许用户下次手动打开时再次尝试
            if (onExhausted) onExhausted(errorDescription)
            return
        }
        retries++
        await new Promise((r) => setTimeout(r, 2000))
        try {
            await win.loadURL(getUrl())
        } catch (err) {
            console.error(`[${logTag}] 重试加载失败:`, err.message)
        }
    })
}

// ========== 窗口管理 ==========

/**
 * 创建桌宠窗口
 */
function createMascotWindow() {
    if (mascotWindow && !mascotWindow.isDestroyed()) {
        mascotWindow.show()
        mascotWindow.focus()
        return
    }

    // 获取屏幕尺寸，默认右下角
    const display = screen.getPrimaryDisplay()
    const { width: screenWidth, height: screenHeight } = display.workAreaSize

    mascotWindow = new BrowserWindow({
        width: 320,
        height: 540,
        x: screenWidth - 340,
        y: screenHeight - 580,
        frame: false,
        transparent: true,
        alwaysOnTop: true,
        skipTaskbar: true,
        resizable: false,
        hasShadow: false,
        show: false,
        icon: path.join(__dirname, 'icon.ico'),
        webPreferences: {
            preload: path.join(__dirname, 'preload.js'),
            contextIsolation: true,
            nodeIntegration: false,
            sandbox: true, // preload.js 仅用 contextBridge/ipcRenderer，沙箱下可用；加固渲染进程
        },
    })

    // 加载前端桌宠页（开发用 Vite dev server，否则由后端提供）
    mascotWindow.loadURL(getRendererUrl('mascot.html'))
    hardenWebContents(mascotWindow)

    // 窗口准备就绪后显示（避免白屏闪烁）
    mascotWindow.once('ready-to-show', () => {
        mascotWindow.show()
    })

    // 加载失败（后端未就绪 / Vite 未启动）→ 稍候重试
    setupLoadRetry(mascotWindow, () => getRendererUrl('mascot.html'), {
        logTag: 'Mascot',
        maxRetries: MAX_MASCOT_LOAD_RETRIES,
    })

    // 右键菜单（由渲染进程触发 IPC）
    // 关闭逻辑：隐藏而非退出
    mascotWindow.on('close', (event) => {
        if (!app.isQuitting) {
            event.preventDefault()
            mascotWindow.hide()
        }
    })
}

/**
 * 创建聊天窗口
 */
function createChatWindow() {
    if (chatWindow && !chatWindow.isDestroyed()) {
        chatWindow.show()
        chatWindow.focus()
        return
    }

    chatWindow = new BrowserWindow({
        width: 1200,
        height: 800,
        minWidth: 800,
        minHeight: 600,
        frame: true,
        show: false,
        title: 'AI Natsume — 四季夏目',
        icon: path.join(__dirname, 'icon.ico'),
        webPreferences: {
            nodeIntegration: false,
            contextIsolation: true,
            sandbox: true, // 无 preload，显式沙箱化渲染进程（与桌宠窗口一致）
        },
    })

    // 加载前端页面（开发用 Vite dev server，否则由后端提供）
    chatWindow.loadURL(getRendererUrl())
    hardenWebContents(chatWindow)

    chatWindow.once('ready-to-show', () => {
        chatWindow.show()
    })

    // 加载失败（后端未就绪 / 已退出）→ 提示 + 自愈重试，而不是永远不显示窗口。
    // 重试前若后端未运行则先拉起（setupLoadRetry 的 getUrl 在 2s 等待后被调用，
    // startBackend 内部 waitForBackend 会等就绪，因此直接触发即可）
    setupLoadRetry(
        chatWindow,
        () => {
            if (!backendProcess && !backendFailed) {
                startBackend().catch(() => {})
            }
            return getRendererUrl()
        },
        {
            logTag: 'Chat',
            maxRetries: MAX_CHAT_LOAD_RETRIES,
            onExhausted: (errorDescription) => {
                try {
                    dialog.showMessageBox(chatWindow, {
                        type: 'error',
                        title: '聊天窗口加载失败',
                        message: '无法连接到后端服务，请确认后端已正常启动。',
                        detail: errorDescription || '请检查端口占用或后端配置。',
                    })
                } catch {
                    // 忽略
                }
            },
        },
    )

    // 关闭聊天窗口时不退出，回到桌宠
    chatWindow.on('close', (event) => {
        if (!app.isQuitting) {
            event.preventDefault()
            chatWindow.hide()
            // 如果桌宠也在隐藏状态，显示桌宠
            if (mascotWindow && !mascotWindow.isDestroyed()) {
                mascotWindow.show()
            }
        }
    })
}

/**
 * 切换窗口（桌宠 ↔ 聊天）
 */
function toggleWindows() {
    if (chatWindow && !chatWindow.isDestroyed() && chatWindow.isVisible()) {
        // 切回桌宠
        chatWindow.hide()
        if (mascotWindow && !mascotWindow.isDestroyed()) {
            mascotWindow.show()
        }
    } else {
        // 打开聊天
        createChatWindow()
        // 隐藏桌宠
        if (mascotWindow && !mascotWindow.isDestroyed()) {
            mascotWindow.hide()
        }
    }
}

/**
 * 从后端拉取表情列表（单一数据源），失败时保留默认表情
 */
async function loadEmotions() {
    try {
        const resp = await fetch(`${getBackendUrl()}/api/expressions`)
        if (resp.ok) {
            const data = await resp.json()
            if (data.expressions && data.expressions.length > 0) {
                emotionsConfig = [{ id: 'default', label: '😐 默认' }, ...data.expressions]
            }
        }
    } catch (err) {
        console.warn('[App] 拉取表情列表失败:', err.message)
    }
}

/**
 * 打开聊天窗口并隐藏桌宠
 */
function openChatWindow() {
    createChatWindow()
    if (mascotWindow && !mascotWindow.isDestroyed()) {
        mascotWindow.hide()
    }
}

// ========== 系统托盘 ==========

function createTray() {
    // 使用角色图标作为托盘图标
    const iconPath = path.join(__dirname, 'icon.ico')
    let trayIcon
    try {
        trayIcon = nativeImage.createFromPath(iconPath)
        // 缩放为 16x16 以适配系统托盘
        trayIcon = trayIcon.resize({ width: 16, height: 16 })
    } catch {
        // 如果图标文件不存在，回退到默认的樱花粉色圆点
        const size = 16
        const canvas = Buffer.alloc(size * size * 4)
        for (let y = 0; y < size; y++) {
            for (let x = 0; x < size; x++) {
                const idx = (y * size + x) * 4
                const cx = x - size / 2 + 0.5
                const cy = y - size / 2 + 0.5
                const dist = Math.sqrt(cx * cx + cy * cy)
                if (dist < 5) {
                    canvas[idx] = 233
                    canvas[idx + 1] = 69
                    canvas[idx + 2] = 96
                    canvas[idx + 3] = 230
                } else {
                    canvas[idx + 3] = 0
                }
            }
        }
        trayIcon = nativeImage.createFromBuffer(canvas, { width: size, height: size })
    }

    tray = new Tray(trayIcon)
    tray.setToolTip('AI Natsume — 四季夏目')

    const contextMenu = Menu.buildFromTemplate([
        {
            label: '🌸 显示桌宠',
            click: () => {
                if (mascotWindow && !mascotWindow.isDestroyed()) {
                    mascotWindow.show()
                } else {
                    createMascotWindow()
                }
                // 如果聊天窗口开着，隐藏它
                if (chatWindow && !chatWindow.isDestroyed() && chatWindow.isVisible()) {
                    chatWindow.hide()
                }
            },
        },
        {
            label: '💬 打开聊天',
            click: () => openChatWindow(),
        },
        { type: 'separator' },
        {
            label: '🔄 切换窗口',
            click: () => toggleWindows(),
        },
        { type: 'separator' },
        {
            label: '♻️ 重试启动后端',
            click: async () => {
                backendRestartCount = 0
                try {
                    await startBackend()
                } catch (err) {
                    showBackendError(err.message)
                }
            },
        },
        { type: 'separator' },
        {
            label: '📂 打开日志目录',
            click: () => {
                const logDir = path.join(app.getPath('userData'), 'logs')
                if (!fs.existsSync(logDir)) fs.mkdirSync(logDir, { recursive: true })
                shell.openPath(logDir)
            },
        },
        { type: 'separator' },
        {
            label: '🚪 退出',
            click: () => quitApp(),
        },
    ])

    tray.setContextMenu(contextMenu)

    // 双击托盘图标：切换窗口
    tray.on('double-click', () => {
        toggleWindows()
    })
}

// ========== IPC 处理 ==========

function setupIPC() {
    // --- 桌宠窗口拖拽 ---
    let dragOffset = { x: 0, y: 0 }

    ipcMain.on('mascot:drag-start', (_event, mouseX, mouseY) => {
        if (!mascotWindow || mascotWindow.isDestroyed()) return
        dragOffset = {
            x: mouseX,
            y: mouseY,
        }
    })

    ipcMain.on('mascot:drag-move', (_event, mouseX, mouseY) => {
        if (!mascotWindow || mascotWindow.isDestroyed()) return
        const [winX, winY] = mascotWindow.getPosition()
        // 窗口新位置 = 窗口当前位置 + (鼠标位置 - 拖拽偏移)
        // 鼠标位置是屏幕坐标
        mascotWindow.setPosition(winX + mouseX - dragOffset.x, winY + mouseY - dragOffset.y)
        dragOffset = { x: mouseX, y: mouseY }
    })

    // --- 右键上下文菜单（在桌宠窗口内右键）---
    ipcMain.on('mascot:context-menu', () => {
        const menuItems = [
            {
                label: '💬 打开聊天',
                click: () => openChatWindow(),
            },
            { type: 'separator' },
            // 表情菜单项（从后端拉取的表情列表动态生成）
            ...emotionsConfig.map((e) => ({
                label: e.label,
                click: () => {
                    if (mascotWindow && !mascotWindow.isDestroyed()) {
                        mascotWindow.webContents.send('mascot:set-expression', e.id)
                    }
                },
            })),
            { type: 'separator' },
            {
                label: '🚪 退出',
                click: () => quitApp(),
            },
        ]
        const menu = Menu.buildFromTemplate(menuItems)
        menu.popup({ window: mascotWindow })
    })

    // --- 切换窗口（双击等）---
    ipcMain.on('mascot:toggle-window', () => {
        toggleWindows()
    })
}

// ========== 应用生命周期 ==========

// 单实例锁：双开会起两个后端共用同一 DB（可能写冲突）→ 拿不到锁直接退出
const gotTheLock = app.requestSingleInstanceLock()
if (!gotTheLock) {
    app.quit()
} else {
    app.on('second-instance', () => {
        // 已有实例收到第二次启动 → 聚焦已有窗口
        if (mascotWindow && !mascotWindow.isDestroyed()) {
            mascotWindow.show()
            mascotWindow.focus()
        }
        if (chatWindow && !chatWindow.isDestroyed() && chatWindow.isVisible()) {
            chatWindow.focus()
        }
    })
}

// 兜底：任何未捕获异常 / 未处理拒绝都不直接崩主进程（尤其是后端相关异步回调）
process.on('uncaughtException', (err) => {
    console.error('[App] 未捕获异常:', err)
    writeBackendLog(`未捕获异常: ${err && err.message}`)
})
process.on('unhandledRejection', (reason) => {
    console.error('[App] 未处理拒绝:', reason)
    writeBackendLog(`未处理拒绝: ${reason}`)
})

app.whenReady().then(async () => {
    // 第二个实例：主实例已存在，本实例将退出，不得再启动后端（否则短暂双开）
    if (!gotTheLock) return

    console.log('[App] AI Natsume Desktop 启动中...')

    // 设置 IPC
    setupIPC()

    try {
        // 启动后端
        await startBackend()
    } catch (err) {
        // 启动失败：弹原生错误框给可读原因（打包版用户没有控制台）
        if (!backendFailed) showBackendError(err.message)
        // 仍然尝试启动 UI（托盘、桌宠窗口），用户可通过托盘重试后端
    }

    // 创建系统托盘
    createTray()

    // 创建桌宠窗口
    createMascotWindow()

    // macOS: 点击 Dock 图标显示窗口
    app.on('activate', () => {
        if (mascotWindow && !mascotWindow.isDestroyed()) {
            mascotWindow.show()
        }
    })
})

// 所有窗口关闭时保持应用在托盘常驻（不退出）
app.on('window-all-closed', () => {
    // 空实现：防止 Electron 默认在窗口全部关闭时退出应用
})

// 应用退出前清理
app.on('before-quit', () => {
    app.isQuitting = true
    stopBackend()
})
