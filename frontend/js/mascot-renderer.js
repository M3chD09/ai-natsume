/**
 * AI Natsume — 桌宠渲染器（Electron 特有逻辑）
 *
 * 在 Live2DRenderer 之上封装桌宠窗口专属的行为：
 * - 配置 Live2D 为 mascot 模式（容器 / 路径 / 交互方式）
 * - 监听 Electron 主进程发送的表情切换事件
 *
 * 入口：frontend/mascot.html（ES module，由 Vite 打包）
 */

import { Live2DRenderer } from './live2d.js'

// 配置 Live2DRenderer 为 mascot 模式
Live2DRenderer.configure({
    mode: 'mascot',
    containerId: 'mascot-container',
    canvasId: 'live2d-canvas',
    modelPath: 'assets/live2d/rlmlr/rlmlr.model3.json',
    exprPath: 'assets/live2d/rlmlr/EXPs',
})

// 启动 Live2D 渲染
Live2DRenderer.init()

// 监听主进程发来的表情切换事件
if (window.mascotAPI) {
    window.mascotAPI.onSetExpression((name) => {
        Live2DRenderer.setExpression(name)
    })
}
