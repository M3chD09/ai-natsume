<script setup>
import Live2DStage from './components/Live2DStage.vue'
import ChatPanel from './components/chat/ChatPanel.vue'
import SettingsModal from './components/modals/SettingsModal.vue'
import SetupWizardModal from './components/modals/SetupWizardModal.vue'
import PersonalityModal from './components/modals/PersonalityModal.vue'
import ImageViewer from './components/modals/ImageViewer.vue'
import ConfirmDialog from './components/modals/ConfirmDialog.vue'
</script>

<template>
    <div id="app">
        <Live2DStage />
        <ChatPanel />
    </div>

    <!-- 弹窗层 -->
    <SettingsModal />
    <SetupWizardModal />
    <PersonalityModal />
    <ImageViewer />
    <ConfirmDialog />
</template>
