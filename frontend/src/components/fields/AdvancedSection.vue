<script setup>
/** 高级选项折叠区：默认收起，展开后显示插槽内容（高级设置统一收口） */
import { ref } from 'vue'

const props = defineProps({
    label: { type: String, default: '高级选项' },
})

const open = ref(false)

function toggle() {
    open.value = !open.value
}

// 供父组件条件渲染时保持展开状态（同一字段区块内不会重建，无需 expose）
defineExpose({ open })
</script>

<template>
    <div class="advanced-section">
        <button type="button" class="advanced-toggle" :class="{ open }" @click="toggle">
            <span class="advanced-toggle-arrow">{{ open ? '▾' : '▸' }}</span>
            {{ label }}
        </button>
        <div v-show="open" class="advanced-body">
            <slot />
        </div>
    </div>
</template>
