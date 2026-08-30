<script setup>
/** 首启引导向导：LLM 未配置时引导用户完成"选服务商 → 填 Key/地址 → 拉取模型" */
import { computed } from 'vue'
import { settings, useSettingsForm, closeSetupWizard, saveSetupWizard } from '../../stores/settings.js'
import TextField from '../fields/TextField.vue'
import SelectField from '../fields/SelectField.vue'
import ModelField from '../fields/ModelField.vue'

const { form } = useSettingsForm()

const STEP_LABELS = ['服务商', '填写配置', '选择模型']
const stepCount = STEP_LABELS.length

const step = computed(() => settings.wizardStep)
const canNext = computed(() => {
    if (step.value === 0) return form.value?.llm?.type != null
    // 第 2 步：API Key 必填；纯 Google 类型地址可留空
    if (step.value === 1) {
        return form.value?.llm?.api_key?.trim().length > 0
    }
    return true
})

function next() {
    if (step.value < stepCount - 1) settings.wizardStep++
}
function back() {
    if (step.value > 0) settings.wizardStep--
}
</script>

<template>
    <div id="setup-wizard" class="modal setup-wizard" :class="{ hidden: !settings.setupWizardVisible }">
        <div class="modal-backdrop"></div>
        <div class="modal-content settings-modal">
            <div class="modal-header">
                <h2>🤖 初次配置你的 AI 对话</h2>
                <button class="modal-close" @click="closeSetupWizard()">&times;</button>
            </div>
            <div class="modal-body">
                <p class="settings-help">
                    夏目和你的对话需要接一个大语言模型服务。准备好服务商的 API Key，跟着下面三步就能开始聊天；
                    图片和语音可以之后在 ⚙️ 设置里再加。
                </p>

                <!-- 步骤指示器 -->
                <div class="setup-steps">
                    <div
                        v-for="(label, i) in STEP_LABELS"
                        :key="label"
                        class="setup-step"
                        :class="{ active: i <= step, current: i === step }"
                    >
                        <span class="setup-step-num">{{ i + 1 }}</span>
                        <span class="setup-step-label">{{ label }}</span>
                    </div>
                </div>

                <!-- 第 1 步：服务商 -->
                <template v-if="step === 0">
                    <SelectField
                        v-model="form.llm.type"
                        label="对话服务商"
                        :options="['openai', 'google']"
                        help="选 openai 即可，兼容绝大多数 OpenAI 格式的服务（包括 DeepSeek 等国产服务商）"
                    />
                </template>

                <!-- 第 2 步：填配置 -->
                <template v-else-if="step === 1">
                    <TextField
                        v-model="form.llm.api_key"
                        label="API Key"
                        sensitive
                        placeholder="粘贴服务商给的密钥"
                        help="密钥存在你电脑的系统凭据里，不写入配置文件，也不会发到别处"
                    />
                    <!-- 仅非 Google 类型需要地址；google 走内置服务 -->
                    <template v-if="form.llm.type !== 'google'">
                        <TextField
                            v-model="form.llm.base_url"
                            label="接口地址"
                            placeholder="留空则使用 OpenAI 官方地址"
                            help="用 OpenAI 官方可留空；用国产/自建服务才需要填它的接口地址"
                        />
                    </template>
                </template>

                <!-- 第 3 步：选择模型 -->
                <template v-else>
                    <ModelField
                        v-model="form.llm.model_name"
                        label="模型名称"
                        section="llm"
                        :api-key="form.llm.api_key"
                        :base-url="form.llm.base_url"
                        placeholder="点击「拉取」获取可用模型，或手动输入"
                        help="点▼「拉取」自动获取你的服务商模型列表；若拉不到，也可以直接输入模型名"
                    />
                </template>
            </div>

            <div class="modal-footer setup-footer">
                <button class="btn-cancel" @click="closeSetupWizard()">跳过</button>
                <button v-if="step < stepCount - 1" class="btn-cancel" @click="back()">上一步</button>
                <button v-if="step < stepCount - 1" class="btn-primary" :disabled="!canNext" @click="next()">
                    下一步
                </button>
                <button v-else class="btn-primary" :disabled="!canNext" @click="saveSetupWizard()">完成</button>
            </div>
        </div>
    </div>
</template>
