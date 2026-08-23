<script setup>
/** 文本输入字段（sensitive 时为密码框 + 👁 显示/隐藏切换） */
import { ref } from 'vue'
import FieldShell from './FieldShell.vue'

const props = defineProps({
    label: { type: String, required: true },
    modelValue: { type: String, default: '' },
    restartRequired: { type: Boolean, default: false },
    help: { type: String, default: '' },
    placeholder: { type: String, default: '' },
    sensitive: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue'])

const showPw = ref(false)

function onInput(e) {
    emit('update:modelValue', e.target.value)
}
</script>

<template>
    <FieldShell :label="label" :restart-required="restartRequired" :help="help">
        <input
            class="settings-input"
            :type="sensitive && !showPw ? 'password' : 'text'"
            :value="modelValue"
            :placeholder="placeholder"
            @input="onInput"
        />
        <button v-if="sensitive" type="button" class="settings-toggle-pw" title="显示/隐藏" @click="showPw = !showPw">
            👁
        </button>
    </FieldShell>
</template>
