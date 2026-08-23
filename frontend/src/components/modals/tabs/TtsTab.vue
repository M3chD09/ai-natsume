<script setup>
/** TTS 设置 tab（含情绪语音映射） */
import { useSettingsForm } from '../../../stores/settings.js'
import TextField from '../../fields/TextField.vue'
import SelectField from '../../fields/SelectField.vue'
import NumberField from '../../fields/NumberField.vue'
import VoiceMapField from '../../fields/VoiceMapField.vue'

const { form, restartRequired } = useSettingsForm()
</script>

<template>
    <div>
        <SelectField
            v-model="form.tts.type"
            label="TTS 类型"
            :options="['openai']"
            help="选择语音合成服务"
            :restart-required="restartRequired('tts.type')"
        />
        <TextField
            v-model="form.tts.api_key"
            label="API Key"
            sensitive
            help="NATSUME_TTS_API_KEY"
            :restart-required="restartRequired('tts.api_key')"
        />
        <TextField
            v-model="form.tts.base_url"
            label="接口地址"
            placeholder="https://api.openai.com/v1"
            help="NATSUME_TTS_BASE_URL"
            :restart-required="restartRequired('tts.base_url')"
        />
        <TextField
            v-model="form.tts.model_name"
            label="模型名称"
            placeholder="tts-1"
            help="NATSUME_TTS_MODEL_NAME — 如 tts-1 / tts-1-hd"
            :restart-required="restartRequired('tts.model_name')"
        />
        <TextField
            v-model="form.tts.voice"
            label="语音"
            placeholder="alloy"
            help="NATSUME_TTS_VOICE — 如 alloy / echo / fable / nova / shimmer，可自定义"
            :restart-required="restartRequired('tts.voice')"
        />
        <NumberField
            v-model="form.tts.speed"
            label="语速"
            :min="0.25"
            :max="4"
            :step="0.25"
            help="NATSUME_TTS_SPEED — 0.25~4.0"
            :restart-required="restartRequired('tts.speed')"
        />
        <VoiceMapField v-model="form.tts.voice_map" label="情绪语音映射" />
    </div>
</template>
