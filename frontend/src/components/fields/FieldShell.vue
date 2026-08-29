<script setup>
/** 设置字段公共外壳：label + 需重启徽章 + help 提示 */
defineProps({
    label: { type: String, required: true },
    restartRequired: { type: Boolean, default: false },
    help: { type: String, default: '' },
})
</script>

<template>
    <div class="settings-field">
        <label class="settings-label">
            {{ label }}
            <span v-if="restartRequired" class="settings-restart-badge" title="重启应用后生效">需重启</span>
        </label>
        <slot />
        <div v-if="help" class="settings-help">{{ help }}</div>
    </div>
</template>
