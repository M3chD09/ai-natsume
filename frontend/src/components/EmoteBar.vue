<script setup>
/** 快捷表情按钮（由 /api/expressions 驱动，新增表情无需改模板） */
import { Live2DRenderer } from '../../js/live2d.js'

// 与 main.js 注入 Live2DRenderer 的 expressions 保持同源
const exprs = Live2DRenderer.config.expressions || []

/**
 * 取 label 的首个 emoji 字符（如 "💕 爱心眼" → "💕"）。
 * 用 code point 而非 charAt(0)：补充平面 emoji（>U+FFFF）在 UTF-16 中占两个码元，
 * charAt(0) 会返回半个代理对导致乱码。
 */
function firstEmoji(label) {
    const text = String(label || '').trim()
    const cp = text.codePointAt(0)
    return cp !== undefined ? String.fromCodePoint(cp) : ''
}
</script>

<template>
    <div id="emote-bar">
        <button class="emote-btn" title="恢复默认表情" @click="Live2DRenderer.setExpression('default')">😐</button>
        <button
            v-for="e in exprs"
            :key="e.id"
            class="emote-btn"
            :title="e.label || e.id"
            @click="Live2DRenderer.setExpression(e.id)"
        >
            {{ firstEmoji(e.label) || e.id }}
        </button>
    </div>
</template>
