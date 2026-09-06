import test from 'node:test'
import assert from 'node:assert/strict'

import { createSpeechCoordinator } from '../src/utils/speechSession.js'

const flush = () => new Promise((resolve) => setTimeout(resolve, 0))

function deferred() {
    let resolve
    const promise = new Promise((res) => {
        resolve = res
    })
    return { promise, resolve }
}

/** 默认依赖会记录调用并立即成功；传入 synthesize/play 可按段覆盖返回值 */
function makeCoordinator({ synthesize, play } = {}) {
    const deps = {
        synthCalls: [],
        playCalls: [],
        playing: [],
        failures: [],
        synthesize: async (text, emotion) => {
            deps.synthCalls.push([text, emotion])
            if (synthesize) return synthesize(text, emotion)
            return `url:${deps.synthCalls.length}`
        },
        play: async (url, msg) => {
            deps.playCalls.push([url, msg.id])
            if (play) return play(url, msg)
        },
        onPlayingChange: (msg, playing) => deps.playing.push(playing),
        onFirstFailure: (text) => deps.failures.push(text),
    }
    return { coordinator: createSpeechCoordinator(deps), deps }
}

test('feeds streamed text and plays sentence segments in order', async () => {
    const { coordinator, deps } = makeCoordinator()
    const msg = { id: 1 }
    const session = coordinator.startSession(msg, { recordSegments: true })

    coordinator.feed(session, '你好。今天天气真不错。')
    await flush()

    assert.equal(msg.hasVoice, true)
    assert.deepEqual(
        msg.speechSegments.map((s) => s.text),
        ['你好。', '今天天气真不错。'],
    )
    assert.deepEqual(
        deps.playCalls.map((c) => c[0]),
        ['url:1', 'url:2'],
    )
    assert.equal(session.buffer, '')
    assert.equal(session.textSeen, '你好。今天天气真不错。')
    assert.deepEqual(deps.playing, [true, false])
})

test('finish only feeds the delta when done text extends streamed text', async () => {
    const { coordinator, deps } = makeCoordinator()
    const msg = { id: 1 }
    const session = coordinator.startSession(msg, { recordSegments: true })

    coordinator.feed(session, '第一句。')
    coordinator.finish(session, '第一句。第二句。', 'happy')
    await flush()

    assert.deepEqual(
        msg.speechSegments.map((s) => s.text),
        ['第一句。', '第二句。'],
    )
    assert.deepEqual(
        msg.speechSegments.map((s) => s.emotion),
        ['', 'happy'],
    )
    assert.deepEqual(
        deps.synthCalls.map((c) => c[1]),
        ['', 'happy'],
    )
    assert.equal(session.finished, true)
})

test('finish with mismatched done text flushes the tail exactly once', async () => {
    const { coordinator, deps } = makeCoordinator()
    const msg = { id: 1 }
    const session = coordinator.startSession(msg, { recordSegments: true })

    coordinator.feed(session, '你好。nice ')
    coordinator.finish(session, '你好。 totally different', 'calm')
    await flush()

    assert.deepEqual(
        msg.speechSegments.map((s) => s.text),
        ['你好。', 'nice'],
    )
    assert.equal(deps.synthCalls.filter((c) => c[0].includes('nice')).length, 1)
    assert.equal(session.finished, true)
})

test('finish still flushes the tail when done text matches streamed text', async () => {
    const { coordinator, deps } = makeCoordinator()
    const msg = { id: 1 }
    const session = coordinator.startSession(msg, { recordSegments: true })

    coordinator.feed(session, '你好。tail')
    coordinator.finish(session, '你好。tail')
    await flush()

    assert.deepEqual(
        deps.synthCalls.map((c) => c[0]),
        ['你好。', 'tail'],
    )
    assert.equal(session.finished, true)
})

test('finish handles a reply that was never streamed', async () => {
    const { coordinator, deps } = makeCoordinator()
    const session = coordinator.startSession({ id: 1 })

    coordinator.finish(session, '整段回复。', 'calm')
    await flush()

    assert.deepEqual(deps.synthCalls, [['整段回复。', 'calm']])
    assert.equal(session.textSeen, '整段回复。')
    assert.equal(session.finished, true)
})

test('decimals split across chunks stay in one segment until finish', async () => {
    const { coordinator, deps } = makeCoordinator()
    const session = coordinator.startSession({ id: 1 })

    coordinator.feed(session, 'The value is 3.')
    coordinator.feed(session, '14 more words')
    coordinator.finish(session, 'The value is 3.14 more words')
    await flush()

    assert.deepEqual(
        deps.synthCalls.map((c) => c[0]),
        ['The value is 3.14 more words'],
    )
})

test('finish is idempotent after the first call', async () => {
    const { coordinator, deps } = makeCoordinator()
    const msg = { id: 1 }
    const session = coordinator.startSession(msg, { recordSegments: true })

    coordinator.feed(session, '第一句。')
    coordinator.finish(session, '第一句。第二句。')
    coordinator.finish(session, '第一句。第二句。第三句。')
    await flush()

    assert.deepEqual(
        msg.speechSegments.map((s) => s.text),
        ['第一句。', '第二句。'],
    )
    assert.equal(deps.synthCalls.length, 2)
})

test('inactive sessions keep recording but stop synthesizing', async () => {
    const { coordinator, deps } = makeCoordinator()
    const msgA = { id: 1 }
    const sessionA = coordinator.startSession(msgA, { recordSegments: true })

    coordinator.startSession({ id: 2 })
    coordinator.feed(sessionA, '后续')
    coordinator.finish(sessionA, '后续尾巴', 'happy')

    assert.deepEqual(deps.synthCalls, [])
    // 失效后的 textSeen 仍要前进，供 done 按增量补齐，而不是全文重播。
    assert.equal(sessionA.textSeen, '后续尾巴')
    assert.deepEqual(msgA.speechSegments, [{ text: '后续尾巴', emotion: 'happy' }])
})

test('finish records the unstreamed done tail after session replacement', () => {
    const { coordinator, deps } = makeCoordinator()
    const msgA = { id: 1 }
    const sessionA = coordinator.startSession(msgA, { recordSegments: true })

    coordinator.feed(sessionA, '第一句。')
    coordinator.startSession({ id: 2 })
    coordinator.finish(sessionA, '第一句。第二句。', 'happy')

    // 第一句可能在会话被抢走前已进入预取；只保证未流出的尾段不再合成。
    assert.deepEqual(
        deps.synthCalls.map((call) => call[0]),
        ['第一句。'],
    )
    assert.deepEqual(
        msgA.speechSegments.map((segment) => segment.text),
        ['第一句。', '第二句。'],
    )
    assert.deepEqual(
        msgA.speechSegments.map((segment) => segment.emotion),
        ['', 'happy'],
    )
})

test('failed segments are skipped and the failure notice shows once', async () => {
    const { coordinator, deps } = makeCoordinator({
        synthesize: async (text) => (text.includes('第一') ? null : `url:${text}`),
    })
    const msg = { id: 1 }
    const session = coordinator.startSession(msg)

    coordinator.feed(session, '第一句。第二句。第三句。')
    await flush()

    assert.equal(deps.failures.length, 1)
    assert.deepEqual(
        deps.playCalls.map((c) => c[0]),
        ['url:第二句。', 'url:第三句。'],
    )
    assert.deepEqual(deps.playing, [true, false])
})

test('rejected synthesis requests are treated as failures, not crashes', async () => {
    const { coordinator, deps } = makeCoordinator({
        synthesize: async (text) => {
            if (text.includes('第一')) throw new Error('network down')
            return `url:${text}`
        },
    })
    const msg = { id: 1 }
    const session = coordinator.startSession(msg)

    coordinator.feed(session, '第一句。第二句。')
    await flush()

    assert.equal(deps.failures.length, 1)
    assert.deepEqual(
        deps.playCalls.map((c) => c[0]),
        ['url:第二句。'],
    )
    assert.deepEqual(deps.playing, [true, false])
})

test('prefetch keeps at most two queued syntheses in flight', async () => {
    const { coordinator, deps } = makeCoordinator()
    const session = coordinator.startSession({ id: 1 })

    coordinator.feed(session, '一。二。三。四。五。')
    assert.equal(deps.synthCalls.length, 3)

    await flush()
    assert.equal(deps.synthCalls.length, 5)
    assert.deepEqual(deps.playing, [true, false])
})

test('setEmotion updates queued items that have not started synthesis', async () => {
    const { coordinator, deps } = makeCoordinator()
    const session = coordinator.startSession({ id: 1 })

    coordinator.feed(session, '一。二。三。四。')
    coordinator.setEmotion(session, 'happy')
    await flush()

    assert.deepEqual(deps.synthCalls[0], ['一。', ''])
    assert.deepEqual(deps.synthCalls[3], ['四。', 'happy'])
})

test('invalidating the session mid-play stops the queue without playing', async () => {
    const gate = deferred()
    const { coordinator, deps } = makeCoordinator({
        synthesize: async (text) => (text === '第一句。' ? gate.promise : `url:${text}`),
    })
    const session = coordinator.startSession({ id: 1 })

    coordinator.feed(session, '第一句。第二句。')
    coordinator.invalidate()
    gate.resolve('url:late')
    await flush()

    assert.deepEqual(deps.playCalls, [])
    assert.deepEqual(deps.playing, [true])
})

test('replay reuses recorded segments with their emotions', async () => {
    const { coordinator, deps } = makeCoordinator()
    const msg = {
        id: 1,
        content: '历史内容',
        speechSegments: [
            { text: '第一句。', emotion: 'a' },
            { text: '第二句。', emotion: 'b' },
        ],
    }

    coordinator.replay(msg)
    await flush()

    assert.deepEqual(deps.synthCalls, [
        ['第一句。', 'a'],
        ['第二句。', 'b'],
    ])
    assert.deepEqual(deps.playing, [true, true, false])
})

test('replay of history re-splits the content by sentence', async () => {
    const { coordinator, deps } = makeCoordinator()
    const msg = { id: 1, content: '你好。接着说？' }

    coordinator.replay(msg)
    await flush()

    assert.deepEqual(
        deps.synthCalls.map((c) => c[0]),
        ['你好。', '接着说？'],
    )
    assert.deepEqual(deps.playing, [true, true, false])
})

test('cancel only invalidates the current session', () => {
    const { coordinator } = makeCoordinator()
    const sessionA = coordinator.startSession({ id: 1 })
    const sessionB = coordinator.startSession({ id: 2 })

    coordinator.cancel(sessionA)
    assert.equal(coordinator.isActive(sessionB.token), true)

    coordinator.cancel(sessionB)
    assert.equal(coordinator.isActive(sessionB.token), false)
})

test('empty feed without force is a no-op', () => {
    const { coordinator, deps } = makeCoordinator()
    const session = coordinator.startSession({ id: 1 })

    coordinator.feed(session, '')

    assert.equal(session.textSeen, '')
    assert.equal(deps.synthCalls.length, 0)
})
