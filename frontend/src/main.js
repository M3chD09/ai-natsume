/* ========== 应用引导 ========== */

import { createApp } from 'vue'
import App from './App.vue'
import { API } from '../js/api.js'
import { Live2DRenderer } from '../js/live2d.js'
import { chat, addSystemMessage, loadHistory } from './stores/chat.js'
import { openSetupWizard, settings } from './stores/settings.js'
import '../css/style.css'

async function bootstrap() {
    console.log('AI Natsume 启动中...')

    // 1. 拉取表情列表（单一数据源 /api/expressions，失败回退内置列表）
    const exprs = await API.getExpressions()
    Live2DRenderer.configure({
        expressions: Array.isArray(exprs) && exprs.length ? exprs : Live2DRenderer._FALLBACK_EXPRESSIONS,
    })

    // 2. 挂载 Vue 应用（Live2DStage 在 onMounted 中调用 Live2DRenderer.init()）
    createApp(App).mount('#app')

    // 3. 加载对话历史
    await loadHistory()

    // 4. 检查服务状态
    checkStatus()

    console.log('AI Natsume 启动完成')
}

async function checkStatus() {
    const status = await API.getStatus()
    if (!status) return
    const statusList = []
    // 优先按"是否已配置 API Key"引导（LLM 客户端构造时不校验 Key，llm_loaded 常为 true）
    if (!status.llm_configured) {
        addSystemMessage('👋 欢迎使用 AI 夏目')
        addSystemMessage('正在为你打开配置引导，填好对话服务后我们就能聊天啦')
        setTimeout(() => openSetupWizard(), 800)
        return
    }
    if (!status.image_configured) statusList.push('⚠️ 图片生成未配置 API Key，画图功能不可用')
    if (status.llm_configured && !status.llm_loaded) statusList.push('❌ LLM 加载失败，请检查设置')
    if (status.image_configured && !status.image_loaded) statusList.push('❌ 图片生成加载失败')

    if (statusList.length > 0) {
        // 延迟显示，避免覆盖欢迎消息
        setTimeout(() => {
            statusList.forEach((msg) => addSystemMessage(msg))
        }, 500)
    }
}

// 仅开发构建暴露 store 供 DevTools 调试；生产不向控制台泄露全部聊天记录
if (import.meta.env.DEV) {
    window.__chatStore = chat
}

bootstrap()
