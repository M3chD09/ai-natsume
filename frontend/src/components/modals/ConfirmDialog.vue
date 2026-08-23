<script setup>
/** 通用确认对话框（promise 化，由 stores/ui.js 的 confirmBox 驱动） */
import { confirmState, settleConfirm } from '../../stores/ui.js'
</script>

<template>
    <div v-if="confirmState.visible" class="modal">
        <div class="modal-backdrop" @click="settleConfirm(false)"></div>
        <div class="modal-content" style="width: 360px; max-width: 85vw">
            <div class="modal-header">
                <h2>{{ confirmState.title }}</h2>
            </div>
            <div class="modal-body" style="margin-bottom: 16px; color: var(--text-secondary); font-size: 14px">
                {{ confirmState.message }}
            </div>
            <div class="modal-footer">
                <button class="btn-cancel" @click="settleConfirm(false)">取消</button>
                <button class="btn-primary" style="margin-left: 12px" @click="settleConfirm(true)">确定</button>
            </div>
        </div>
    </div>
</template>
