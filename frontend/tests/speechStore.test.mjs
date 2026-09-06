import test from 'node:test'
import assert from 'node:assert/strict'

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const flush = () => wait(0)

// chat.js 的 TTS 超时兜底没有清理句柄；用无句柄替身避免测试进程挂住。
const realSetTimeout = globalThis.setTimeout
globalThis.setTimeout = (callback, delay, ...args) => {
    if (delay === 50000) return { ref() {}, unref() {} }
    return realSetTimeout(callback, delay, ...args)
}

globalThis.document = {
    getElementById: () => ({ value: '', style: {}, dispatchEvent() {}, focus() {} }),
    createElement: () => ({ style: {}, classList: { add() {}, remove() {} } }),
    body: { appendChild() {} },
}
globalThis.requestAnimationFrame = (callback) => realSetTimeout(callback, 0)

let blobCount = 0
globalThis.URL.createObjectURL = () => `blob:speech-store-${++blobCount}`
globalThis.URL.revokeObjectURL = () => {}

function makeAudioFactory() {
    const audios = []
    class FakeAudio {
        constructor(url) {
            this.url = url
            this.paused = true
            audios.push(this)
        }

        play() {
            this.paused = false
            return Promise.resolve()
        }

        pause() {
            if (this.paused) return
            this.paused = true
            this.onpause?.()
        }

        end() {
            const wasPlaying = !this.paused
            this.paused = true
            if (wasPlaying) this.onpause?.()
            this.onended?.()
        }
    }
    return { Audio: FakeAudio, audios }
}

function stubTts(calls) {
    const { Audio, audios } = makeAudioFactory()
    globalThis.Audio = Audio
    API.tts = async (text, emotion = '') => {
        calls.push([text, emotion])
        return { audio: Buffer.from(text).toString('base64'), format: 'mp3' }
    }
    return audios
}

const { chat, addAIMessage, replayTTS, send, stopGeneration, stopVoice, toggleVoiceEnabled } =
    await import('../src/stores/chat.js')
const { API } = await import('../js/api.js')

function resetState({ voiceEnabled = true } = {}) {
    chat.messages = []
    chat.isProcessing = false
    chat.chatActive = false
    chat.voiceEnabled = voiceEnabled
}

test('streamed reply records sentence segments and plays them in order', async () => {
    resetState()
    const ttsCalls = []
    stubTts(ttsCalls)

    API.chatStream = (message, callbacks) => {
        setTimeout(() => {
            callbacks.onChunk('你好。')
            callbacks.onExpression('happy')
            callbacks.onChunk('今天天气不错')
            callbacks.onDone('你好。今天天气不错')
        }, 0)
        return { abort() {} }
    }

    send('打个招呼', 'stream-done')
    await flush()
    await wait(20)

    const aiMsg = chat.messages.find((message) => message.role === 'ai')
    assert.equal(aiMsg.content, '你好。今天天气不错')
    assert.equal(aiMsg.typing, false)
    assert.equal(aiMsg.hasVoice, true)
    assert.deepEqual(
        aiMsg.speechSegments.map((segment) => [segment.text, segment.emotion]),
        [
            ['你好。', ''],
            ['今天天气不错', 'happy'],
        ],
    )
    assert.deepEqual(ttsCalls, [
        ['你好。', ''],
        ['今天天气不错', 'happy'],
    ])
    stopVoice()
    assert.equal(aiMsg.voicePlaying, false)
})

test('stream error stops playback, keeps the unspoken tail, and makes it replayable', async () => {
    resetState()
    const ttsCalls = []
    const audios = stubTts(ttsCalls)

    API.chatStream = (message, callbacks) => {
        setTimeout(() => callbacks.onChunk('你好。tail'), 0)
        setTimeout(() => callbacks.onError('stream interrupted', true), 30)
        return { abort() {} }
    }

    send('可能中断', 'stream-error')
    await flush()

    const aiMsg = chat.messages.find((message) => message.role === 'ai')
    for (let i = 0; i < 20 && !aiMsg.voicePlaying; i++) {
        await flush()
    }
    assert.equal(aiMsg.voicePlaying, true)
    assert.equal(audios[0]?.paused, false)

    for (let i = 0; i < 30 && aiMsg.voicePlaying; i++) {
        await flush()
    }
    assert.equal(aiMsg.voicePlaying, false)
    assert.equal(aiMsg.error, 'stream interrupted')
    assert.equal(aiMsg.retryable, true)

    replayTTS(aiMsg)
    await flush()
    await wait(10)

    assert.deepEqual(
        aiMsg.speechSegments.map((segment) => segment.text),
        ['你好。', 'tail'],
    )
    assert.ok(ttsCalls.some(([text]) => text === 'tail'))
    stopVoice()
})

test('history replay re-splits content because recorded segments are unavailable', async () => {
    resetState()
    const ttsCalls = []
    stubTts(ttsCalls)

    const msg = addAIMessage('第一句。第二句？')
    msg.hasVoice = true

    replayTTS(msg)
    await flush()
    await wait(10)

    assert.equal(msg.hasVoice, true)
    assert.deepEqual(
        ttsCalls.map(([text]) => text),
        ['第一句。', '第二句？'],
    )
    stopVoice()
})

test('voice disabled at send time neither records segments nor calls TTS', async () => {
    resetState({ voiceEnabled: false })
    let ttsCallCount = 0
    makeAudioFactory()
    API.tts = async () => {
        ttsCallCount++
        return { audio: 'AAAA', format: 'mp3' }
    }

    API.chatStream = (message, callbacks) => {
        setTimeout(() => {
            callbacks.onChunk('你好。')
            callbacks.onDone('你好。')
        }, 0)
        return { abort() {} }
    }

    send('不用语音', 'voice-off')
    await flush()
    await wait(20)

    const aiMsg = chat.messages.find((message) => message.role === 'ai')
    assert.equal(aiMsg.content, '你好。')
    assert.equal(aiMsg.hasVoice, undefined)
    assert.equal(aiMsg.speechSegments, undefined)
    assert.equal(ttsCallCount, 0)
})

test('stopping generation aborts the stream, removes the turn, and recalls backend message', async () => {
    resetState()
    let abortCalled = false
    let recallCalls = 0
    stubTts([])

    API.chatStream = (message, callbacks) => {
        setTimeout(() => callbacks.onChunk('说到一半。'), 0)
        return {
            abort() {
                abortCalled = true
            },
        }
    }
    API.recallLastMessage = async () => {
        recallCalls++
        return true
    }

    send('先停下', 'stop-generation')
    await flush()
    await wait(10)
    assert.equal(chat.chatActive, true)

    stopGeneration()
    await flush()

    assert.equal(abortCalled, true)
    assert.equal(chat.chatActive, false)
    assert.equal(chat.isProcessing, false)
    assert.equal(
        chat.messages.some((message) => message.role === 'user'),
        false,
    )
    assert.equal(
        chat.messages.some((message) => message.role === 'ai'),
        false,
    )
    assert.equal(recallCalls, 1)
})
