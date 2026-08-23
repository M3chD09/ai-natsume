<script setup>
/** 顶部工具栏：个性 / 设置 / 语音开关 / 清空 / 自动发图 */
import { onMounted, ref } from 'vue'
import { API } from '../../../js/api.js'
import { chat, toggleVoiceEnabled, confirmClearHistory, setAutoImage } from '../../stores/chat.js'
import { openSettings } from '../../stores/settings.js'
import { personalityVisible } from '../../stores/ui.js'

const autoImage = ref(true)

onMounted(async () => {
    // 加载当前自动发图状态
    const res = await API.getAutoImage()
    autoImage.value = res.enabled
})

async function onAutoImageChange(e) {
    // 失败时回滚开关，避免 UI 与真实状态不一致（静默失败要有反馈）
    const wanted = e.target.checked
    const ok = await setAutoImage(wanted)
    if (!ok) autoImage.value = !wanted
}
</script>

<template>
    <div id="toolbar">
        <div class="toolbar-title">🌸 AI 夏目</div>
        <div class="toolbar-actions">
            <button title="个性设定" @click="personalityVisible.value = true">🎭 个性</button>
            <button title="设置" @click="openSettings()">⚙️</button>
            <button title="语音开关" :class="{ active: chat.voiceEnabled }" @click="toggleVoiceEnabled()">🔊</button>
            <button title="清空对话" @click="confirmClearHistory()">🗑️</button>
            <label class="auto-image-toggle" title="AI 自动发图">
                <input v-model="autoImage" type="checkbox" @change="onAutoImageChange" />
                <span>📷</span>
            </label>
        </div>
    </div>
</template>
