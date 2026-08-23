<script setup>
/** 尺寸字段：文本输入 + 预设下拉回填 */
import FieldShell from './FieldShell.vue'

defineProps({
    label: { type: String, required: true },
    modelValue: { type: String, default: '' },
    presets: { type: Array, default: () => [] },
    restartRequired: { type: Boolean, default: false },
    help: { type: String, default: '' },
})

const emit = defineEmits(['update:modelValue'])

/** 预设下拉选中后回填输入框并复位 */
function onSelectChange(e) {
    const value = e.target.value
    if (value) emit('update:modelValue', value)
    e.target.value = ''
}
</script>

<template>
    <FieldShell :label="label" :restart-required="restartRequired" :help="help">
        <div class="settings-model-row">
            <input
                class="settings-input settings-model-input"
                type="text"
                :value="modelValue"
                placeholder="如 1024x1024，或手动输入自定义尺寸"
                @input="emit('update:modelValue', $event.target.value)"
            />
            <!-- 预设下拉：选中后回填输入框 -->
            <select class="settings-input settings-select" style="width: auto; flex-shrink: 0" @change="onSelectChange">
                <option value="">预设...</option>
                <option v-for="p in presets" :key="p" :value="p">{{ p }}</option>
            </select>
        </div>
    </FieldShell>
</template>
