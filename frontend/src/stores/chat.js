/* ========== 聊天状态：消息列表 / SSE 流式 / TTS / 画图 ========== */

import { reactive } from 'vue'
import { API } from '../../js/api.js'
import { showToast } from '../../js/toast.js'
import { Live2DRenderer } from '../../js/live2d.js'
import { confirmBox } from './ui.js'
import { createSpeechCoordinator } from '../utils/speechSession.js'

let _nextId = 1

/**
 * 请求超时兜底：超时后按 fallbackValue 结算（null/undefined = 失败语义，
 * 调用方据此提示；传入具体值则视为成功结果）。
 */
function withTimeout(promise, ms, fallbackValue = null) {
    return Promise.race([promise, new Promise((resolve) => setTimeout(() => resolve(fallbackValue), ms))])
}

export const chat = reactive({
    messages: [],
    isProcessing: false,
    // 画图与聊天流并发的竞态保护
    chatActive: false,
    voiceEnabled: true,

    // 画图对话框状态
    drawVisible: false,
    drawScenes: [],
    drawSelectedScene: null,
    drawPrompt: '',

    // 图片查看器状态
    viewerSrc: '',
})

function addMessage(fields) {
    const msg = { id: _nextId++, content: '', ...fields }
    chat.messages.push(msg)
    // 返回数组中的 reactive 代理而非原始对象：直接改原始对象不触发 Proxy set，
    // 流式追加 content 时界面不会更新
    return chat.messages[chat.messages.length - 1]
}

/* ===== 消息构造 ===== */

export function addUserMessage(text) {
    return addMessage({ role: 'user', content: text })
}

export function addAIMessage(text = '', typing = false) {
    return addMessage({ role: 'ai', content: text, typing })
}

export function addSystemMessage(text) {
    return addMessage({ role: 'system', content: text })
}

export function addErrorMessage(text) {
    return addMessage({ role: 'error', content: `⚠️ ${text}` })
}

/** 移除一条消息（重试时删除本轮失败气泡） */
export function removeMessage(id) {
    const i = chat.messages.findIndex((m) => m.id === id)
    if (i >= 0) chat.messages.splice(i, 1)
}

/* ===== 发送与流式接收 ===== */

// 当前流式请求的句柄（停止生成用）；流结束/出错/手动停止后置空
let chatAbort = null
// 流式中的本轮消息引用（停止/撤回时收尾用）：{ user, ai, text }
let streamingTurn = null
// 语音状态机抽到 utils/speechSession.js（纯逻辑，便于单测），
// 合成 / 播放 / 状态提示等浏览器副作用在此注入；
// 旧会话失效后，未完成合成的结果只进缓存，不再参与播放
const _speech = createSpeechCoordinator({
    synthesize: _getSpeechAudio,
    play: _playFromCache,
    onPlayingChange: setPlaying,
    onFirstFailure: _showSynthesisFailure,
})

/**
 * 停止并撤回：中止 SSE 流，删除本轮用户消息与 AI 气泡，把原文还原到输入框。
 * abort 触发 AbortError，api.js 的 catch 静默退出（不走 onError），收尾在此手动完成。
 * 后端已入库的用户消息通过 recall 端点删除，否则刷新后会"复活"。
 */
export function stopGeneration() {
    // 仅聊天流可撤回：绘图（isProcessing）期间 streamingTurn 为空，
    // 走到这里会误删上一轮已入库的用户消息
    if (!chat.chatActive) return
    const turn = streamingTurn
    const inputArea = document.getElementById('message-input')

    chatAbort?.abort()
    chatAbort = null
    streamingTurn = null

    // 还原输入框内容与高度
    if (inputArea && turn) {
        inputArea.value = turn.text
        inputArea.dispatchEvent(new Event('input'))
    }

    // 删除本轮两条气泡
    if (turn) {
        removeMessage(turn.user.id)
        removeMessage(turn.ai.id)
    }

    chat.isProcessing = false
    chat.chatActive = false
    Live2DRenderer.setExpression('default')
    stopVoice()

    // 删除后端已入库的用户消息（异步，不阻塞界面收尾）
    API.recallLastMessage()
}

/**
 * 发送消息（可传 text 覆盖输入框内容，供"重试"复用）
 * @param {string} [text]
 * @param {string} [requestId]
 */
export function send(text, requestId = '') {
    const inputArea = document.getElementById('message-input')
    const content = (text !== undefined ? text : inputArea?.value || '').trim()
    if (!content || chat.isProcessing) return
    const chatRequestId = requestId || crypto.randomUUID()

    const userMsg = addUserMessage(content)
    if (inputArea) {
        inputArea.value = ''
        inputArea.style.height = 'auto'
    }
    chat.isProcessing = true
    chat.chatActive = true
    // 等待 LLM 回复期间显示加载菊花（旋转），回复结束/出错后恢复
    Live2DRenderer.setExpression('loading')

    const aiMsg = addAIMessage('', true)
    streamingTurn = { user: userMsg, ai: aiMsg, text: content }
    // 捕获本轮会话引用：回调里只操作自己的会话，避免重播等操作替换全局会话后串音
    const speechSession = chat.voiceEnabled ? _startSpeech(aiMsg, { recordSegments: true }) : null

    // 本次对话中 AI 触发的 emotion，用于随 TTS 请求选择 voice
    let currentEmotion = null

    chatAbort = API.chatStream(
        content,
        {
            onChunk: (chunk) => {
                // 直接追加到响应式字符串，Vue 只 patch 该消息的文本节点
                aiMsg.content += chunk
                if (speechSession) _speech.feed(speechSession, chunk)
            },
            onImagePending: () => {
                aiMsg.imagePending = true
            },
            onImage: (imageData) => {
                aiMsg.imagePending = false
                if (imageData.image_path) aiMsg.imagePath = imageData.image_path
            },
            onImageError: (errorMsg) => {
                aiMsg.imagePending = false
                aiMsg.imageError = errorMsg
            },
            onExpression: (emotion) => {
                currentEmotion = emotion
                Live2DRenderer.setExpression(emotion)
                _speech.setEmotion(speechSession, emotion)
            },
            onDone: (fullText) => {
                aiMsg.typing = false
                chat.isProcessing = false
                chat.chatActive = false
                streamingTurn = null
                chatAbort = null
                // 结束加载菊花：LLM 本轮主动设置的表情优先，否则回默认
                Live2DRenderer.setExpression(currentEmotion || 'default')

                // 自动 TTS 播放；currentEmotion 归一化为 "" 避免请求体带 null
                if (speechSession && fullText) _speech.finish(speechSession, fullText, currentEmotion || '')
            },
            onError: (error, retryable) => {
                // 当前会话仍占用播放器时必须走 stopVoice：cancel 只使会话失效，
                // 不会停止已开始的 Audio，playQueue 也不会为旧会话复位按钮状态。
                if (_speech.isActive(speechSession?.token)) stopVoice()
                else _speech.cancel(speechSession)
                // 保留未成句的尾部，避免已显示文本在重播时被 speechSegments 截断。
                _speech.feed(speechSession, '', true)
                handleStreamError(error, retryable, content, userMsg, aiMsg, chatRequestId)
            },
        },
        chatRequestId,
    )
}

/**
 * 流式出错：保留已流出的部分文本，气泡下追加错误提示
 * （可重试错误附"重试"按钮，重发本条消息）
 */
function handleStreamError(error, retryable, retryText, userMsg, aiMsg, requestId) {
    const hasPartial = aiMsg.content.trim().length > 0
    aiMsg.typing = false

    if (hasPartial) {
        // 已有部分回复 → 保留气泡，只追加错误行，避免"已说的话蒸发"
        aiMsg.error = error
        aiMsg.retryable = retryable
        // 重试所需：本轮的用户消息 id / 原文 / 请求 id
        aiMsg.retryUserMsgId = userMsg.id
        aiMsg.retryText = retryText
        aiMsg.requestId = requestId
    } else {
        // 无任何已流出内容 → 移除占位气泡，改用独立错误消息。
        // 用户消息保留：后端已入库，删掉会导致刷新后消息"复活"
        removeMessage(aiMsg.id)
        addErrorMessage(error)
    }

    chat.isProcessing = false
    chat.chatActive = false
    streamingTurn = null
    chatAbort = null
    Live2DRenderer.setExpression('default')
}

/** 重试：移除本轮失败的两条消息后原样重发 */
export function retryFailed(userMsgId, aiMsgId, retryText, requestId) {
    removeMessage(userMsgId)
    removeMessage(aiMsgId)
    send(retryText, requestId)
}

/* ===== 加载历史 ===== */

export async function loadHistory() {
    const history = await API.getHistory()
    chat.messages = []
    if (history === null) {
        // 历史加载失败 ≠ 空历史：提示用户，而不是假装"从没聊过"
        addSystemMessage('⚠️ 历史记录加载失败（请检查后端连接）')
        return
    }
    for (const msg of history) {
        if (msg.role === 'user') {
            addMessage({ role: 'user', content: msg.content })
        } else if (msg.role === 'assistant') {
            // hasVoice：为历史 AI 消息提供语音重播按钮
            const m = addMessage({ role: 'ai', content: msg.content, hasVoice: true })
            if (msg.image_path) m.imagePath = msg.image_path
        }
    }
}

/* ===== 清空对话 ===== */

/**
 * 清空对话（带自绘确认弹窗）。
 * 原生 confirm 在 Electron 中为同步模态对话框，关闭后常导致窗口失焦、
 * 输入框无法用鼠标定位光标；改为网页弹窗可避免该问题。
 */
export async function confirmClearHistory() {
    const ok = await confirmBox('清空所有对话？', '此操作将删除全部聊天记录，且无法恢复。')
    if (!ok) return
    stopVoice()
    await API.clearHistory()
    chat.messages = []
    addSystemMessage('对话已清空')
    // 清空后把焦点还给输入框，方便直接输入下一条消息
    document.getElementById('message-input')?.focus()
}

/* ===== 语音会话（状态机见 utils/speechSession.js）===== */

/** 新建语音会话：先停掉上一条的音频与会话，避免两路声音叠加 */
function _startSpeech(msg, options = {}) {
    stopVoice()
    return _speech.startSession(msg, options)
}

/** 合成失败提示：整个会话只在第一个失败段提示一次 */
function _showSynthesisFailure(text) {
    showToast('⚠️ 语音合成失败，请稍后重试', 'error')
    console.warn('[TTS] streaming synthesis failed for:', text)
}

/** 获取某一段音频 URL：命中 LRU 直接复用，否则调用现有 OpenAI 兼容 TTS API */
async function _getSpeechAudio(text, emotion = '') {
    const cacheKey = emotion || ''
    const cached = _getTTSUrl(text, cacheKey)
    if (cached) return cached

    // 后端 45s 超时，前端再给一小段兜底；请求异常由语音状态机按失败段处理
    const result = await withTimeout(API.tts(text, emotion), 50000)
    if (!result || !result.audio) return null

    const url = _ttsUrl(result)
    _putTTS(text, cacheKey, url)
    return url
}

const _ttsCache = new Map()
const _TTS_CACHE_MAX = 20
// 当前播放中的音频（非响应式：按钮状态由 msg.voicePlaying 驱动）
let _currentAudio = null
let _playingMsgId = null

/** 重播旧回复：优先复用当轮的分段合成缓存，历史消息则按句重新合成 */
export function replayTTS(msg) {
    if (!msg?.content?.trim()) return
    msg.hasVoice = true
    stopVoice()
    _speech.replay(msg)
}

/** base64 + format → blob URL */
function _ttsUrl({ audio: audioB64, format }) {
    const mime = _audioMime(format || 'mp3')
    const bytes = atob(audioB64)
    const buf = new Uint8Array(bytes.length)
    for (let i = 0; i < bytes.length; i++) buf[i] = bytes.charCodeAt(i)
    return URL.createObjectURL(new Blob([buf], { type: mime }))
}

/** 读取缓存（LRU，命中时刷新顺序） */
function _getTTSUrl(text, emotionKey = '') {
    const key = text + '\n' + emotionKey
    if (!_ttsCache.has(key)) return null
    const url = _ttsCache.get(key)
    _ttsCache.delete(key)
    _ttsCache.set(key, url)
    return url
}

/** 写入缓存，超过上限时淘汰最久未用的条目（正在播放的除外） */
function _putTTS(text, emotionKey, url) {
    const key = text + '\n' + emotionKey
    if (_ttsCache.has(key)) URL.revokeObjectURL(_ttsCache.get(key))
    _ttsCache.set(key, url)
    while (_ttsCache.size > _TTS_CACHE_MAX) {
        const oldest = _ttsCache.keys().next().value
        const oldestUrl = _ttsCache.get(oldest)
        // 正在播放的 blob URL 被 revoke 会中断未完成的加载；先跳过，
        // 播放结束后 stopVoice/_putTTS 的后续淘汰仍会回收它
        if (oldestUrl === _currentAudio?.src && !_currentAudio.paused) {
            // 把它移到队尾，避免死循环阻塞其他条目的淘汰
            _ttsCache.delete(oldest)
            _ttsCache.set(oldest, oldestUrl)
            break
        }
        URL.revokeObjectURL(oldestUrl)
        _ttsCache.delete(oldest)
    }
}

function setPlaying(msg, playing) {
    if (msg) msg.voicePlaying = playing
    if (!playing) _playingMsgId = null
    else if (msg) _playingMsgId = msg.id
}

/** 停止当前播放、复位播放态，并让当前语音会话失效 */
export function stopVoice() {
    _speech.invalidate()
    if (_currentAudio && !_currentAudio.paused) _currentAudio.pause()
    _currentAudio = null
    if (_playingMsgId != null) {
        const prev = chat.messages.find((m) => m.id === _playingMsgId)
        if (prev) prev.voicePlaying = false
        _playingMsgId = null
    }
}

/** 从 blob URL 创建 Audio 并播放 */
function _playFromCache(url, msg) {
    // 只暂停旧音频，不复位播放态：调用方（stopVoice/语音状态机播放循环）已处理
    // 上一条消息；这里若再调 stopVoice() 会把刚 setPlaying(true) 的当前消息
    // 一起清掉，导致按钮永远不变"停止"、也无法再次点击停止
    if (_currentAudio && !_currentAudio.paused) _currentAudio.pause()
    return new Promise((resolve) => {
        const audio = new Audio(url)
        let settled = false
        const finish = () => {
            if (settled) return
            settled = true
            // 旧 Audio 的 pause 事件可能晚于新会话的 play；只清理自己的引用，
            // 避免把正在播放的新音频从 stopVoice 可达状态里清掉。
            if (_currentAudio === audio) _currentAudio = null
            resolve()
        }
        audio.onended = finish
        audio.onerror = finish
        // 任何 pause() 都会 resolve 当前 Promise；语音播放循环在 await 之后
        // 通过 isActive(token) 检查决定退出还是继续，此处不自行判断会话状态。
        audio.onpause = finish
        audio.play().catch(finish)
        _currentAudio = audio
    })
}

/** 音频格式 → MIME 类型 */
function _audioMime(format) {
    const map = {
        mp3: 'audio/mpeg',
        wav: 'audio/wav',
        opus: 'audio/ogg',
        aac: 'audio/aac',
        flac: 'audio/flac',
        ogg: 'audio/ogg',
    }
    return map[format] || 'audio/mpeg'
}

/* ===== 画图 ===== */

/** 打开画图对话框并加载场景列表 */
export async function openDrawDialog() {
    chat.drawScenes = await API.getScenes()
    chat.drawSelectedScene = null
    chat.drawPrompt = ''
    chat.drawVisible = true
}

export function closeDrawDialog() {
    chat.drawVisible = false
    chat.drawSelectedScene = null
}

/** 发送画图请求（拍照按钮） */
export async function sendDrawRequest() {
    const custom = chat.drawPrompt.trim()
    const scene = chat.drawSelectedScene // 先保存，再关闭对话框
    closeDrawDialog()

    if (scene) {
        // 有选中场景 → 场景画图（custom 可选）
        addUserMessage(custom || '📸 拍一张' + (scene.label || '') + '的照片')
        await generateAndShowImage(null, scene.id, custom, scene.label)
    } else if (custom) {
        // 无场景但有自定义文字 → 纯自定义
        addUserMessage(custom)
        await generateAndShowImage(custom)
    } else {
        // 都没选 → 默认第一个场景（复用 openDrawDialog 已拉取的列表，失败才兜底重取）
        let scenes = chat.drawScenes
        if (!scenes.length) scenes = await API.getScenes()
        if (scenes.length > 0) {
            addUserMessage('📸 拍一张照片')
            await generateAndShowImage(null, scenes[0].id, '', scenes[0].label)
        } else {
            // 场景列表加载失败（后端不可达）→ 提示而不是静默关闭
            showToast('⚠️ 场景列表加载失败，请检查后端连接', 'error')
        }
    }
}

/** 生成图片并显示 */
async function generateAndShowImage(prompt, sceneType, customPrompt, sceneLabel) {
    chat.isProcessing = true

    const aiMsg = addAIMessage('📸 正在拍照...')

    // 图片请求超时兜底（120s+缓冲），避免图片接口挂起时界面无限等待
    let result
    if (sceneType) {
        result = await withTimeout(API.generateSceneImage(sceneType, customPrompt || ''), 130000)
    } else {
        result = await withTimeout(API.generateImage(prompt), 130000)
    }

    if (result && result.image_path) {
        aiMsg.content = sceneType ? (sceneLabel || '') + '拍了一张照片~ 📸' : '拍了一张照片给你~ 📸'
        aiMsg.imagePath = result.image_path
    } else {
        aiMsg.content = '😅 照片拍失败了，请稍后重试'
    }

    // 仅当没有进行中的聊天流时才复位输入状态，避免与聊天流 onDone/onError 竞态
    if (!chat.chatActive) chat.isProcessing = false
}

/* ===== 图片查看器 ===== */

export function openImageViewer(src) {
    chat.viewerSrc = src
}

export function closeImageViewer() {
    chat.viewerSrc = ''
}

/* ===== 工具栏开关 ===== */

export function toggleVoiceEnabled() {
    chat.voiceEnabled = !chat.voiceEnabled
    if (!chat.voiceEnabled) stopVoice()
}

/* ===== AI 自动发图开关（工具栏 📷 checkbox）===== */

export async function setAutoImage(wanted) {
    const ok = await API.setAutoImage(wanted)
    if (!ok) showToast('⚠️ 自动发图开关设置失败', 'error')
    return ok
}
