/* ========== 全局 UI 状态：promise 化确认框 ========== */

import { reactive } from 'vue'

export const confirmState = reactive({
    visible: false,
    title: '',
    message: '',
    _resolve: null,
})

/** 个性设定弹窗可见性（工具栏 🎭 与 PersonalityModal 解耦） */
export const personalityVisible = reactive({ value: false })

/**
 * 显示确认对话框并等待用户选择
 * @param {string} title - 标题
 * @param {string} message - 说明文字
 * @returns {Promise<boolean>} 确认返回 true，取消/关闭返回 false
 */
export function confirmBox(title, message) {
    return new Promise((resolve) => {
        Object.assign(confirmState, { visible: true, title, message, _resolve: resolve })
    })
}

/** ConfirmDialog 组件内部使用：结束对话框并回传结果 */
export function settleConfirm(result) {
    if (confirmState._resolve) {
        confirmState._resolve(result)
        confirmState._resolve = null
    }
    confirmState.visible = false
}
