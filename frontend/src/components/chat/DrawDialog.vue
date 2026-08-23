<script setup>
/** 画图对话框：场景选择 + 自定义描述（绝对定位于输入区上方） */
import { nextTick, ref, watch } from 'vue'
import { chat, closeDrawDialog, sendDrawRequest } from '../../stores/chat.js'

const promptEl = ref(null)

// 打开时聚焦描述输入框
watch(
    () => chat.drawVisible,
    async (visible) => {
        if (visible) await nextTick(() => promptEl.value?.focus())
    },
)
</script>

<template>
    <div id="draw-dialog" class="draw-dialog" :class="{ hidden: !chat.drawVisible }" @click.self="closeDrawDialog()">
        <div class="draw-dialog-content">
            <div class="draw-dialog-header">
                <span>📸 想让夏目拍什么样的照片？</span>
                <button class="draw-dialog-close" @click="closeDrawDialog()">&times;</button>
            </div>
            <div class="draw-dialog-body">
                <div id="draw-scene-buttons" class="draw-scene-buttons">
                    <button
                        v-for="scene in chat.drawScenes"
                        :key="scene.id"
                        class="draw-scene-btn"
                        :class="{ selected: chat.drawSelectedScene?.id === scene.id }"
                        :title="scene.description"
                        @click="chat.drawSelectedScene = scene"
                    >
                        {{ scene.label }}
                    </button>
                </div>
                <textarea
                    id="draw-prompt"
                    ref="promptEl"
                    v-model="chat.drawPrompt"
                    rows="2"
                    placeholder="可选：描述你想要的画面..."
                    maxlength="500"
                    @keydown.enter.exact.prevent="sendDrawRequest()"
                ></textarea>
                <div class="draw-dialog-actions">
                    <button id="btn-draw-send" class="btn-primary" @click="sendDrawRequest()">📸 拍照</button>
                </div>
            </div>
        </div>
    </div>
</template>
