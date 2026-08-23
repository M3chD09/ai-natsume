<script setup>
/**
 * 复选框字段。
 * 不复用 FieldShell：文字必须与 checkbox 同在一个 <label> 内，
 * 否则点文字无法切换开关。
 */
defineProps({
    label: { type: String, required: true },
    modelValue: { type: Boolean, default: false },
    restartRequired: { type: Boolean, default: false },
    help: { type: String, default: '' },
})

const emit = defineEmits(['update:modelValue'])
</script>

<template>
    <div class="settings-field">
        <label class="settings-checkbox-row">
            <input
                type="checkbox"
                class="settings-checkbox"
                :checked="modelValue"
                @change="emit('update:modelValue', $event.target.checked)"
            />
            {{ label }}
            <span v-if="restartRequired" class="settings-restart-badge">需重启</span>
        </label>
        <div v-if="help" class="settings-help">{{ help }}</div>
    </div>
</template>
