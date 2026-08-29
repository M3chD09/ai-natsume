/* ========== PixiJS Live2D 渲染 ========== */

import { showToast } from './toast.js'

export const Live2DRenderer = {
    app: null,
    model: null,
    canvas: null,
    isLoaded: false,

    /** 运行模式: 'web'（默认,前端页面内）| 'mascot'（Electron 桌宠窗口） */
    config: {
        mode: 'web', // 'web' | 'mascot'
        containerId: 'live2d-container',
        canvasId: 'live2d-canvas',
        modelPath: 'assets/live2d/rlmlr/rlmlr.model3.json',
        exprPath: 'assets/live2d/rlmlr/EXPs',
        expressions: null, // 表情列表（由 /api/expressions 注入；null 时用 _FALLBACK_EXPRESSIONS）
    },

    /** 静态兜底表情列表（离线 / 后端不可达时使用，顺序与 /api/expressions 一致） */
    _FALLBACK_EXPRESSIONS: [
        { id: 'heart-eyes', label: '💕 爱心眼' },
        { id: 'star-eyes', label: '✨ 星星眼' },
        { id: 'darkened', label: '😈 黑化' },
        { id: 'loading', label: '🔄 加载中' },
        { id: 'giggling', label: '😆 激动' },
        { id: 'tongue', label: '😝 吐舌' },
    ],

    /** 快捷表情名称 → 表情文件名映射 */
    EMOTE_MAP: {
        'heart-eyes': 'Hearts', // 爱心眼
        'star-eyes': 'Stars', // 星星眼
        darkened: '黑化', // 哈？
        loading: '加载中', // 加载中
        giggling: '激动', // 尼嘿嘿呀哈哈
        tongue: '吐舌头', // 不二家
        default: null, // 恢复默认表情
    },

    /** 调试日志：仅在 window.__DEBUG__ 打开时输出，避免向用户控制台刷日志 */
    _debug(...args) {
        if (window.__DEBUG__) console.log(...args)
    },

    /** 键盘按键 → 表情文件名映射 */
    KEY_EXPR_MAP: {
        q: 'Q',
        w: 'W',
        e: 'E',
        r: 'R',
        g: 'G',
        a: 'A',
        s: 'S',
        d: 'D',
        f: 'F',
        c: 'C',
        ' ': 'Space',
        Control: 'Ctrl',
    },

    /** 数字键 → 表情 id（0=恢复默认；数字 n → 第 n 个表情，列表来自 config.expressions 或兜底） */
    _keyToEmote(key) {
        if (key === '0') return 'default'
        const n = Number(key)
        // 仅接受单个数字键（"1".."9"）；拒绝 "01"/"1.0"/"+1" 等非常规键值
        if (!Number.isInteger(n) || n < 1 || n > 9 || String(n) !== key) return null
        const exprs = this.config.expressions || this._FALLBACK_EXPRESSIONS
        const expr = exprs[n - 1]
        return expr ? expr.id : null
    },

    /** 已加载的表情数据缓存 */
    _expressions: {},

    /** 当前表情文件名 */
    _currentExpression: null,

    /** 被表情修改过的参数 ID 集合 */
    _expressionParams: new Set(),

    /** 当前按下的按键追踪 { keyName: paramIds[] } */
    _activeKeys: {},

    /** 参数引用计数 { paramId: count } 用于多键同时按下的参数清理 */
    _paramRefCount: {},

    /** 加载菊花旋转状态（loading 表情激活时逐帧旋转菊花网格顶点） */
    _spinner: { active: false, angle: 0, last: 0, indices: [], origDraw: null },

    /** 拖拽状态（web 模式用） */
    _isDragging: false,
    _dragPrevX: 0,
    _dragPrevY: 0,

    /** 已注册的 window/container 事件监听句柄（destroy 时统一移除） */
    _listeners: [],

    /**
     * 配置渲染器参数（需在 init() 之前调用）
     * @param {object} opts - 配置项
     */
    configure(opts) {
        Object.assign(this.config, opts)
    },

    /** 注册事件监听并记录句柄（供 destroy() 统一移除，防止重建时叠加） */
    _on(target, type, handler, opts) {
        target.addEventListener(type, handler, opts)
        this._listeners.push({ target, type, handler, opts })
    },

    /** 销毁实例：移除所有事件监听并释放 Pixi 应用（当前单例不重建，属防御性清理） */
    destroy() {
        for (const { target, type, handler, opts } of this._listeners) {
            target.removeEventListener(type, handler, opts)
        }
        this._listeners = []
        this._stopSpinner()
        if (this.app) {
            this.app.destroy(false, { children: true })
            this.app = null
        }
        this.model = null
        this.isLoaded = false
        this._initStarted = false
    },

    async init() {
        // 防止重复初始化（桌宠窗口重建时可能再次调用 init）
        if (this._initStarted) return
        this._initStarted = true

        this.canvas = document.getElementById(this.config.canvasId)
        const container = document.getElementById(this.config.containerId)

        if (!this.canvas || !container) {
            console.warn(`Live2D 容器未找到 (#${this.config.containerId} / #${this.config.canvasId})`)
            return
        }

        // 确保 PixiJS 和 Live2D 库已加载
        if (typeof PIXI === 'undefined') {
            console.warn('PixiJS 未加载，跳过 Live2D 初始化')
            this._showFallback(container)
            return
        }

        try {
            const cw = container.clientWidth
            const ch = container.clientHeight
            this._debug('容器尺寸:', cw, ch)
            // 初始化 PixiJS Application (PixiJS v7)
            this.app = new PIXI.Application({
                view: this.canvas,
                width: cw,
                height: ch,
                backgroundAlpha: 0, // 透明背景，由 CSS 容器提供可见背景
                antialias: true,
                resolution: window.devicePixelRatio || 1,
                autoDensity: true,
            })
            this._debug('PixiJS Application 创建成功, canvas尺寸:', this.canvas.width, this.canvas.height)

            // 加载 Live2D 模型
            if (typeof PIXI.live2d?.Live2DModel === 'undefined') {
                console.warn('pixi-live2d-display 未加载')
                this._showFallback(container)
                return
            }

            this._debug('正在加载 Live2D 模型:', this.config.modelPath)
            this.model = await PIXI.live2d.Live2DModel.from(this.config.modelPath)

            // 添加到舞台
            this.app.stage.addChild(this.model)
            this._debug('模型已添加到舞台, 内部尺寸:', this.model.width, this.model.height)

            // 自适应大小和位置
            this._resizeModel()

            // 鼠标交互（按模式不同）
            this._setupInteraction(container)

            // 窗口变化时自适应
            this._on(window, 'resize', () => this._resizeModel())

            this.isLoaded = true
            this._debug(`Live2D 模型加载成功 (mode: ${this.config.mode})`)
        } catch (e) {
            console.error('Live2D 加载失败:', e)
            this._showFallback(container)
        }
    },

    _resizeModel() {
        if (!this.app || !this.model) return

        const container = document.getElementById(this.config.containerId)
        if (!container) return

        const w = container.clientWidth
        const h = container.clientHeight

        if (this.app.renderer) {
            this.app.renderer.resize(w, h)
        }

        // 获取模型边界框用于精确缩放和居中
        const bounds = this.model.getLocalBounds()

        if (bounds.width > 0 && bounds.height > 0) {
            // web 模式模型占约 65% 宽度 / 75% 高度
            // mascot 模式占约 75% 宽高
            const widthRatio = this.config.mode === 'mascot' ? 0.75 : 0.65
            const scale = Math.min((w * widthRatio) / bounds.width, (h * 0.75) / bounds.height)
            this.model.scale.set(scale)

            // 以边界框视觉中心为基准居中
            this.model.x = w / 2 - (bounds.x + bounds.width / 2) * scale
            this.model.y = h / 2 - (bounds.y + bounds.height / 2) * scale

            // web 模式加一点垂直偏移（给 emote bar 留空间）
            if (this.config.mode === 'web') {
                this.model.y += 20
            }
        } else {
            // 兜底：无法获取边界时用容器尺寸估算
            const divisor = this.config.mode === 'mascot' ? 350 : 400
            const scale = Math.min(w, h) / divisor
            this.model.scale.set(scale)
            this.model.x = w / 2
            this.model.y = h / 2 + (this.config.mode === 'web' ? 20 : 0)
        }
    },

    /* ========== 交互设置（按模式分支） ========== */

    _setupInteraction(container) {
        if (!this.model) return

        if (this.config.mode === 'mascot') {
            this._setupMascotInteraction(container)
        } else {
            this._setupWebInteraction(container)
        }
    },

    /** Web 模式交互：模型拖拽 + 缩放 + 键盘快捷键 */
    _setupWebInteraction(container) {
        if (!this.model) return

        this._on(container, 'mousedown', (e) => {
            const coreModel = this.model.internalModel.coreModel
            if (!coreModel) return

            if (e.button === 0) {
                // 左键：拖拽 + 左键按下动画
                this._isDragging = true
                this._dragPrevX = e.clientX
                this._dragPrevY = e.clientY
                coreModel.setParameterValueById('ParamMouseLeftDown', 1, 1)
            } else if (e.button === 2) {
                // 右键：右键按下动画（不阻止默认菜单）
                coreModel.setParameterValueById('ParamMouseRightDown', 1, 1)
            }
        })

        this._on(window, 'mousemove', (e) => {
            if (!this.model) return
            const coreModel = this.model.internalModel.coreModel
            if (!coreModel) return

            if (this._isDragging) {
                const dx = e.clientX - this._dragPrevX
                const dy = e.clientY - this._dragPrevY
                this.model.x += dx
                this.model.y += dy
                this._dragPrevX = e.clientX
                this._dragPrevY = e.clientY
            } else {
                // 鼠标坐标跟踪：角色视线跟随光标
                const rect = container.getBoundingClientRect()
                const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
                const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))
                coreModel.setParameterValueById('ParamMouseX', nx, 1)
                coreModel.setParameterValueById('ParamMouseY', ny, 1)
            }
        })

        this._bindMouseUp()

        // 滚轮缩放
        this._on(
            container,
            'wheel',
            (e) => {
                if (!this.model) return
                e.preventDefault()
                const delta = e.deltaY > 0 ? -0.05 : 0.05
                const newScale = Math.max(0.3, Math.min(2, this.model.scale.x + delta))
                this.model.scale.set(newScale)
            },
            { passive: false },
        )

        this._bindKeyShortcuts()
    },

    /** Mascot 模式交互：窗口拖拽 + 右键菜单 + 双击切换 */
    _setupMascotInteraction(container) {
        if (!this.model) return

        // 鼠标按下：开始拖拽窗口（仅当点击在模型上）+ 点击动画
        this._on(container, 'mousedown', (e) => {
            const coreModel = this.model.internalModel.coreModel
            if (!coreModel) return

            if (e.button === 0) {
                // 仅当点击在模型可见区域内才启动拖拽
                if (!this._isPointOnModel(e.clientX, e.clientY)) return

                // 左键：拖拽窗口 + 左键按下动画
                this._isDragging = true
                coreModel.setParameterValueById('ParamMouseLeftDown', 1, 1)

                // 通知主进程开始拖拽（使用屏幕坐标）
                if (window.mascotAPI) {
                    window.mascotAPI.dragStart(e.screenX, e.screenY)
                }
            } else if (e.button === 2) {
                // 右键：右键按下动画
                coreModel.setParameterValueById('ParamMouseRightDown', 1, 1)
            }
        })

        // 鼠标移动（window 级别，离开容器后仍然有效）：视线跟随 + 拖拽窗口
        this._on(window, 'mousemove', (e) => {
            if (!this.model) return
            const coreModel = this.model.internalModel.coreModel
            if (!coreModel) return

            if (this._isDragging) {
                // 拖拽窗口
                if (window.mascotAPI) {
                    window.mascotAPI.dragMove(e.screenX, e.screenY)
                }
            } else {
                // 视线跟随（一直在 window 级别追踪，鼠标离开窗口时保留最后位置）
                const rect = container.getBoundingClientRect()
                const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
                const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))
                coreModel.setParameterValueById('ParamMouseX', nx, 1)
                coreModel.setParameterValueById('ParamMouseY', ny, 1)
            }
        })

        this._bindMouseUp()

        // 右键：上下文菜单
        this._on(container, 'contextmenu', (e) => {
            e.preventDefault()
            if (window.mascotAPI) {
                window.mascotAPI.showContextMenu()
            }
        })

        // 双击：切换窗口
        this._on(container, 'dblclick', () => {
            if (window.mascotAPI) {
                window.mascotAPI.toggleWindow()
            }
        })

        this._bindKeyShortcuts()
    },

    /** 鼠标松开：清除左右键按下参数（web / mascot 共用） */
    _bindMouseUp() {
        this._on(window, 'mouseup', () => {
            this._isDragging = false
            const coreModel = this.model?.internalModel?.coreModel
            if (coreModel) {
                coreModel.setParameterValueById('ParamMouseLeftDown', 0, 1)
                coreModel.setParameterValueById('ParamMouseRightDown', 0, 1)
            }
        })
    },

    /** 键盘快捷键：数字键触发表情 + 按键表情镜像（web / mascot 共用） */
    _bindKeyShortcuts() {
        this._on(window, 'keydown', (e) => {
            // 避免在聊天输入框或文本区域触发（mascot 窗口无输入框，无副作用）
            if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return

            // 1) 数字键表情快捷方式
            const emote = this._keyToEmote(e.key)
            if (emote) {
                this.setExpression(emote)
                return
            }

            // 2) 按键表情镜像（Live2D 角色同步按键）
            if (this.KEY_EXPR_MAP[e.key]) {
                this._applyKeyExpression(e.key)
            }
        })

        // 按键松开 → 清除按键表情
        this._on(window, 'keyup', (e) => {
            if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return
            if (this.KEY_EXPR_MAP[e.key]) {
                this._removeKeyExpression(e.key)
            }
        })
    },

    /** 切换表情 */
    async setExpression(name) {
        if (!this.model || !this.isLoaded) return

        // 恢复默认表情
        if (name === 'default') {
            this._resetExpression()
            return
        }

        // 解析表情文件名：先在 EMOTE_MAP 中查找，找不到则直接用 name
        const filename = this.EMOTE_MAP[name] || name
        if (!filename) {
            console.warn(`未知表情: ${name}`)
            return
        }

        // 如果已经是当前表情，不做切换
        if (this._currentExpression === filename) return

        try {
            // 使用共享的 _loadExpression 加载表情数据（自动缓存）
            const exprData = await this._loadExpression(filename)

            // 获取 Cubism CoreModel 接口
            const coreModel = this.model.internalModel.coreModel
            if (!coreModel) {
                console.warn('无法访问 CoreModel，表情切换失败')
                return
            }

            // 重置前一个表情的所有参数
            if (this._expressionParams.size > 0) {
                for (const paramId of this._expressionParams) {
                    // 使用 Overwrite (2) 模式重置为 0
                    coreModel.setParameterValueById(paramId, 0, 2)
                }
                this._expressionParams.clear()
            }

            // 应用新表情的参数
            if (exprData.Parameters && Array.isArray(exprData.Parameters)) {
                for (const param of exprData.Parameters) {
                    const blendMode = param.Blend === 'Multiply' ? 0 : param.Blend === 'Overwrite' ? 2 : 1 // Add = 1
                    coreModel.setParameterValueById(param.Id, param.Value, blendMode)
                    this._expressionParams.add(param.Id)
                }
            }

            this._currentExpression = filename

            // 表情显示加载菊花（含 Loading 参数）时启动顶点旋转，否则停止
            const showsSpinner = exprData.Parameters?.some((p) => p.Id === 'Loading')
            if (showsSpinner) {
                this._startSpinner()
            } else {
                this._stopSpinner()
            }

            this._debug(`表情切换成功: ${name} → ${filename}`)
        } catch (e) {
            console.error(`表情切换失败 (${name}):`, e)
            showToast(`😅 表情切换失败：${name}`, 'error')
        }
    },

    /** 重置表情——清除所有表情参数 */
    _resetExpression() {
        if (!this.model || !this._expressionParams.size) return
        const coreModel = this.model.internalModel.coreModel
        if (!coreModel) return
        for (const paramId of this._expressionParams) {
            coreModel.setParameterValueById(paramId, 0, 2)
        }
        this._expressionParams.clear()
        this._currentExpression = null
        this._debug('表情已重置')
        this._stopSpinner()
    },

    /* ========== 加载菊花旋转（顶点级动画） ========== */
    // 模型里的菊花（Part52 "加载中"）没有绑定旋转参数（daimaorolling 在 moc3 中 keyCounts=0，
    // 实测不驱动任何变形），因此旋转只能在渲染层直接改写顶点实现。
    // 钩子选 internalModel.draw 包装：coreModel.update() 每帧重算全部顶点（会覆盖更早写入的
    // 顶点，故 beforeModelUpdate 不可用），而 draw() 在 update 之后、GPU 上传（gl.bufferData）
    // 之前读取 getDrawableVertexPositions —— 在这里旋转顶点正好赶上传。

    /** 加载菊花所在部件 id（其下 8 个 drawable 是 8 帧预渲染菊花图，叠在同一圆心） */
    SPINNER_PART_ID: 'Part52',

    /** 开始菊花旋转：定位菊花 drawable 并包装 internalModel.draw */
    _startSpinner() {
        if (this._spinner.active || !this.model || !this.isLoaded) return
        const internalModel = this.model.internalModel
        const coreModel = internalModel.coreModel
        if (!coreModel) return

        const indices = this._findSpinnerDrawables(coreModel)
        if (!indices.length) {
            this._debug('未找到菊花 drawable，跳过旋转动画')
            return
        }

        const origDraw = internalModel.draw
        this._spinner = { active: true, angle: 0, last: performance.now(), indices, origDraw }
        internalModel.draw = (gl) => {
            this._spinTick()
            origDraw.call(internalModel, gl)
        }
        this._debug(`菊花旋转开始 (${indices.length} 个 drawable: ${coreModel.getDrawableId(indices[0])} …)`)
    },

    /** 停止菊花旋转并还原 draw 钩子（顶点由下帧 update() 自动重算，无需手动还原） */
    _stopSpinner() {
        if (!this._spinner.active) return
        const internalModel = this.model?.internalModel
        if (internalModel && this._spinner.origDraw) {
            internalModel.draw = this._spinner.origDraw
        }
        this._spinner = { active: false, angle: 0, last: 0, indices: [], origDraw: null }
        this._debug('菊花旋转停止')
    },

    /**
     * 按父部件定位菊花的全部 drawable（Part52 下 8 帧菊花图）
     * @param {object} coreModel - Cubism CoreModel
     * @returns {number[]} drawable 索引数组，未找到返回空数组
     */
    _findSpinnerDrawables(coreModel) {
        let partIdx = -1
        for (let i = 0; i < coreModel.getPartCount(); i++) {
            if (coreModel.getPartId(i) === this.SPINNER_PART_ID) {
                partIdx = i
                break
            }
        }
        if (partIdx < 0) return []

        const indices = []
        for (let i = 0; i < coreModel.getDrawableCount(); i++) {
            if (coreModel.getDrawableParentPartIndex(i) === partIdx) indices.push(i)
        }
        return indices
    },

    /** 每帧渲染前调用：按累计角度把菊花各 drawable 顶点绕公共圆心整体旋转 */
    _spinTick() {
        const s = this._spinner
        if (!s.active || !this.model) return
        const now = performance.now()
        const dt = Math.min(now - s.last, 100) // 切后台回来不跳变
        s.last = now
        s.angle = (s.angle + dt * 0.0036) % (Math.PI * 2) // ~360°/1s
        const coreModel = this.model.internalModel.coreModel

        // 菊花是 8 帧叠在同一圆心的轮盘，必须绕整个轮盘的公共圆心旋转
        // （绕各自质心只会让每帧原地自转，不成"转圈"）。圆心用当前帧全部辐条
        // 顶点的均值：8 帧对称 → 均值即轮盘圆心，且含头部变形（update() 刚重算过）。
        let cx = 0,
            cy = 0,
            n = 0
        for (const index of s.indices) {
            const pos = coreModel.getDrawableVertexPositions(index)
            const count = coreModel.getDrawableVertexCount(index)
            for (let k = 0; k < count; k++) {
                cx += pos[k * 2]
                cy += pos[k * 2 + 1]
                n++
            }
        }
        if (!n) return
        cx /= n
        cy /= n

        const cos = Math.cos(s.angle)
        const sin = Math.sin(s.angle)
        for (const index of s.indices) {
            const pos = coreModel.getDrawableVertexPositions(index)
            const count = coreModel.getDrawableVertexCount(index)
            // Cubism 原生顶点是 2D 分量布局 [x0,y0,x1,y1,...]（实测 posLen = verts×2）
            for (let k = 0; k < count; k++) {
                const dx = pos[k * 2] - cx
                const dy = pos[k * 2 + 1] - cy
                pos[k * 2] = cx + dx * cos - dy * sin
                pos[k * 2 + 1] = cy + dx * sin + dy * cos
            }
        }
    },

    /* ========== 键盘按键镜像（Live2D 角色同步按键） ========== */

    /**
     * 加载表情数据（使用缓存）
     * @param {string} filename - 表情文件名（不含 .exp3.json）
     * @returns {Promise<object>} 表情数据
     */
    async _loadExpression(filename) {
        if (this._expressions[filename]) return this._expressions[filename]
        const url = `${this.config.exprPath}/${encodeURI(filename)}.exp3.json`
        const resp = await fetch(url)
        if (!resp.ok) throw new Error(`表情文件未找到: ${filename}.exp3.json`)
        const exprData = await resp.json()
        this._expressions[filename] = exprData
        return exprData
    },

    /**
     * 应用按键表情（keydown 时调用）
     * 将按键对应的表情参数叠加到模型上，并追踪引用
     * @param {string} key - 键盘事件 key 值
     */
    async _applyKeyExpression(key) {
        if (!this.model || !this.isLoaded) return
        const filename = this.KEY_EXPR_MAP[key]
        if (!filename) return

        // 按键已按住，跳过（防止键盘重复事件）
        if (this._activeKeys[key]) return

        try {
            const exprData = await this._loadExpression(filename)
            const coreModel = this.model.internalModel.coreModel
            if (!coreModel) return

            const paramIds = []
            for (const param of exprData.Parameters) {
                paramIds.push(param.Id)
                // 增加引用计数
                this._paramRefCount[param.Id] = (this._paramRefCount[param.Id] || 0) + 1
                // Add (1) 混合模式叠加
                coreModel.setParameterValueById(param.Id, param.Value, 1)
            }
            this._activeKeys[key] = paramIds
            this._debug(`按键按下: ${key} → ${filename}`)
        } catch (e) {
            console.error(`按键表情应用失败 (${key}):`, e)
            showToast('😅 按键表情应用失败', 'error')
        }
    },

    /**
     * 移除按键表情（keyup 时调用）
     * 仅当参数引用计数归零时才清除，避免影响其他按键
     * @param {string} key - 键盘事件 key 值
     */
    _removeKeyExpression(key) {
        if (!this.model) return
        const paramIds = this._activeKeys[key]
        if (!paramIds) return

        const coreModel = this.model.internalModel.coreModel
        if (!coreModel) return

        for (const paramId of paramIds) {
            this._paramRefCount[paramId]--
            if (this._paramRefCount[paramId] <= 0) {
                delete this._paramRefCount[paramId]
                // Overwrite (2) 混合模式归零
                coreModel.setParameterValueById(paramId, 0, 2)
            }
        }
        delete this._activeKeys[key]
        this._debug(`按键松开: ${key}`)
    },

    /**
     * 判断鼠标屏幕坐标是否落在模型的可见边界框内
     * @param {number} clientX - 鼠标 clientX
     * @param {number} clientY - 鼠标 clientY
     * @returns {boolean}
     */
    _isPointOnModel(clientX, clientY) {
        if (!this.model || !this.app) return false
        const container = document.getElementById(this.config.containerId)
        if (!container) return false
        const rect = container.getBoundingClientRect()
        // 鼠标在容器内的相对坐标
        const mx = clientX - rect.left
        const my = clientY - rect.top
        // 变换到模型本地坐标空间（_resizeModel 的逆运算）
        const localX = (mx - this.model.x) / this.model.scale.x
        const localY = (my - this.model.y) / this.model.scale.y
        const bounds = this.model.getLocalBounds()
        return (
            bounds.width > 0 &&
            bounds.height > 0 &&
            localX >= bounds.x &&
            localX <= bounds.x + bounds.width &&
            localY >= bounds.y &&
            localY <= bounds.y + bounds.height
        )
    },

    _showFallback(container = document.getElementById(this.config.containerId)) {
        if (!container) return
        // 当 Live2D 无法加载时显示静态占位
        const fallback = document.createElement('div')
        if (this.config.mode === 'mascot') {
            fallback.className = 'fallback-text'
        } else {
            fallback.style.cssText = `
                position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
                font-size: 80px; text-align: center; color: rgba(255,255,255,0.2);
            `
        }
        fallback.textContent = '🌸'
        container.appendChild(fallback)
    },
}
