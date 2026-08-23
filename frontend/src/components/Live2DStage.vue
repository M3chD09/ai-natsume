<script setup>
/**
 * Live2D 舞台：容器/画布 ID 与原 index.html 完全一致，
 * live2d.js 零改动（configure 已在 main.js 中完成）。
 */
import { onMounted } from 'vue'
import { Live2DRenderer } from '../../js/live2d.js'
import EmoteBar from './EmoteBar.vue'

onMounted(() => Live2DRenderer.init())
</script>

<template>
    <div id="live2d-container">
        <canvas id="live2d-canvas"></canvas>
        <div id="live2d-label">四季夏目</div>
        <EmoteBar />
    </div>
</template>
