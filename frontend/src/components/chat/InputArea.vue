<script setup>
/** 输入区：画图按钮 + 自适应高度输入框 + Enter 发送 / 停止生成 */
import { ref } from 'vue'
import { chat, send, stopGeneration, openDrawDialog } from '../../stores/chat.js'

const inputEl = ref(null)

function autoResize() {
    const el = inputEl.value
    el.style.height = 'auto'
    el.style.height = Math.min(el.scrollHeight, 120) + 'px'
}

function onKeydown(e) {
    // Enter 发送，Shift+Enter 换行（处理中 send() 内部有守卫，无需额外判断）
    if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault()
        doSend()
    }
}

function doSend() {
    const text = inputEl.value.value
    send(text)
}
</script>

<template>
    <div id="input-area">
        <div id="input-toolbar">
            <button title="让夏目拍照" @click="openDrawDialog()">📸</button>
        </div>

        <!-- 画图对话框（绝对定位于输入区上方） -->
        <slot />

        <div id="input-row">
            <textarea
                id="message-input"
                ref="inputEl"
                rows="1"
                maxlength="4000"
                placeholder="输入消息... (Enter 发送, Shift+Enter 换行)"
                @input="autoResize"
                @keydown="onKeydown"
            ></textarea>
            <!-- ⏹ 仅在聊天流进行中显示：绘图（isProcessing）期间 streamingTurn 为空，
                 点撤回会误触发 recallLastMessage 删掉上一轮已入库的用户消息 -->
            <button v-if="!chat.chatActive" id="btn-send" @click="doSend">发送</button>
            <button v-else id="btn-send" class="stopping" title="停止生成并撤回本轮消息" @click="stopGeneration()">
                ⏹ 撤回
            </button>
        </div>
    </div>
</template>
