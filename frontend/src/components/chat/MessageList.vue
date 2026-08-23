<script setup>
/** 消息列表：v-for 渲染 + 智能滚动（距底 >100px 不跟随） */
import { nextTick, ref, watch } from 'vue'
import { chat } from '../../stores/chat.js'
import MessageItem from './MessageItem.vue'

const listEl = ref(null)

/** 滚动到消息底部（仅当用户接近底部时跟随，避免上翻历史被新内容拽回） */
function scrollToBottom() {
    const el = listEl.value
    if (!el) return
    if (el.scrollHeight - el.scrollTop - el.clientHeight > 100) return
    nextTick(() => {
        el.scrollTop = el.scrollHeight
    })
}

// 流式期间每个 chunk 都会触发本 watch；用 rAF 合并到每帧至多一次滚动，
// 避免逐 chunk 读取 scrollHeight 造成强制布局回流
let scrollScheduled = false

/** 强制滚动到底部（加载历史 / 发送新消息时使用） */
function forceScrollToBottom() {
    nextTick(() => {
        if (listEl.value) listEl.value.scrollTop = listEl.value.scrollHeight
    })
}

// 流式输出时跟随滚动（监听最后一条消息的内容与图片状态变化，
// image_pending / image / image_error 出现时同样滚动）
watch(
    () => {
        const m = chat.messages.at(-1)
        return m ? `${m.content}|${m.imagePending}|${m.imagePath}|${m.imageError}` : ''
    },
    () => {
        if (scrollScheduled) return
        scrollScheduled = true
        requestAnimationFrame(() => {
            scrollScheduled = false
            scrollToBottom()
        })
    },
)

// 消息数量变化（发送/加载历史/清空）→ 强制到底
watch(
    () => chat.messages.length,
    () => forceScrollToBottom(),
)
</script>

<template>
    <div id="message-list" ref="listEl">
        <MessageItem v-for="msg in chat.messages" :key="msg.id" :msg="msg" />
    </div>
</template>
