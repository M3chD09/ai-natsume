<script setup>
/** 配置来源横条：显示当前 api_key 来源（内置/自定义/未配置）+ 恢复内置操作 */
import { computed } from 'vue'
import { settings, restorePreset } from '../../stores/settings.js'
import { confirmBox } from '../../stores/ui.js'

const props = defineProps({
    section: { type: String, required: true }, // 'llm' | 'image' | 'tts'
})

const SECTION_LABELS = { llm: '对话', image: '图片', tts: '语音' }
// 恢复内置会一并清除的字段（确认文案必须如实列出，避免用户以为只换了 Key）
const RESET_SCOPE = {
    llm: 'API Key、接口地址、模型名称',
    image: 'API Key、接口地址、模型名称',
    tts: 'API Key、接口地址、模型名称、音色与表情配音映射',
}
const SOURCE_META = {
    builtin: { cls: 'preset-builtin', text: '使用内置服务，已就绪' },
    user: { cls: 'preset-user', text: '使用自定义接口' },
    none: { cls: 'preset-none', text: '未配置' },
}

const source = computed(() => settings.sources[props.section] || 'none')
const meta = computed(() => SOURCE_META[source.value] || SOURCE_META.none)
const label = computed(() => SECTION_LABELS[props.section] || props.section)

async function handleRestore() {
    const scope = RESET_SCOPE[props.section] || 'API Key、接口地址等配置'
    const ok = await confirmBox(
        '恢复内置配置',
        `将清除你自己填写的${label.value}配置（${scope}）并改用内置服务，确定吗？`,
    )
    if (ok) await restorePreset(props.section)
}
</script>

<template>
    <div v-if="source !== 'none'" class="preset-banner" :class="meta.cls">
        <span class="preset-dot"></span>
        <span class="preset-text">{{ meta.text }}</span>
        <button v-if="source === 'user'" class="preset-restore-btn" title="恢复为内置服务" @click="handleRestore">
            恢复内置
        </button>
    </div>
</template>
