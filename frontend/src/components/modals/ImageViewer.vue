<script setup>
/** 图片查看弹窗 */
import { chat, closeImageViewer } from '../../stores/chat.js'
</script>

<template>
    <div id="image-modal" class="modal" :class="{ hidden: !chat.viewerSrc }">
        <div class="modal-backdrop" @click="closeImageViewer()"></div>
        <div class="modal-content image-viewer">
            <button class="modal-close" @click="closeImageViewer()">&times;</button>
            <img :src="chat.viewerSrc" alt="查看图片" />
        </div>
    </div>
</template>
