<script setup>
/** 设置面板：tab 栏 + 五个 tab 面板（全部挂载，v-show 切换，表单值常驻不丢） */
import { settings, SETTINGS_TABS, closeSettings, saveSettings } from '../../stores/settings.js'
import LLMTab from './tabs/LLMTab.vue'
import ImageTab from './tabs/ImageTab.vue'
import TtsTab from './tabs/TtsTab.vue'
import LoggingTab from './tabs/LoggingTab.vue'
import MemoryTab from './tabs/MemoryTab.vue'

/** 连接状态徽章展示表：status → 文案 + 徽章 class */
const STATUS_META = {
    llm: { label: '🤖 LLM', service: '对话' },
    image: { label: '🎨 图片', service: '图片' },
    tts: { label: '🔊 TTS', service: '语音' },
}
</script>

<template>
    <div id="settings-modal" class="modal" :class="{ hidden: !settings.visible }">
        <!-- 背景不绑定关闭：点背景会静默丢弃未保存的修改，只能显式取消/关闭 -->
        <div class="modal-backdrop"></div>
        <div class="modal-content settings-modal">
            <div class="modal-header">
                <h2>⚙️ 设置</h2>
                <button class="modal-close" @click="closeSettings()">&times;</button>
            </div>
            <div class="modal-body">
                <!-- 顶部固定区：连接状态总览 + 选项卡（不随下方表单滚动） -->
                <div class="settings-status-top">
                    <!-- 连接状态总览 -->
                    <div class="settings-status-overview">
                        <div
                            v-for="(meta, key) in STATUS_META"
                            :key="key"
                            class="settings-status-chip"
                            :class="'st-' + (settings.status[key] || 'null')"
                        >
                            <span class="status-dot"></span>
                            <span class="status-label">{{ meta.label }}</span>
                            <span class="status-state" v-if="settings.status[key] !== null">
                                {{
                                    settings.status[key] === 'configured'
                                        ? '已连接'
                                        : settings.status[key] === 'missing'
                                          ? '需填 Key'
                                          : '异常'
                                }}
                            </span>
                            <span class="status-state" v-else>…</span>
                        </div>
                    </div>

                    <!-- 选项卡 -->
                    <div class="settings-tabs">
                        <button
                            v-for="tab in SETTINGS_TABS"
                            :key="tab.id"
                            class="settings-tab"
                            :class="{ active: settings.activeTab === tab.id }"
                            @click="settings.activeTab = tab.id"
                        >
                            {{ tab.label }}
                        </button>
                    </div>
                </div>

                <!-- 可滚动区：仅各 tab 的表单内容（滚动条只出现在这里） -->
                <div class="settings-body-scroll">
                    <!-- 表单（v-if 门控：form 未加载时 tab 组件不挂载，避免深层 v-model 求值崩溃；
                         v-show 保持挂载，跨 tab 修改不丢失。:key=formVersion 使每次打开都重挂载，
                         清掉 ModelField 拉取状态等组件内部状态） -->
                    <template v-if="settings.form">
                        <div :key="settings.formVersion">
                            <div v-show="settings.activeTab === 'llm'"><LLMTab /></div>
                            <div v-show="settings.activeTab === 'image'"><ImageTab /></div>
                            <div v-show="settings.activeTab === 'tts'"><TtsTab /></div>
                            <div v-show="settings.activeTab === 'logging'"><LoggingTab /></div>
                            <div v-show="settings.activeTab === 'memory'"><MemoryTab /></div>
                        </div>
                    </template>
                </div>
            </div>
            <div class="modal-footer">
                <button class="btn-cancel" @click="closeSettings()">取消</button>
                <button class="btn-primary" @click="saveSettings()">保存</button>
            </div>
        </div>
    </div>
</template>
