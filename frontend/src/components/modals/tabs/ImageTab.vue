<script setup>
/** 图片设置 tab：基础（类型/Key/地址/模型/尺寸）+ 自动发图 + 高级折叠（提示词模板路径） */
import { useSettingsForm } from '../../../stores/settings.js'
import TextField from '../../fields/TextField.vue'
import SelectField from '../../fields/SelectField.vue'
import NumberField from '../../fields/NumberField.vue'
import CheckboxField from '../../fields/CheckboxField.vue'
import ModelField from '../../fields/ModelField.vue'
import SizeField from '../../fields/SizeField.vue'
import AdvancedSection from '../../fields/AdvancedSection.vue'

const { form, restartRequired } = useSettingsForm()

const SIZE_PRESETS = ['1024x1024', '1792x1024', '1024x1792', '512x512', '512x768', '768x512', '1536x1024', '1024x1536']
</script>

<template>
    <div>
        <SelectField
            v-model="form.image.type"
            label="图片服务"
            :options="['openai']"
            hide-when-single
            help="选择 AI 画图服务"
            :restart-required="restartRequired('image.type')"
        />
        <TextField
            v-model="form.image.api_key"
            label="API Key"
            sensitive
            help="画图服务的 API Key，可与对话服务使用同一把"
            :restart-required="restartRequired('image.api_key')"
        />
        <TextField
            v-model="form.image.base_url"
            label="接口地址"
            placeholder="https://api.openai.com/v1"
            help="兼容 OpenAI API 格式的地址"
            :restart-required="restartRequired('image.base_url')"
        />
        <ModelField
            v-model="form.image.model_name"
            label="模型名称"
            section="image"
            :api-key="form.image.api_key"
            :base-url="form.image.base_url"
            placeholder="点击「拉取」获取模型列表，或手动输入"
            help="点击右侧按钮自动拉取可用模型列表"
            :restart-required="restartRequired('image.model_name')"
        />
        <SizeField
            v-model="form.image.size"
            label="尺寸"
            :presets="SIZE_PRESETS"
            help="NATSUME_IMAGE_SIZE — 选择预设或手动输入自定义尺寸"
            :restart-required="restartRequired('image.size')"
        />

        <!-- 高级：生成参数 -->
        <AdvancedSection label="高级：生成参数">
            <SelectField
                v-model="form.image.mode"
                label="生成模式"
                :options="['auto', 'dalle', 'agnes']"
                help="NATSUME_IMAGE_MODE — auto 会按模型名自动推断，一般无需修改"
                :restart-required="restartRequired('image.mode')"
            />
            <TextField
                v-model="form.image.ratio"
                label="宽高比"
                placeholder="1:1"
                help="NATSUME_IMAGE_RATIO — Agnes 类模型使用（1:1 / 3:4 / 16:9 等）"
                :restart-required="restartRequired('image.ratio')"
            />
            <TextField
                v-model="form.image.response_format"
                label="返回格式"
                placeholder="b64_json"
                help="NATSUME_IMAGE_RESPONSE_FORMAT — b64_json 或 url，一般保持默认"
                :restart-required="restartRequired('image.response_format')"
            />
            <NumberField
                v-model="form.image.n"
                label="生成数量"
                :min="1"
                :max="16"
                :step="1"
                help="NATSUME_IMAGE_N — 每次生成的图片数量（部分服务商不支持多张）"
                :restart-required="restartRequired('image.n')"
            />
        </AdvancedSection>

        <!-- 自动发图设置 -->
        <div class="settings-section">
            <div class="settings-section-title">🤖 自动发图</div>
            <CheckboxField
                v-model="form.image.auto_image.enabled"
                label="启用 AI 自动发图"
                help="对话中 AI 可根据语境自动拍照，与聊天工具栏开关同步"
                :restart-required="restartRequired('image.auto_image.enabled')"
            />
            <NumberField
                v-model="form.image.auto_image.max_per_session"
                label="单次对话最大触发次数"
                :min="1"
                :max="50"
                :step="1"
                help="本次运行期间最多触发几次自动发图（重启后重置）"
                :restart-required="restartRequired('image.auto_image.max_per_session')"
            />
            <NumberField
                v-model="form.image.auto_image.cooldown_messages"
                label="触发间隔（轮数）"
                :min="0"
                :max="50"
                :step="1"
                help="触发后至少间隔多少轮对话才可再次触发"
                :restart-required="restartRequired('image.auto_image.cooldown_messages')"
            />
        </div>
    </div>
</template>
