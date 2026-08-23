<script setup>
/** 设置面板：tab 栏 + 五个 tab 面板（全部挂载，v-show 切换，表单值常驻不丢） */
import { settings, SETTINGS_TABS, closeSettings, saveSettings } from '../../stores/settings.js'
import LLMTab from './tabs/LLMTab.vue'
import ImageTab from './tabs/ImageTab.vue'
import TtsTab from './tabs/TtsTab.vue'
import LoggingTab from './tabs/LoggingTab.vue'
import MemoryTab from './tabs/MemoryTab.vue'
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
            <div class="modal-footer">
                <button class="btn-cancel" @click="closeSettings()">取消</button>
                <button class="btn-primary" @click="saveSettings()">保存</button>
            </div>
        </div>
    </div>
</template>
