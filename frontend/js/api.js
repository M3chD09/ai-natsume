/* ========== 后端 API 客户端 ========== */

export const API = {
    // 后端基址：固定同源（前端由后端静态托管或经 Vite 代理）
    BASE: '',

    /**
     * 通用 JSON 请求助手：非 2xx 或网络失败时抛错（仅状态码文案）。
     * 返回解析后的 JSON；onError 提供时捕获异常并返回其值（默认 null），
     * 让调用方按各自语义处理失败（false / [] / null / { error } 等）。
     */
    async _request(method, path, { body, onError } = {}) {
        try {
            const resp = await fetch(`${this.BASE}${path}`, {
                method,
                headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
                body: body !== undefined ? JSON.stringify(body) : undefined,
            })
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
            return await resp.json()
        } catch (e) {
            if (onError) return onError(e)
            console.error(`${method} ${path} 失败:`, e)
            return null
        }
    },

    /** 由后端返回的图片相对路径，构造可访问的 URL */
    imageUrl(imagePath) {
        // 兼容 data/images/ 子目录：不能简单 pop 取文件名，否则子目录会被截断
        const rel = imagePath.startsWith('data/images/') ? imagePath.slice('data/images/'.length) : imagePath
        return `${this.BASE}/api/images/${rel}`
    },

    /** SSE 流式聊天（POST，避免把用户消息放入 URL/query） */
    chatStream(message, callbacks, requestId = '') {
        const controller = new AbortController()
        const STALL_TIMEOUT = 180000 // 应大于后端 LLM 流式超时(120s)
        let finished = false

        const fail = (message, retryable = true) => {
            if (finished) return
            finished = true
            if (callbacks.onError) callbacks.onError(message, retryable)
        }

        const handleEvent = (rawEvent) => {
            const dataLine = rawEvent
                .split(/\r?\n/)
                .filter((line) => line.startsWith('data:'))
                .map((line) => line.slice(5).trimStart())
                .join('\n')
            if (!dataLine) return
            if (dataLine === '[DONE]') {
                finished = true
                return
            }

            try {
                const data = JSON.parse(dataLine)
                switch (data.type) {
                    case 'text':
                        if (callbacks.onChunk) callbacks.onChunk(data.content)
                        break
                    case 'done':
                        finished = true
                        if (callbacks.onDone) callbacks.onDone(data.content)
                        break
                    case 'error':
                        finished = true
                        if (callbacks.onError) callbacks.onError(data.content, data.retryable === true)
                        break
                    case 'image_pending':
                        if (callbacks.onImagePending) callbacks.onImagePending()
                        break
                    case 'image':
                        if (callbacks.onImage) callbacks.onImage(data.content)
                        break
                    case 'image_error':
                        if (callbacks.onImageError) callbacks.onImageError(data.content)
                        break
                    case 'expression':
                        if (callbacks.onExpression) callbacks.onExpression(data.content)
                        break
                }
            } catch {
                // 忽略不完整或非 JSON 的 SSE 数据块，继续等待后续数据
            }
        }

        const readWithTimeout = async (reader) => {
            let timer
            try {
                return await Promise.race([
                    reader.read(),
                    new Promise((_, reject) => {
                        timer = setTimeout(() => reject(new Error('SSE_STALL_TIMEOUT')), STALL_TIMEOUT)
                    }),
                ])
            } finally {
                if (timer) clearTimeout(timer)
            }
        }

        ;(async () => {
            let reader = null
            try {
                const resp = await fetch(`${this.BASE}/api/chat/stream`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ message, request_id: requestId }),
                    signal: controller.signal,
                })
                if (!resp.ok) {
                    fail(`聊天请求失败（HTTP ${resp.status}）`, resp.status >= 500)
                    return
                }
                if (!resp.body) {
                    fail('浏览器不支持流式响应', false)
                    return
                }

                reader = resp.body.getReader()
                const decoder = new TextDecoder()
                let buffer = ''
                while (!finished) {
                    const { value, done } = await readWithTimeout(reader)
                    if (done) break
                    buffer += decoder.decode(value, { stream: true })
                    let separator
                    while ((separator = buffer.indexOf('\n\n')) >= 0) {
                        const rawEvent = buffer.slice(0, separator)
                        buffer = buffer.slice(separator + 2)
                        handleEvent(rawEvent)
                        if (finished) break
                    }
                }
                if (!finished) fail('连接中断', true)
            } catch (e) {
                if (e.name === 'AbortError' || finished) return
                fail(e.message === 'SSE_STALL_TIMEOUT' ? '回复超时，请重试' : '连接中断', true)
            } finally {
                if (reader) await reader.cancel().catch(() => {})
            }
        })()

        return controller
    },

    /** TTS 文本转语音（emotion 可选：用于 voice_map 选择 voice） */
    tts(text, emotion = '') {
        return this._request('POST', '/api/tts', {
            body: { text, emotion },
            onError: (e) => {
                console.error('TTS 请求失败:', e)
                return null // { audio: base64, format: "mp3" | ... } 或 null
            },
        })
    },

    /** 图片生成 */
    generateImage(prompt) {
        return this._request('POST', '/api/image/generate', {
            body: { prompt, negative_prompt: '' },
            onError: (e) => {
                console.error('图片生成失败:', e)
                return null
            },
        })
    },

    /** 获取画图场景列表 */
    getScenes() {
        return this._request('GET', '/api/image/scenes', {
            onError: (e) => {
                console.error('获取场景列表失败:', e)
                return []
            },
        }).then((data) => data?.scenes || [])
    },

    /** 场景画图 */
    generateSceneImage(sceneType, customPrompt = '') {
        return this._request('POST', '/api/image/generate/scene', {
            body: { scene_type: sceneType, custom_prompt: customPrompt },
            onError: (e) => {
                console.error('场景画图失败:', e)
                return null
            },
        })
    },

    /** 获取对话历史 */
    getHistory(limit = 50) {
        return this._request('GET', `/api/history?limit=${limit}`, {
            onError: (e) => {
                console.error('获取历史失败:', e)
                return null // null = 加载失败（区别于空历史），由调用方提示
            },
        }).then((data) => (data === null ? null : data.history || []))
    },

    /** 清空对话历史 */
    clearHistory() {
        return this._request('POST', '/api/history/clear', {
            onError: (e) => {
                console.error('清空历史失败:', e)
                return false
            },
        }).then((data) => data !== false && !!data)
    },

    /** 撤回最后一条未完成轮次的用户消息（停止生成时调用，避免刷新后复活） */
    recallLastMessage() {
        return this._boolRequest('POST', '/api/history/recall', undefined, '撤回消息失败')
    },

    /** 获取长期记忆列表 */
    getMemories(limit = 100) {
        return this._request('GET', `/api/memories?limit=${limit}`, {
            onError: (e) => {
                console.error('获取记忆失败:', e)
                return null
            },
        }).then((data) => (data === null ? null : data.memories || []))
    },

    /** 手动新增一条记忆 */
    addMemory(content, kind = 'fact', importance = 0.5) {
        return this._boolRequest('POST', '/api/memories', { content, kind, importance }, '新增记忆失败')
    },

    /** 编辑一条记忆 */
    updateMemory(id, fields) {
        return this._boolRequest('PUT', `/api/memories/${id}`, fields, '编辑记忆失败')
    },

    /** 删除一条记忆 */
    deleteMemory(id) {
        return this._boolRequest('DELETE', `/api/memories/${id}`, undefined, '删除记忆失败')
    },

    /** 清空所有记忆 */
    clearMemories() {
        return this._boolRequest('POST', '/api/memories/clear', undefined, '清空记忆失败')
    },

    /** 获取滚动会话摘要 */
    getMemorySummary() {
        return this._request('GET', '/api/memories/summary', {
            onError: (e) => {
                console.error('获取会话摘要失败:', e)
                return null
            },
        })
    },

    /** 重置会话摘要 */
    resetMemorySummary() {
        return this._boolRequest('POST', '/api/memories/summary/reset', undefined, '重置会话摘要失败')
    },

    /** 导出全部记忆为 JSON 并触发浏览器下载；成功返回 true */
    async exportMemories() {
        try {
            const resp = await fetch(`${this.BASE}/api/memories/export`)
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
            const blob = await resp.blob()
            const url = URL.createObjectURL(blob)
            const a = document.createElement('a')
            a.href = url
            a.download = 'ai-natsume-memories.json'
            a.click()
            // 延迟回收：click 后立即 revoke 可能发生在下载开始读取 blob 之前，
            // 导致部分浏览器下载 0 字节文件
            setTimeout(() => URL.revokeObjectURL(url), 10_000)
            return true
        } catch (e) {
            console.error('导出记忆失败:', e)
            return false
        }
    },

    /** 导入记忆 JSON 文件（File 对象），返回 { imported, skipped } 或 null */
    async importMemories(file) {
        try {
            const data = JSON.parse(await file.text())
            return await this._request('POST', '/api/memories/import', {
                body: data,
                onError: (e) => {
                    console.error('导入记忆失败:', e)
                    return null
                },
            })
        } catch (e) {
            console.error('读取导入文件失败:', e)
            return null
        }
    },

    /** 成功返回 true、失败 toast 式返回 false 的布尔型请求助手 */
    _boolRequest(method, path, body, errorLabel) {
        return this._request(method, path, {
            body,
            onError: (e) => {
                console.error(`${errorLabel}:`, e)
                return false
            },
        }).then((data) => data !== false && !!data)
    },

    /** 获取系统提示词模式（available / labels / paren / stage 由后端单一数据源驱动） */
    getSystemPromptMode() {
        return this._request('GET', '/api/system-prompt/mode').then((data) => {
            if (data) return data
            // 兜底：后端不可达时的静态默认（与后端 DEFAULT_* 常量保持一致）
            return {
                mode: 'zh',
                available: ['ja', 'zh'],
                labels: { ja: '日本語', zh: '中文' },
                paren: 'on',
                stage: 'new_lovers',
                paren_options: ['on', 'off'],
                paren_labels: { on: '开启', off: '关闭' },
                stage_options: ['crush', 'new_lovers', 'dating', 'long_term'],
                stage_labels: { crush: '暗恋期', new_lovers: '刚成为恋人', dating: '热恋期', long_term: '长相厮守' },
            }
        })
    },

    /** 设置系统提示词模式（含括号描写 / 交往阶段） */
    setSystemPromptMode(mode, paren, stage) {
        return this._boolRequest('PUT', '/api/system-prompt/mode', { mode, paren, stage }, '保存系统提示词模式失败')
    },

    /** 获取 AI 自动发图状态 */
    getAutoImage() {
        return this._request('GET', '/api/settings/auto_image').then((data) => data || { enabled: false })
    },

    /** 设置 AI 自动发图状态 */
    setAutoImage(enabled) {
        return this._boolRequest('PUT', '/api/settings/auto_image', { enabled }, '保存自动发图状态失败')
    },

    /** 获取运行时设置（API Key 已脱敏） */
    getSettings() {
        return this._request('GET', '/api/settings', {
            onError: (e) => {
                console.error('获取设置失败:', e)
                return null
            },
        })
    },

    /** 保存运行时设置（错误向上抛给调用方展示具体文案） */
    async saveSettings(data) {
        const resp = await fetch(`${this.BASE}/api/settings`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data),
        })
        const result = await resp.json()
        if (!resp.ok) throw new Error(result.detail || result.error || `HTTP ${resp.status}`)
        return result
    },

    /** 从 OpenAI 兼容 API 拉取模型列表 */
    listModels(baseUrl, apiKey, section) {
        return this._request('POST', '/api/models/list', {
            body: { base_url: baseUrl, api_key: apiKey, section },
            onError: (e) => {
                console.error('获取模型列表失败:', e)
                return { error: '无法连接到服务' }
            },
        })
    },

    /** 获取表情列表（单一数据源） */
    async getExpressions() {
        try {
            const data = await this._request('GET', '/api/expressions')
            return data?.expressions || []
        } catch {
            return []
        }
    },

    /** 获取服务状态 */
    async getStatus() {
        try {
            return await this._request('GET', '/api/status')
        } catch {
            return null
        }
    },

    /** 三项服务连通性检测（LLM / image / TTS），返回 { llm, image, tts } 或 null */
    async diagnosticsCheck() {
        try {
            return await this._request('POST', '/api/diagnostics/check')
        } catch {
            return null
        }
    },

    /** 恢复内置配置（按 section），返回 { restored, source } 或 null */
    async restorePreset(section) {
        try {
            return await this._request('POST', `/api/settings/${section}/restore_preset`)
        } catch {
            return null
        }
    },
}
