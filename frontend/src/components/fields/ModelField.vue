<script setup>
/**
 * 模型名称字段：手动输入 / 拉取模型列表（状态机）
 * phase: 'input'（手输）→ 'loading' → 'select'（多模型下拉）| 'single'（唯一模型只读）| 失败回 'input'
 */
import { ref } from 'vue'
import { API } from '../../../js/api.js'
import { showToast } from '../../../js/toast.js'
import FieldShell from './FieldShell.vue'

const props = defineProps({
    label: { type: String, required: true },
    modelValue: { type: String, default: '' },
    // 同一表单中 API Key / 接口地址字段的 v-model 绑定值（拉取时读取）
    apiKey: { type: String, default: '' },
    baseUrl: { type: String, default: '' },
    // 后端配置节名（如 'llm' / 'image'），用于从正确配置节恢复 Key
    section: { type: String, required: true },
    restartRequired: { type: Boolean, default: false },
    help: { type: String, default: '' },
    placeholder: { type: String, default: '点击右侧按钮拉取模型列表' },
})

const emit = defineEmits(['update:modelValue'])

const phase = ref('input')
const models = ref([])
const statusText = ref('')
const statusType = ref('') // '' | 'loading' | 'success' | 'error'

async function fetchModels() {
    if (!props.baseUrl || !props.apiKey) {
        statusText.value = ''
        statusType.value = ''
        showToast('⚠️ 请先填写 API 地址和 Key')
        return
    }

    phase.value = 'loading'
    statusText.value = '正在拉取模型列表...'
    statusType.value = 'loading'

    try {
        const result = await API.listModels(props.baseUrl, props.apiKey, props.section)

        if (result.models && result.models.length > 0) {
            if (result.models.length === 1) {
                // 只有一个模型 → 自动填入
                emit('update:modelValue', result.models[0])
                statusText.value = `✅ 已自动选择: ${result.models[0]}`
                statusType.value = 'success'
                phase.value = 'single'
            } else {
                models.value = result.models
                statusText.value = `✅ 找到 ${result.models.length} 个模型`
                statusType.value = 'success'
                phase.value = 'select'
            }
        } else {
            // 拉取失败或空列表 → 恢复手动输入
            statusText.value = result.error || '未找到模型'
            statusType.value = 'error'
            phase.value = 'input'
        }
    } catch (e) {
        statusText.value = '拉取失败: ' + e.message
        statusType.value = 'error'
        phase.value = 'input'
    }
}

/** 下拉选择变化：__manual__ → 切回手动输入 */
function onSelectChange(e) {
    const v = e.target.value
    if (v === '__manual__') {
        emit('update:modelValue', '')
        statusText.value = '✏️ 已切换到手动输入模式'
        statusType.value = ''
        phase.value = 'input'
    } else {
        emit('update:modelValue', v)
    }
}
</script>

<template>
    <FieldShell :label="label" :restart-required="restartRequired" :help="help">
        <div class="settings-model-row">
            <span class="settings-model-wrap">
                <!-- 手动输入 -->
                <input
                    v-if="phase === 'input'"
                    class="settings-input settings-model-input"
                    type="text"
                    :value="modelValue"
                    :placeholder="placeholder"
                    @input="emit('update:modelValue', $event.target.value)"
                />
                <!-- 拉取中 -->
                <input
                    v-else-if="phase === 'loading'"
                    class="settings-input settings-model-input"
                    type="text"
                    :value="modelValue"
                    placeholder="正在拉取..."
                    disabled
                />
                <!-- 唯一模型：只读展示 -->
                <input
                    v-else-if="phase === 'single'"
                    class="settings-input settings-model-input"
                    type="text"
                    :value="modelValue"
                    readonly
                />
                <!-- 多模型：下拉选择 + 手动输入选项 -->
                <select v-else-if="phase === 'select'" class="settings-input settings-select" @change="onSelectChange">
                    <option value="" disabled :selected="!modelValue">
                        -- 选择模型 (共 {{ models.length }} 个) --
                    </option>
                    <option v-for="m in models" :key="m" :value="m" :selected="m === modelValue">{{ m }}</option>
                    <option value="__manual__">✏️ 手动输入...</option>
                </select>
            </span>

            <button
                type="button"
                class="settings-fetch-btn"
                title="从 API 地址拉取可用模型列表"
                :disabled="phase === 'loading'"
                @click="fetchModels"
            >
                {{ phase === 'loading' ? '⏳ 拉取中...' : '🔄 拉取' }}
            </button>
        </div>
        <div v-if="statusText" class="settings-model-status" :class="statusType">{{ statusText }}</div>
    </FieldShell>
</template>
