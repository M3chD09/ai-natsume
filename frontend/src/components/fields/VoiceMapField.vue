<script setup>
/** 情绪语音映射字段：emotion → voice 行编辑（增删行） */
import { onMounted, ref, watch } from 'vue'
import { API } from '../../../js/api.js'
import FieldShell from './FieldShell.vue'

const props = defineProps({
    label: { type: String, required: true },
    modelValue: { type: Object, default: () => ({}) },
    help: { type: String, default: '' },
})

const emit = defineEmits(['update:modelValue'])

// 表情列表（单一数据源 /api/expressions）
const emotions = ref([])

// 行数组 [{ _key, emotion, voice }]，保存时折叠回对象。
// _key：行内稳定标识（v-for key），删中间行时避免索引 key 导致的 DOM 错位复用
let _rowKey = 0
function makeRow(emotion = '', voice = '') {
    return { _key: ++_rowKey, emotion, voice }
}
const rows = ref([])

onMounted(async () => {
    const exprs = await API.getExpressions()
    emotions.value = ['default', ...exprs.map((e) => e.id)]
    syncFromValue()
})

// 外部 modelValue 变化（打开面板重新加载）→ 重建行；
// emitValue 触发的自身变化跳过（防编辑中被重建）
let _emitting = false
watch(
    () => props.modelValue,
    (v) => {
        if (_emitting) {
            _emitting = false
            return
        }
        syncFromValue()
    },
)

function syncFromValue() {
    const entries = Object.entries(props.modelValue || {}).filter(([, v]) => v)
    rows.value = entries.length ? entries.map(([emotion, voice]) => makeRow(emotion, voice)) : [makeRow()]
}

function addRow() {
    rows.value.push(makeRow())
}

function removeRow(i) {
    rows.value.splice(i, 1)
    if (rows.value.length === 0) rows.value.push(makeRow())
    emitValue()
}

/** 行数组 → 对象（跳过未选情绪的行）并上抛 */
function emitValue() {
    const vm = {}
    for (const row of rows.value) {
        if (row.emotion) vm[row.emotion] = row.voice || ''
    }
    _emitting = true
    emit('update:modelValue', vm)
}
</script>

<template>
    <FieldShell :label="label" :help="help || '配置不同情绪对应的语音角色（voice），留空则使用默认语音'">
        <div class="voice-map-entries">
            <div v-for="row in rows" :key="row._key" class="voice-map-row">
                <select v-model="row.emotion" class="settings-input settings-select" @change="emitValue()">
                    <option value="">-- 选择情绪 --</option>
                    <option v-for="e in emotions" :key="e" :value="e">{{ e }}</option>
                </select>
                <span class="voice-map-arrow">→</span>
                <input
                    v-model="row.voice"
                    class="settings-input"
                    type="text"
                    placeholder="voice name"
                    @input="emitValue()"
                />
                <button type="button" class="settings-voice-del-btn" title="删除此映射" @click="removeRow(i)">✕</button>
            </div>
        </div>
        <button type="button" class="settings-voice-add-btn" @click="addRow()">➕ 添加映射</button>
    </FieldShell>
</template>
