<script setup>
/** 右侧聊天面板骨架：工具栏 + 消息列表 + 输入区 */
import ChatToolbar from './ChatToolbar.vue'
import MessageList from './MessageList.vue'
import InputArea from './InputArea.vue'
import DrawDialog from './DrawDialog.vue'
</script>

<template>
    <div id="chat-panel">
        <ChatToolbar />
        <MessageList />
        <InputArea>
            <DrawDialog />
        </InputArea>
    </div>
</template>
