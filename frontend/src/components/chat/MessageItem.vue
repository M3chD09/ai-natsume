<script setup>
/** 单条消息：气泡 / 图片 / 错误行+重试 / 语音按钮 */
import { API } from '../../../js/api.js'
import { retryFailed, stopVoice, replayTTS, openImageViewer } from '../../stores/chat.js'

const props = defineProps({
    msg: { type: Object, required: true },
})

function imageUrl(msg) {
    return API.imageUrl(msg.imagePath)
}

function onImageClick(e) {
    openImageViewer(e.target.src)
}

/** 点击语音按钮：播放中 → 停止；否则重播 */
async function onVoiceClick() {
    if (props.msg.voicePlaying) {
        stopVoice()
        return
    }
    await replayTTS(props.msg)
}
</script>

<template>
    <!-- 用户消息 -->
    <div v-if="msg.role === 'user'" class="message user">
        <div class="msg-content">{{ msg.content }}</div>
    </div>

    <!-- AI 消息 -->
    <div v-else-if="msg.role === 'ai'" class="message ai" :class="{ typing: msg.typing }">
        <div class="msg-sender">🌸 夏目</div>
        <div class="msg-content">
            {{ msg.content }}
            <div v-if="msg.imagePending" class="image-pending">📸 夏目正在拍照...</div>
            <img v-if="msg.imagePath" class="msg-image" :src="imageUrl(msg)" alt="聊天图片" @click="onImageClick" />
            <!-- 画图失败：错误行内联在气泡中（onImageError 同步清掉 imagePending） -->
            <div v-if="msg.imageError" class="message error">⚠️ {{ msg.imageError }}</div>
        </div>
        <div v-if="msg.error" class="chat-error">
            ⚠️ {{ msg.error }}
            <button
                v-if="msg.retryable"
                class="btn-retry"
                @click="retryFailed(msg.retryUserMsgId, msg.id, msg.retryText, msg.requestId)"
            >
                重试
            </button>
        </div>
        <button
            v-if="(msg.hasVoice && !msg.typing) || msg.voicePlaying"
            class="msg-voice-btn"
            :class="{ playing: msg.voicePlaying }"
            @click="onVoiceClick"
        >
            {{ msg.voicePlaying ? '⏹ 停止' : '🔊 播放' }}
        </button>
    </div>

    <!-- 系统消息 -->
    <div v-else-if="msg.role === 'system'" class="message system">
        <div class="msg-content">{{ msg.content }}</div>
    </div>

    <!-- 错误消息（独立） -->
    <div v-else-if="msg.role === 'error'" class="message error">
        <div class="msg-content">{{ msg.content }}</div>
    </div>
</template>
