/* 流式语音会话状态机：分段 / 补齐 / 合成队列 / 播放循环。
 * DOM 与网络副作用全部通过依赖注入（synthesize / play / onPlayingChange /
 * onFirstFailure），本模块保持纯逻辑，便于单测覆盖各分支。 */

import { takeSpeechSegment } from './speechText.js'

const PREFETCH = 2

export function createSpeechCoordinator({ synthesize, play, onPlayingChange, onFirstFailure }) {
    let current = null
    let tokenCounter = 0

    function isActive(token) {
        return current?.token === token
    }

    function invalidate() {
        current = null
        tokenCounter++
    }

    // 合成请求拒绝按失败处理（返回 null），播放循环据此跳过该段；
    // 若让 rejection 穿透，finally 里的 pump 重启会让循环无限重试
    function safeSynthesize(text, emotion) {
        return synthesize(text, emotion).catch((error) => {
            console.warn('[TTS] synthesis request failed:', error)
            return null
        })
    }

    function startSession(msg, { recordSegments = false } = {}) {
        // 独立于 stopVoice() 的 invalidate：即使调用方没有先调 stopVoice()，
        // 此处也保证旧会话立即失效，避免两路语音并发播放。
        invalidate()
        if (recordSegments) msg.speechSegments = []
        const session = {
            token: ++tokenCounter,
            msg,
            recordSegments,
            emotion: '',
            buffer: '',
            textSeen: '',
            finished: false,
            queue: [],
            playLoopRunning: false,
            failureShown: false,
        }
        current = session
        msg.hasVoice = true
        pump(session)
        return session
    }

    function cancel(session) {
        if (!session || current !== session) return
        invalidate()
    }

    function setEmotion(session, emotion) {
        if (!session || !isActive(session.token)) return
        session.emotion = emotion || ''
        for (const item of session.queue) {
            if (!item.started) item.emotion = session.emotion
        }
    }

    function feed(session, chunk, force = false) {
        // force 时允许空 chunk：对已有 buffer 原地 flush，不追加新文本
        if (!session || (!chunk && !force)) return
        // textSeen 也要覆盖失效后的 chunk：done 可能在 replay 抢占后到达，
        // 记录完整已见文本才能精确补齐缺失尾段，避免按全文重播。
        session.textSeen += chunk
        session.buffer = (session.buffer + chunk).trimStart()
        const active = isActive(session.token)

        while (true) {
            const segment = takeSpeechSegment(session.buffer, force)
            if (!segment) break
            session.buffer = session.buffer.slice(segment.length).trimStart()
            const text = segment.trim()
            if (!text) continue
            // 会话被重播等替换后只记录不再合成，保证重播拿到完整分段
            if (session.recordSegments) session.msg.speechSegments.push({ text, emotion: session.emotion })
            if (active) enqueue(session, text)
        }
    }

    function finish(session, fullText, emotion = '') {
        if (!session) return

        if (!isActive(session.token)) {
            // 会话已被替换：不再播放，但仍按 done 全文补齐未记录的尾段，
            // 保证后续重播拿到完整分段。
            if (session.recordSegments) {
                session.emotion = emotion || ''
                if (session.textSeen && fullText.startsWith(session.textSeen)) {
                    feed(session, fullText.slice(session.textSeen.length), true)
                } else {
                    feed(session, '', true)
                }
            }
            return
        }

        if (session.finished) return

        if (session.textSeen) {
            // done 事件带的是完整文本。若上游 fallback 重复 emit，这里只补增量，防止整段 TTS 重播。
            if (fullText.startsWith(session.textSeen)) {
                setEmotion(session, emotion)
                feed(session, fullText.slice(session.textSeen.length), true)
            } else {
                // 全文与已接收流不一致时不能按全文补播（会重复整段），
                // 也不能把 buffer 再当新 chunk 追加（尾巴会被读两遍）：
                // 空 chunk + force 原地 flush 未成句的尾巴，避免音频静默截断
                console.warn('[TTS] done text mismatched streamed text; flushing buffer only')
                setEmotion(session, emotion)
                feed(session, '', true)
            }
        } else {
            setEmotion(session, emotion)
            feed(session, fullText, true)
        }
        session.finished = true
    }

    function enqueue(session, text) {
        // 分段记录在 feed 里完成，这里只负责合成队列
        session.queue.push({ text, emotion: session.emotion, started: false, promise: null })
        pump(session)
    }

    function pump(session) {
        if (!isActive(session.token)) return

        // 当前段 + 至多两段预取；等待播放的段太多反而会放大重复合成的浪费
        while (session.queue.length <= 1 + PREFETCH) {
            const item = session.queue.find((candidate) => !candidate.started)
            if (!item) break
            item.started = true
            item.promise = safeSynthesize(item.text, item.emotion)
        }

        if (!session.playLoopRunning && session.queue.length) {
            playQueue(session)
        }
    }

    async function playQueue(session) {
        session.playLoopRunning = true
        const token = session.token
        onPlayingChange(session.msg, true)

        try {
            while (isActive(token)) {
                const item = session.queue[0]
                if (!item) break

                if (!item.started) {
                    item.started = true
                    item.promise = safeSynthesize(item.text, item.emotion)
                }
                const url = await item.promise
                if (!isActive(token)) return

                if (!url) {
                    session.queue.shift()
                    if (!session.failureShown) {
                        session.failureShown = true
                        onFirstFailure(item.text)
                    }
                    continue
                }

                session.queue.shift()
                try {
                    await play(url, session.msg)
                } catch (error) {
                    // 播放层通常自行兜底结算，这里兜住 rejection 防止循环中断
                    console.warn('[TTS] playback failed:', error)
                }
                if (!isActive(token)) return
            }
        } finally {
            session.playLoopRunning = false
            if (isActive(token)) {
                onPlayingChange(session.msg, false)
                pump(session)
            }
        }
    }

    /** 重播旧回复：优先复用当轮的分段合成缓存，历史消息则按句重新合成 */
    function replay(msg) {
        const session = startSession(msg)
        onPlayingChange(session.msg, true)

        if (Array.isArray(msg.speechSegments) && msg.speechSegments.length) {
            for (const segment of msg.speechSegments) {
                session.emotion = segment.emotion || ''
                enqueue(session, segment.text)
            }
            return session
        }

        feed(session, msg.content, true)
        return session
    }

    return { startSession, cancel, invalidate, setEmotion, feed, finish, replay, isActive }
}
