<script setup>
/** TTS 设置 tab：基础（Key/地址/模型/语音）+ 高级折叠（类型/语速/情绪映射） */
import { useSettingsForm } from '../../../stores/settings.js'
import TextField from '../../fields/TextField.vue'
import SelectField from '../../fields/SelectField.vue'
import NumberField from '../../fields/NumberField.vue'
import VoiceMapField from '../../fields/VoiceMapField.vue'
import AdvancedSection from '../../fields/AdvancedSection.vue'
import PresetBanner from '../../fields/PresetBanner.vue'

const { form, restartRequired } = useSettingsForm()
</script>

<template>
    <div>
        <PresetBanner section="tts" />
        <TextField
            v-model="form.tts.api_key"
            label="API Key"
            sensitive
            help="语音合成服务的 API Key，可与对话服务使用同一把"
            :restart-required="restartRequired('tts.api_key')"
        />
        <TextField
            v-model="form.tts.base_url"
            label="接口地址"
            placeholder="https://api.openai.com/v1"
            help="兼容 OpenAI TTS API 格式的地址"
            :restart-required="restartRequired('tts.base_url')"
        />
        <TextField
            v-model="form.tts.model_name"
            label="模型名称"
            placeholder="tts-1"
            help="如 tts-1 / tts-1-hd"
            :restart-required="restartRequired('tts.model_name')"
        />
        <TextField
            v-model="form.tts.voice"
            label="语音"
            placeholder="alloy"
            help="如 alloy / echo / fable / nova / shimmer，可自定义"
            :restart-required="restartRequired('tts.voice')"
        />

        <AdvancedSection>
            <SelectField
                v-model="form.tts.type"
                label="TTS 类型"
                :options="['openai']"
                hide-when-single
                help="选择语音合成服务"
                :restart-required="restartRequired('tts.type')"
            />
            <NumberField
                v-model="form.tts.speed"
                label="语速"
                :min="0.25"
                :max="4"
                :step="0.25"
                help="语音朗读速度，0.25~4.0，一般保持默认即可"
                :restart-required="restartRequired('tts.speed')"
            />
            <VoiceMapField
                v-model="form.tts.voice_map"
                label="情绪语音映射"
                help="不同情绪配不同音色，留空则全部使用默认语音"
            />
        </AdvancedSection>
    </div>
</template>
