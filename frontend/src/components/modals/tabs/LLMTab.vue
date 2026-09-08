<script setup>
/** LLM 设置 tab：基础（类型/Key/地址/模型）+ 高级折叠（token 上限/温度） */
import { useSettingsForm } from '../../../stores/settings.js'
import TextField from '../../fields/TextField.vue'
import SelectField from '../../fields/SelectField.vue'
import NumberField from '../../fields/NumberField.vue'
import ModelField from '../../fields/ModelField.vue'
import AdvancedSection from '../../fields/AdvancedSection.vue'
import PresetBanner from '../../fields/PresetBanner.vue'

const { form, restartRequired } = useSettingsForm()
</script>

<template>
    <div>
        <PresetBanner section="llm" />
        <SelectField
            v-model="form.llm.type"
            label="LLM 类型"
            :options="['openai', 'google']"
            help="选 openai 即可，兼容绝大多数 OpenAI 格式的服务（包括 DeepSeek 等国产服务商）"
            :restart-required="restartRequired('llm.type')"
        />
        <TextField
            v-model="form.llm.api_key"
            label="API Key"
            sensitive
            help="服务商控制台获取（如 OpenAI / DeepSeek / Google AI Studio）。密钥存入系统凭据，不写入文件"
            :restart-required="restartRequired('llm.api_key')"
        />
        <TextField
            v-model="form.llm.base_url"
            label="接口地址"
            placeholder="https://api.openai.com/v1"
            help="用 OpenAI 官方或 Google 时留空即可；用国产/自建服务才需填写其接口地址"
            :restart-required="restartRequired('llm.base_url')"
        />
        <ModelField
            v-model="form.llm.model_name"
            label="模型名称"
            section="llm"
            :api-key="form.llm.api_key"
            :base-url="form.llm.base_url"
            placeholder="点击「拉取」获取模型列表，或手动输入"
            help="点击右侧按钮自动拉取可用模型列表"
            :restart-required="restartRequired('llm.model_name')"
        />

        <AdvancedSection>
            <NumberField
                v-model="form.llm.max_tokens"
                label="最大 Token"
                :min="256"
                :max="32768"
                :step="256"
                help="每次回复的最大长度，一般不用改"
                :restart-required="restartRequired('llm.max_tokens')"
            />
            <NumberField
                v-model="form.llm.temperature"
                label="温度"
                :min="0"
                :max="2"
                :step="0.1"
                help="越高回复越有创意、越随机；越低越严谨、越稳定"
                :restart-required="restartRequired('llm.temperature')"
            />
        </AdvancedSection>
    </div>
</template>
