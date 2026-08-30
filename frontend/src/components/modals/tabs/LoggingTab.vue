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
            help="需要重启后生效。排查问题时临时用 DEBUG 记录更多细节，平时选 INFO 即可"
            :restart-required="restartRequired('logging.level')"
        />
        <CheckboxField
            v-model="form.logging.log_file"
            label="写入日志文件"
            help="需要重启后生效。关闭后不再写入日志文件（仍会输出到控制台）"
            :restart-required="restartRequired('logging.log_file')"
        />
        <CheckboxField
            v-model="form.logging.llm_request"
            label="记录 LLM 请求详情"
            help="保存后即时生效。开启会在日志中记录每次请求的基本信息；关注隐私时可关闭"
            :restart-required="restartRequired('logging.llm_request')"
        />
        <CheckboxField
            v-model="form.logging.llm_response"
            label="记录 LLM 响应详情"
            help="保存后即时生效。开启会在日志中记录每次响应的统计（首字耗时 / 总耗时）"
            :restart-required="restartRequired('logging.llm_response')"
        />
    </div>
</template>
