<script setup>
/** 输入区：画图按钮 + 自适应高度输入框 + Enter 发送 */
import { ref } from 'vue'
import { chat, send, openDrawDialog } from '../../stores/chat.js'

const inputEl = ref(null)

function autoResize() {
    const el = inputEl.value
    el.style.height = 'auto'
    el.style.height = Math.min(el.scrollHeight, 120) + 'px'
}

function onKeydown(e) {
    // Enter 发送，Shift+Enter 换行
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
            <button id="btn-send" :disabled="chat.isProcessing" @click="doSend">发送</button>
        </div>
    </div>
</template>
