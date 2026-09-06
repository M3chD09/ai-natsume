import test from 'node:test'
import assert from 'node:assert/strict'

import { takeSpeechSegment } from '../src/utils/speechText.js'

test('splits at CJK sentence punctuation', () => {
    assert.equal(takeSpeechSegment('你回来啦！我好想你。'), '你回来啦！')
    assert.equal(takeSpeechSegment('我好想你。接下来呢？'), '我好想你。')
})

test('splits at English terminal punctuation and groups repeated punctuation', () => {
    assert.equal(takeSpeechSegment('Really? Yes!'), 'Really?')
    assert.equal(takeSpeechSegment('Wow!! Next one.'), 'Wow!!')
})

test('does not split decimal numbers', () => {
    assert.equal(takeSpeechSegment('The value is 3.14 more'), null)
    assert.equal(takeSpeechSegment('The value is 3.14 more', true), 'The value is 3.14 more')
})

test('does not split a decimal at the end of a streamed chunk', () => {
    assert.equal(takeSpeechSegment('The value is 3.'), null)
    assert.equal(takeSpeechSegment('The value is 3.', true), 'The value is 3.')
})

test('groups English ellipsis dots as one segment', () => {
    assert.equal(takeSpeechSegment('Wow... Next one.'), 'Wow...')
})

test('uses newline as a boundary and force flushes remaining text', () => {
    assert.equal(takeSpeechSegment('first line\nsecond line'), 'first line\n')
    assert.equal(takeSpeechSegment('still speaking'), null)
    assert.equal(takeSpeechSegment('still speaking', true), 'still speaking')
})

test('continues taking segments after an earlier boundary', () => {
    let text = '第一句。第二句？第三句'
    const first = takeSpeechSegment(text)
    text = text.slice(first.length)
    const second = takeSpeechSegment(text)
    text = text.slice(second.length)

    assert.equal(first, '第一句。')
    assert.equal(second, '第二句？')
    assert.equal(takeSpeechSegment(text), null)
    assert.equal(takeSpeechSegment(text, true), '第三句')
})
