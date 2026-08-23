<script setup>
/** 数字输入字段 */
import FieldShell from './FieldShell.vue'

const props = defineProps({
    label: { type: String, required: true },
    modelValue: { type: [Number, String], default: '' },
    min: { type: Number, default: undefined },
    max: { type: Number, default: undefined },
    step: { type: [Number, String], default: undefined },
    restartRequired: { type: Boolean, default: false },
    help: { type: String, default: '' },
})

const emit = defineEmits(['update:modelValue'])

/**
 * 手输过程中只透传合法数字、不做 min/max 钳制：
 * 逐位键入时中间值必然越界（如输 2048 的 "2" < min），当场钳制会不断
 * 重写输入框导致手输不可用。清空/非法输入暂不回写，留给 blur 统一处理。
 */
function onInput(e) {
    const num = parseFloat(e.target.value)
    if (!Number.isNaN(num)) emit('update:modelValue', num)
}

/** 失焦时统一收口：空/非法回退原值，越界钳制到 min/max */
function onBlur(e) {
    const raw = e.target.value.trim()
    let num = parseFloat(raw)
    if (raw === '' || Number.isNaN(num)) {
        num = typeof props.modelValue === 'number' ? props.modelValue : parseFloat(props.modelValue)
        if (Number.isNaN(num)) num = props.min ?? 0
    }
    num = Math.min(props.max ?? Infinity, Math.max(props.min ?? -Infinity, num))
    e.target.value = String(num)
    emit('update:modelValue', num)
}
</script>

<template>
    <FieldShell :label="label" :restart-required="restartRequired" :help="help">
        <input
            class="settings-input"
            type="number"
            :value="modelValue"
            :min="min"
            :max="max"
            :step="step"
            @input="onInput"
            @blur="onBlur"
        />
    </FieldShell>
</template>
