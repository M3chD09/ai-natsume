<script setup>
/** 日志设置 tab */
import { useSettingsForm } from '../../../stores/settings.js'
import SelectField from '../../fields/SelectField.vue'
import CheckboxField from '../../fields/CheckboxField.vue'

const { form, restartRequired } = useSettingsForm()
</script>

<template>
    <div>
        <SelectField
            v-model="form.logging.level"
            label="日志级别"
            :options="['DEBUG', 'INFO', 'WARNING', 'ERROR']"
            help="NATSUME_LOG_LEVEL — 需要重启后生效。排查问题时可用 DEBUG，平时建议 INFO"
            :restart-required="restartRequired('logging.level')"
        />
        <CheckboxField
            v-model="form.logging.log_file"
            label="写入日志文件"
            help="NATSUME_LOG_FILE — 需要重启后生效。关闭后不再写入文件（仍输出到控制台）"
            :restart-required="restartRequired('logging.log_file')"
        />
        <CheckboxField
            v-model="form.logging.llm_request"
            label="记录 LLM 请求详情"
            help="NATSUME_LOG_LLM_REQUEST — 保存后即时生效。开启会在日志中记录每次 LLM 请求的基本信息；关注隐私时可关闭"
            :restart-required="restartRequired('logging.llm_request')"
        />
        <CheckboxField
            v-model="form.logging.llm_response"
            label="记录 LLM 响应详情"
            help="NATSUME_LOG_LLM_RESPONSE — 保存后即时生效。开启会在日志中记录每次 LLM 响应的统计（TTFT / 耗时）"
            :restart-required="restartRequired('logging.llm_response')"
        />
    </div>
</template>
