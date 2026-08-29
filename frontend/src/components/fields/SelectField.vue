<script setup>
/** 下拉选择字段；hideWhenSingle：仅一个选项时隐藏整行（无可选则不展示） */
import FieldShell from './FieldShell.vue'

defineProps({
    label: { type: String, required: true },
    modelValue: { type: String, default: '' },
    options: { type: Array, required: true },
    hideWhenSingle: { type: Boolean, default: false },
    restartRequired: { type: Boolean, default: false },
    help: { type: String, default: '' },
})

const emit = defineEmits(['update:modelValue'])
</script>

<template>
    <FieldShell
        v-if="!hideWhenSingle || options.length > 1"
        :label="label"
        :restart-required="restartRequired"
        :help="help"
    >
        <select
            class="settings-input settings-select"
            :value="modelValue"
            @change="emit('update:modelValue', $event.target.value)"
        >
            <option v-for="opt in options" :key="opt" :value="opt">{{ opt }}</option>
        </select>
    </FieldShell>
</template>
