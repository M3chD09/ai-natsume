/* ========== 设置面板状态：表单 / 保存 / 记忆管理 ========== */

import { computed, reactive } from 'vue'
import { API } from '../../js/api.js'
import { showToast } from '../../js/toast.js'
import { confirmBox } from './ui.js'

/** 各设置 tab 共用的表单访问：form 计算属性 + 字段是否需重启判断 */
export function useSettingsForm() {
    const form = computed(() => settings.form)
    const restartRequired = (key) => settings.restartRequired.includes(key)
    return { form, restartRequired }
}

export const SETTINGS_TABS = [
    { id: 'llm', label: '🤖 LLM' },
    { id: 'image', label: '🎨 图片' },
    { id: 'tts', label: '🔊 TTS' },
    { id: 'logging', label: '📝 日志' },
    { id: 'memory', label: '🧠 记忆' },
]

// （需重启字段的中文标签由后端随 GET /api/settings 下发，存于 settings.restartLabels）

export const settings = reactive({
    visible: false,
    activeTab: 'llm',
    // 后端原始配置（保存时的合并基准，保留未在表单中展示的字段）
    currentData: {},
    restartRequired: [],
    // 需重启字段的中文标签（key → label，后端单一数据源；缺失时回退显示原 key）
    restartLabels: {},
    // 编辑副本：open() 时 JSON 深拷贝 currentData（structuredClone 对 Proxy 抛
    // DataCloneError，见下方 deepClone），所有字段 v-model 直绑。
    // 所有 tab 同时挂载（v-show 切换），切 tab 天然不丢修改。
    // null = 尚未加载（tab 组件以 v-if 门控，避免对空对象求值深层路径时崩溃）
    form: null,
    // 每次 open() 自增，作为 tab 容器的 :key 强制重挂载：
    // 清掉 ModelField 拉取状态机等组件内部状态、刷新 VoiceMapField 的表情列表
    formVersion: 0,

    // 服务连接状态（LLM / 图片 / TTS），由 GET /api/status 归一化而来。
    // 取值：'configured'（已配可用）/ 'missing_key'（未配 Key，核心会话需配）/
    //       'disabled'（未启用）/ null（后端不可达，无法判断）
    status: { llm: null, image: null, tts: null },
    // 各 section 的 api_key 来源：'builtin' / 'user' / 'none'
    sources: { llm: 'none', image: 'none', tts: 'none' },

    // 首启引导向导状态
    setupWizardVisible: false,
    wizardStep: 0, // 0 服务商 / 1 填配置 / 2 拉取模型

    // memory tab 运行时数据
    memories: null,
    // getMemories 失败标志：memories===null 既可能是"加载中"也可能是失败，用它与错误文案区分
    memoryTabError: false,
    summary: null,
})

/** 深拷贝（JSON 法）：不能用 structuredClone——reactive 对象是 Proxy，克隆会抛 DataCloneError */
function deepClone(obj) {
    return JSON.parse(JSON.stringify(obj))
}

/** 打开设置面板：拉取配置并生成编辑副本 */
export async function openSettings() {
    settings.visible = true
    // 各配置节骨架：后端配置缺节时 v-model 深层路径（如 form.llm.type）不崩溃
    const skeleton = {
        llm: {},
        image: { auto_image: {} },
        tts: {},
        logging: {},
        memory: {},
    }
    const data = await API.getSettings()
    if (!data) {
        // 后端不可达时提示，保持 form 为 null 让 tab 区不挂载（避免空表单崩溃）
        settings.currentData = {}
        settings.restartRequired = []
        settings.form = null
        showToast('⚠️ 无法连接后端，设置可能为空')
        return
    }
    settings.currentData = deepMerge(skeleton, data.config || {})
    settings.restartRequired = data.restart_required || []
    settings.restartLabels = data.restart_labels || {}
    settings.form = deepClone(settings.currentData)
    settings.formVersion++
    // 并行拉取服务连接状态（LLM/图片/TTS），驱动设置页状态总览
    fetchStatus()
}

export function closeSettings() {
    settings.visible = false
}

/** 归一化 GET /api/status：把后端布尔字段映射为状态徽章用的三态 */
export function normalizeStatus(status) {
    if (!status) return { llm: null, image: null, tts: null }
    const one = (configured, loaded) => {
        if (configured) return loaded ? 'configured' : 'warning'
        return 'missing'
    }
    return {
        llm: one(status.llm_configured, status.llm_loaded),
        image: one(status.image_configured, status.image_loaded),
        tts: one(status.tts_configured, status.tts_loaded),
    }
}

/** 拉取服务状态并写入 store（后端不可达 → 全 null，UI 显示"无法连接"） */
export async function fetchStatus() {
    const raw = await API.getStatus()
    settings.status = normalizeStatus(raw)
    if (raw) {
        settings.sources = {
            llm: raw.llm_source || 'none',
            image: raw.image_source || 'none',
            tts: raw.tts_source || 'none',
        }
    }
}

/** 深度合并 override 到 base（保留 base 中未展示的字段）。
 * 注意 typeof null === 'object'，必须先排除 null，否则对 null 递归 Object.keys 会抛错 */
function deepMerge(base, override) {
    for (const key of Object.keys(override)) {
        const b = base[key]
        const o = override[key]
        if (
            key in base &&
            b !== null &&
            o !== null &&
            typeof b === 'object' &&
            !Array.isArray(b) &&
            typeof o === 'object' &&
            !Array.isArray(o)
        ) {
            deepMerge(b, o)
        } else {
            base[key] = o
        }
    }
    return base
}

/** 内置 preset 负责覆盖的身份字段；恢复后只刷新这些字段，避免旧表单回滚。 */
const PRESET_IDENTITY_FIELDS = {
    llm: ['type', 'base_url', 'api_key', 'model_name'],
    image: ['type', 'base_url', 'api_key', 'model_name'],
    tts: ['type', 'base_url', 'api_key', 'model_name', 'voice', 'voice_map'],
}

/** 保存：合并编辑副本到原始配置后 PUT */
export async function saveSettings() {
    if (!settings.form) return
    try {
        const merged = deepMerge(deepClone(settings.currentData), settings.form)
        const result = await API.saveSettings(merged)

        if (result.saved) {
            showToast('✅ 设置已保存')
            if (result.applied && result.applied.length > 0) {
                showToast(`⚡ 已即时生效: ${result.applied.join(', ')}`)
            }
            // warning 是 restart_required 提示的超集（后端把"需重启"与"凭据明文落盘"
            // 拼成一条），有它就不再单独 toast 需重启，避免重复
            if (result.warning) {
                showToast('⚠️ ' + result.warning)
            } else if (result.restart_required && result.restart_required.length > 0) {
                // 展示中文标签而非配置 key（如"端口"而非 "server.port"）
                const labels = result.restart_required.map((k) => settings.restartLabels[k] || k)
                showToast(`🔄 以下设置需重启应用后生效: ${labels.join('、')}`)
            }
            // 保存后刷新连接状态徽章（LLM/图片/TTS 可能刚配置）
            fetchStatus()
        } else {
            showToast('❌ 保存失败')
        }
    } catch (e) {
        showToast('❌ 保存失败: ' + e.message)
    }
}

/* ===== 首启引导向导 ===== */

/** 打开引导向导并拉取当前配置作为编辑底稿 */
export async function openSetupWizard() {
    settings.setupWizardVisible = true
    settings.wizardStep = 0
    const data = await API.getSettings()
    if (!data) {
        // 后端不可达：基本信息缺省，仍可让用户填写后尝试保存
        settings.currentData = {}
        settings.restartRequired = []
        settings.restartLabels = {}
        settings.form = deepClone({ llm: {}, image: { auto_image: {} }, tts: {}, logging: {}, memory: {} })
    } else {
        const skeleton = { llm: {}, image: { auto_image: {} }, tts: {}, logging: {}, memory: {} }
        settings.currentData = deepMerge(skeleton, data.config || {})
        settings.restartRequired = data.restart_required || []
        settings.restartLabels = data.restart_labels || {}
        settings.form = deepClone(settings.currentData)
    }
    settings.formVersion++
}

export function closeSetupWizard() {
    settings.setupWizardVisible = false
}

/**
 * 向导「完成」：保存 LLM 基础配置后关闭并刷新聊天状态。
 * 复用 saveSettings 的提交逻辑（保存失败不关闭，让用户能纠正）。
 */
export async function saveSetupWizard() {
    if (!settings.form) return
    try {
        const merged = deepMerge(deepClone(settings.currentData), settings.form)
        const result = await API.saveSettings(merged)
        if (!result.saved) {
            showToast('❌ 保存失败')
            return false
        }
        if (result.warning) {
            showToast('⚠️ ' + result.warning)
        } else if (result.restart_required && result.restart_required.length > 0) {
            const labels = result.restart_required.map((k) => settings.restartLabels[k] || k)
            showToast(`🔄 以下设置需重启应用后生效: ${labels.join('、')}`)
        }
        settings.setupWizardVisible = false
        fetchStatus()
        showToast('✅ LLM 已配置，开始和夏目聊天吧')
        return true
    } catch (e) {
        showToast('❌ 保存失败: ' + e.message)
        return false
    }
}

/* ===== Memory tab ===== */

/** 加载记忆列表与会话摘要（打开 memory tab 时调用） */
export async function loadMemoryTab() {
    settings.memoryTabError = false
    settings.memories = await API.getMemories()
    if (settings.memories === null) settings.memoryTabError = true
    settings.summary = await API.getMemorySummary()
}

export async function addMemory(content, kind) {
    if (!content.trim()) {
        showToast('⚠️ 内容不能为空')
        return false
    }
    const ok = await API.addMemory(content.trim(), kind, 0.5)
    showToast(ok ? '✅ 已添加' : '❌ 添加失败')
    if (ok) await loadMemoryTab()
    return ok
}

export async function updateMemory(id, fields) {
    const ok = await API.updateMemory(id, fields)
    showToast(ok ? '✅ 已保存' : '❌ 保存失败')
    if (ok) await loadMemoryTab()
    return ok
}

export async function deleteMemory(m) {
    const ok = await confirmBox('删除记忆', `确定删除记忆「${m.content}」？`)
    if (!ok) return
    const done = await API.deleteMemory(m.id)
    showToast(done ? '✅ 已删除' : '❌ 删除失败')
    if (done) await loadMemoryTab()
}

export async function clearMemories() {
    const ok = await confirmBox('清空全部记忆', '确定清空全部记忆？（含会话摘要）')
    if (!ok) return
    const done = await API.clearMemories()
    showToast(done ? '✅ 已清空' : '❌ 清空失败')
    if (done) await loadMemoryTab()
}

export async function resetMemorySummary() {
    const ok = await API.resetMemorySummary()
    showToast(ok ? '✅ 摘要已重置' : '❌ 重置失败')
    if (ok) await loadMemoryTab()
}

/* ===== 恢复内置配置 ===== */

/**
 * 恢复某个 section 的内置配置（清除用户覆盖，重新应用远程下发的共享配置）。
 * 按服务独立操作：只重置身份字段（Key/地址/模型），保留温度等调优项。
 */
export async function restorePreset(section) {
    const result = await API.restorePreset(section)
    if (!result) {
        showToast('❌ 恢复内置配置失败，请检查后端是否可达')
        return false
    }
    const noPreset = !result.restored && result.source === 'user'
    showToast(result.restored ? '✅ 已恢复内置配置' : noPreset ? 'ℹ️ 没有可恢复的内置配置' : 'ℹ️ 当前已是内置配置')
    await fetchStatus()

    // 设置页打开期间表单仍保存着恢复前的值；只同步 preset 覆盖的身份字段，
    // 用户未保存的 temperature / voice_map 等调优项保持不变。
    if (result.restored) {
        const data = await API.getSettings()
        const freshSection = data?.config?.[section]
        if (freshSection) {
            for (const field of PRESET_IDENTITY_FIELDS[section] || []) {
                if (field in freshSection) {
                    settings.currentData[section][field] = freshSection[field]
                    settings.form[section][field] = JSON.parse(JSON.stringify(freshSection[field]))
                }
            }
        }
        // ModelField keeps its own fetch phase/model list; force a clean remount.
        settings.formVersion++
        // 后端已清除用户覆盖但服务没能即时重建（如内置配置里的类型暂不支持）：
        // 明说需要重启，避免用户以为「恢复」没生效而重复点击。
        if (result.warning) showToast('⚠️ ' + result.warning)
    }
    return true
}

/* ===== 记忆导入导出 ===== */

export async function exportMemories() {
    const ok = await API.exportMemories()
    showToast(ok ? '✅ 已导出记忆文件' : '❌ 导出失败')
}

export async function importMemories(file) {
    if (!file) return
    const result = await API.importMemories(file)
    if (!result) {
        showToast('❌ 导入失败：文件格式无效或后端不可达')
        return
    }
    showToast(`✅ 已导入 ${result.imported} 条记忆${result.skipped > 0 ? `，跳过 ${result.skipped} 条` : ''}`)
    await loadMemoryTab()
}
