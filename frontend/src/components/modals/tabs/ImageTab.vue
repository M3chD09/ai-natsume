<script setup>
/** 图片设置 tab（含自动发图配置区） */
import { useSettingsForm } from '../../../stores/settings.js'
import TextField from '../../fields/TextField.vue'
import SelectField from '../../fields/SelectField.vue'
import NumberField from '../../fields/NumberField.vue'
import CheckboxField from '../../fields/CheckboxField.vue'
import ModelField from '../../fields/ModelField.vue'
import SizeField from '../../fields/SizeField.vue'

const { form, restartRequired } = useSettingsForm()

const SIZE_PRESETS = ['1024x1024', '1792x1024', '1024x1792', '512x512', '512x768', '768x512', '1536x1024', '1024x1536']
</script>

<template>
    <div>
        <SelectField
            v-model="form.image.type"
            label="图片服务"
            :options="['openai']"
            help="选择 AI 画图服务"
            :restart-required="restartRequired('image.type')"
        />
        <TextField
            v-model="form.image.api_key"
            label="API Key"
            sensitive
            help="NATSUME_IMAGE_API_KEY"
            :restart-required="restartRequired('image.api_key')"
        />
        <TextField
            v-model="form.image.base_url"
            label="接口地址"
            placeholder="https://api.openai.com/v1"
            help="NATSUME_IMAGE_BASE_URL"
            :restart-required="restartRequired('image.base_url')"
        />
        <ModelField
            v-model="form.image.model_name"
            label="模型名称"
            section="image"
            :api-key="form.image.api_key"
            :base-url="form.image.base_url"
            placeholder="点击「拉取」获取模型列表，或手动输入"
            help="NATSUME_IMAGE_MODEL_NAME — 点击右侧按钮自动拉取可用模型列表"
            :restart-required="restartRequired('image.model_name')"
        />
        <SizeField
            v-model="form.image.size"
            label="尺寸"
            :presets="SIZE_PRESETS"
            help="NATSUME_IMAGE_SIZE — 选择预设或手动输入自定义尺寸"
            :restart-required="restartRequired('image.size')"
        />

        <!-- 自动发图设置 -->
        <div class="settings-section">
            <div class="settings-section-title">🤖 自动发图</div>
            <CheckboxField
                v-model="form.image.auto_image.enabled"
                label="启用 AI 自动发图"
                help="NATSUME_IMAGE_AUTO_IMAGE_ENABLED — 对话中 AI 可根据语境自动拍照，与聊天工具栏开关同步"
                :restart-required="restartRequired('image.auto_image.enabled')"
            />
            <NumberField
                v-model="form.image.auto_image.max_per_session"
                label="单次对话最大触发次数"
                :min="1"
                :max="50"
                :step="1"
                help="NATSUME_IMAGE_AUTO_IMAGE_MAX_PER_SESSION — 本次运行期间最多触发几次自动发图（session=本次运行，重启后重置）"
                :restart-required="restartRequired('image.auto_image.max_per_session')"
            />
            <NumberField
                v-model="form.image.auto_image.cooldown_messages"
                label="触发间隔（轮数）"
                :min="0"
                :max="50"
                :step="1"
                help="NATSUME_IMAGE_AUTO_IMAGE_COOLDOWN — 触发后至少间隔多少轮对话才可再次触发"
                :restart-required="restartRequired('image.auto_image.cooldown_messages')"
            />
        </div>
    </div>
</template>
