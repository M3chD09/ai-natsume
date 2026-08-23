/**
 * AI Natsume — Preload 脚本
 *
 * 通过 contextBridge 安全地暴露 IPC 方法给渲染进程。
 * 桌宠页面（mascot.html）通过 window.mascotAPI 调用这些方法。
 */

const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('mascotAPI', {
    // === 窗口拖拽 ===
    /** 开始拖拽（按下鼠标时） */
    dragStart: (mouseX, mouseY) => {
        ipcRenderer.send('mascot:drag-start', mouseX, mouseY)
    },

    /** 拖拽移动 */
    dragMove: (mouseX, mouseY) => {
        ipcRenderer.send('mascot:drag-move', mouseX, mouseY)
    },

    // === 窗口控制 ===
    /** 切换窗口（桌宠/聊天） */
    toggleWindow: () => {
        ipcRenderer.send('mascot:toggle-window')
    },

    /** 打开右键上下文菜单 */
    showContextMenu: () => {
        ipcRenderer.send('mascot:context-menu')
    },

    // === 事件监听 ===
    /** 监听主进程发送的表情切换事件 */
    onSetExpression: (callback) => {
        ipcRenderer.on('mascot:set-expression', (_event, name) => callback(name))
    },
})
