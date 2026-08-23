/* ========== 全局轻量 toast 提示 ========== */

export const Toast = {
    container: null,

    init() {
        if (this.container) return
        this.container = document.createElement('div')
        this.container.className = 'toast-container'
        document.body.appendChild(this.container)
    },

    /**
     * 显示一条 toast（3 秒后自动消失）
     * @param {string} msg - 提示文案
     * @param {string} [type] - info | success | error（决定配色，默认 info）
     */
    show(msg, type = 'info') {
        this.init()
        const el = document.createElement('div')
        el.className = `toast toast-${type}`
        el.textContent = msg
        this.container.appendChild(el)
        requestAnimationFrame(() => el.classList.add('show'))
        setTimeout(() => {
            el.classList.remove('show')
            setTimeout(() => el.remove(), 300)
        }, 3000)
    },
}

/** 全局便捷函数，供 chat / live2d / api 等直接调用 */
export function showToast(msg, type) {
    Toast.show(msg, type)
}
