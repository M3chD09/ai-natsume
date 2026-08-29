<script setup>
/** 记忆 tab：配置区 + 新增/列表管理 + 会话摘要 */
import { ref, watch } from 'vue'
import {
    settings,
    useSettingsForm,
    loadMemoryTab,
    addMemory,
    updateMemory,
    deleteMemory,
    clearMemories,
    resetMemorySummary,
    exportMemories,
    importMemories,
} from '../../../stores/settings.js'
import CheckboxField from '../../fields/CheckboxField.vue'
import SelectField from '../../fields/SelectField.vue'
import NumberField from '../../fields/NumberField.vue'
import AdvancedSection from '../../fields/AdvancedSection.vue'

const { form, restartRequired } = useSettingsForm()

// 每次切到本 tab 时重新加载数据（避免关闭面板再开后看到陈旧列表）
watch(
    () => settings.visible && settings.activeTab === 'memory',
    (active) => {
        if (active) loadMemoryTab()
    },
    { immediate: true },
)

// ---- 新增行 ----
const newContent = ref('')
const newKind = ref('fact')

async function onAdd() {
    const ok = await addMemory(newContent.value, newKind.value)
    if (ok) newContent.value = ''
}

// ---- 行内编辑 ----
const editingId = ref(null)
const editContent = ref('')
const editKind = ref('fact')

function startEdit(m) {
    editingId.value = m.id
    editContent.value = m.content
    editKind.value = m.kind
}

async function saveEdit() {
    const content = editContent.value.trim()
    if (!content) return
    await updateMemory(editingId.value, { content, kind: editKind.value })
    editingId.value = null
}

// ---- 导入导出 ----
function onImportFile(e) {
    const file = e.target.files?.[0]
    importMemories(file)
    // 允许再次选择同一文件
    e.target.value = ''
}
</script>

<template>
    <div>
        <!-- 配置区（保存后即时生效；基础项 + 高级折叠） -->
        <div class="settings-section" style="margin-top: 0; border-top: none; padding-top: 0">
            <div class="settings-section-title">⚙️ 记忆配置</div>
            <CheckboxField
                v-model="form.memory.enabled"
                label="启用记忆系统"
                help="保存后即时生效。开启后角色会记住重要信息，并在长对话中延续上下文"
                :restart-required="restartRequired('memory.enabled')"
            />

            <AdvancedSection>
                <SelectField
                    v-model="form.memory.retrieval"
                    label="检索方式"
                    :options="['keyword']"
                    help="NATSUME_MEMORY_RETRIEVAL — 当前仅 keyword；未来支持语义检索"
                    :restart-required="restartRequired('memory.retrieval')"
                />
                <NumberField
                    v-model="form.memory.max_context_memories"
                    label="注入上限"
                    :min="1"
                    :max="50"
                    :step="1"
                    help="NATSUME_MEMORY_MAX_CONTEXT — 每轮注入上下文的记忆条数上限"
                    :restart-required="restartRequired('memory.max_context_memories')"
                />
                <NumberField
                    v-model="form.memory.core_memories"
                    label="核心记忆数"
                    :min="0"
                    :max="20"
                    :step="1"
                    help="NATSUME_MEMORY_CORE — 不依赖当前消息的兜底核心记忆条数"
                    :restart-required="restartRequired('memory.core_memories')"
                />
                <NumberField
                    v-model="form.memory.extract_every_n_turns"
                    label="提取间隔（轮）"
                    :min="1"
                    :max="100"
                    :step="1"
                    help="NATSUME_MEMORY_EXTRACT_EVERY — 每隔 N 轮对话做一次后台批量记忆提取"
                    :restart-required="restartRequired('memory.extract_every_n_turns')"
                />
                <NumberField
                    v-model="form.memory.summary_trigger_messages"
                    label="摘要触发条数"
                    :min="5"
                    :max="500"
                    :step="1"
                    help="NATSUME_MEMORY_SUMMARY_TRIGGER — 历史超过该条数时开始滚动摘要"
                    :restart-required="restartRequired('memory.summary_trigger_messages')"
                />
                <NumberField
                    v-model="form.memory.summary_keep_recent"
                    label="摘要保留近期"
                    :min="1"
                    :max="100"
                    :step="1"
                    help="NATSUME_MEMORY_SUMMARY_KEEP_RECENT — 滚动摘要时保留最近 N 条原始消息不压缩"
                    :restart-required="restartRequired('memory.summary_keep_recent')"
                />
                <NumberField
                    v-model="form.memory.max_memories"
                    label="记忆上限"
                    :min="0"
                    :max="10000"
                    :step="100"
                    help="NATSUME_MEMORY_MAX — 超过时按重要度（次按新鲜度）淘汰最旧的；0 表示不限制"
                    :restart-required="restartRequired('memory.max_memories')"
                />
            </AdvancedSection>
        </div>

        <!-- 新增区 -->
        <div class="memory-add-row">
            <input v-model="newContent" class="settings-input" placeholder="输入一条记忆，例如：用户喜欢喝咖啡" />
            <select v-model="newKind" class="settings-input settings-select" style="width: auto">
                <option value="fact">事实</option>
                <option value="episode">事件</option>
            </select>
            <button type="button" class="settings-fetch-btn" @click="onAdd">➕ 添加</button>
        </div>
        <div class="settings-help">聊天时角色会自动记住重要信息；也可在此手动增删改。</div>

        <!-- 列表 -->
        <div class="memory-list">
            <template v-if="settings.memoryTabError"> ⚠️ 无法连接后端 </template>
            <!-- null 且非错误 = 首次加载中（memories 初始为 null，不能直接当失败渲染） -->
            <div v-else-if="settings.memories === null" class="memory-empty">加载中…</div>
            <div v-else-if="settings.memories.length === 0" class="memory-empty">暂无记忆</div>
            <template v-else>
                <div v-for="m in settings.memories" :key="m.id" class="memory-item">
                    <template v-if="editingId === m.id">
                        <!-- 编辑态 -->
                        <input v-model="editContent" class="settings-input" />
                        <select v-model="editKind" class="settings-input settings-select" style="width: auto">
                            <option value="fact">事实</option>
                            <option value="episode">事件</option>
                        </select>
                        <button type="button" class="memory-btn" title="保存" @click="saveEdit">💾</button>
                        <button type="button" class="memory-btn" title="取消" @click="editingId = null">✕</button>
                    </template>
                    <template v-else>
                        <!-- 展示态 -->
                        <span class="memory-kind">{{ m.kind === 'episode' ? '事件' : '事实' }}</span>
                        <span class="memory-content">{{ m.content }}</span>
                        <button type="button" class="memory-btn" title="编辑" @click="startEdit(m)">✏️</button>
                        <button type="button" class="memory-btn" title="删除" @click="deleteMemory(m)">🗑</button>
                    </template>
                </div>
            </template>
        </div>

        <!-- 清空 -->
        <div v-if="settings.memories && settings.memories.length > 0" class="memory-footer">
            <button type="button" class="settings-restore-btn" @click="clearMemories()">🗑 清空全部记忆</button>
        </div>

        <!-- 备份：导出 / 导入 -->
        <div class="settings-section">
            <div class="settings-section-title">💾 备份</div>
            <div class="memory-io-row">
                <button type="button" class="settings-fetch-btn" @click="exportMemories()">📤 导出记忆</button>
                <button type="button" class="settings-fetch-btn" @click="$refs.importFile.click()">📥 导入记忆</button>
                <input
                    ref="importFile"
                    type="file"
                    accept=".json,application/json"
                    style="display: none"
                    @change="onImportFile"
                />
            </div>
            <div class="settings-help">导出为 JSON 备份文件；导入按内容去重合并，不会覆盖已有记忆。</div>
        </div>

        <!-- 会话摘要 -->
        <div class="settings-section">
            <div class="settings-section-title">📄 会话摘要</div>
            <div class="memory-summary">
                {{ settings.summary?.summary || '（尚无摘要，对话较长后自动生成）' }}
            </div>
            <button
                v-if="settings.summary?.summary"
                type="button"
                class="settings-restore-btn"
                @click="resetMemorySummary()"
            >
                🔄 重置摘要
            </button>
        </div>
    </div>
</template>
