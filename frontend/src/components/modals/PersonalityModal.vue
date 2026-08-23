<script setup>
/** 系统提示词设定弹窗 */
import { reactive, ref, watch } from 'vue'
import { API } from '../../../js/api.js'
import { addSystemMessage, chat } from '../../stores/chat.js'
import { personalityVisible } from '../../stores/ui.js'

const visible = ref(false)
const modeData = ref(null)
// 打开弹窗时记录当前已保存值，用于判断保存时是否真的发生了变更
const prev = reactive({ mode: null, paren: null, stage: null })

// 表单绑定
const selectedMode = ref('')
const paren = ref(false)
const stage = ref('')

async function load() {
    // 模式选项由后端 /api/system-prompt/mode 动态渲染（单一数据源）
    // 返回形如 { available, labels, mode, paren, stage, paren_options/labels, stage_options/labels }
    modeData.value = await API.getSystemPromptMode()
    const d = modeData.value

    selectedMode.value = d.mode
    paren.value = d.paren === 'on'
    const stageOptions = d.stage_options || []
    stage.value = stageOptions.includes(d.stage) ? d.stage : 'new_lovers'

    prev.mode = d.mode
    prev.paren = d.paren
    prev.stage = d.stage
}

// 工具栏 🎭 按钮置 personalityVisible.value = true 时打开弹窗。
// finally 复位触发标志：load() 失败（后端不可达）时若停在 true，
// 之后再点按钮 watch 不触发，弹窗将永远打不开
watch(personalityVisible, async (v) => {
    if (!v) return
    try {
        await load()
        visible.value = true
    } finally {
        personalityVisible.value = false
    }
})

async function save() {
    const d = modeData.value || {}
    const newParen = paren.value ? 'on' : 'off'
    const newStage = stage.value || 'new_lovers'
    await API.setSystemPromptMode(selectedMode.value, newParen, newStage)
    visible.value = false

    // 仅当配置真正发生变更时才清空记录并提示，避免误触清空
    const changed = selectedMode.value !== prev.mode || newParen !== prev.paren || newStage !== prev.stage
    if (!changed) return

    await API.clearHistory()
    chat.messages = []
    const label = `${d.labels?.[selectedMode.value] || selectedMode.value} · ${d.stage_labels?.[newStage] || newStage} · 括号描写${d.paren_labels?.[newParen] || newParen}`
    addSystemMessage(`系统提示词已切换为「${label}」，开始新的对话 ✨`)
}
</script>

<template>
    <div id="personality-modal" class="modal" :class="{ hidden: !visible }">
        <div class="modal-backdrop" @click="visible = false"></div>
        <div class="modal-content">
            <div class="modal-header">
                <h2>🎭 系统提示词设定</h2>
                <button class="modal-close" @click="visible = false">&times;</button>
            </div>
            <div class="modal-body">
                <!-- 模式选项由 /api/system-prompt/mode 动态渲染（单一数据源） -->
                <div class="system-prompt-selector">
                    <label v-for="mode in modeData?.available || []" :key="mode" class="prompt-option">
                        <input v-model="selectedMode" type="radio" name="prompt-mode" :value="mode" />
                        <span class="option-label">{{ modeData.labels[mode] || mode }}</span>
                        <span class="option-desc">使用{{ modeData.labels[mode] || mode }}角色设定</span>
                    </label>
                </div>
                <!-- 括号描写 / 交往阶段：选项与标签由后端单一数据源驱动 -->
                <div class="prompt-options">
                    <label class="settings-checkbox-row prompt-checkbox">
                        <input v-model="paren" type="checkbox" class="settings-checkbox" />
                        括号描写（动作/心理用（）补写）
                    </label>
                    <label class="settings-label prompt-stage-label">交往阶段</label>
                    <select id="prompt-stage" v-model="stage" class="settings-input settings-select">
                        <option v-for="s in modeData?.stage_options || []" :key="s" :value="s">
                            {{ modeData.stage_labels[s] || s }}
                        </option>
                    </select>
                    <p class="settings-help prompt-help">
                        切换提示词（模式 / 括号描写 / 交往阶段）会清空当前聊天记录。
                    </p>
                </div>
            </div>
            <div class="modal-footer">
                <button id="btn-personality-save" class="btn-primary" @click="save">保存</button>
            </div>
        </div>
    </div>
</template>
