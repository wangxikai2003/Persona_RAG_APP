<script setup lang="ts">
import { ref } from 'vue';

interface Message {
  role: 'user' | 'assistant';
  content: string;
}

const props = defineProps<{
  title: string;
  seedAssistantMessage: string;
}>();

const messages = ref<Message[]>([{ role: 'assistant', content: props.seedAssistantMessage }]);
const input = ref('');

function sendMessage() {
  if (!input.value.trim()) {
    return;
  }
  messages.value.push({ role: 'user', content: input.value.trim() });
  messages.value.push({
    role: 'assistant',
    content: '已收到。这个问题会转给策略师 Agent 进行补充分析。',
  });
  input.value = '';
}
</script>

<template>
  <aside class="panel agent">
    <div class="agent-header">
      <strong>{{ title }}</strong>
    </div>
    <div class="agent-messages">
      <div v-for="(msg, idx) in messages" :key="idx" class="bubble" :class="msg.role">
        {{ msg.content }}
      </div>
    </div>
    <div class="agent-input">
      <input v-model="input" placeholder="向 Agent 继续提问..." @keydown.enter="sendMessage" />
      <button class="btn primary" @click="sendMessage">发送</button>
    </div>
  </aside>
</template>

<style scoped>
.agent {
  display: grid;
  grid-template-rows: auto 1fr auto;
  min-height: 0;
}

.agent-header {
  padding: 12px;
  border-bottom: 1px solid var(--line);
}

.agent-messages {
  min-height: 0;
  min-width: 0;
  overflow: auto;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  align-items: stretch;
}

.bubble {
  box-sizing: border-box;
  max-width: min(100%, 26rem);
  width: fit-content;
  padding: 10px;
  border-radius: 10px;
  font-size: 13px;
  line-height: 1.45;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.bubble.assistant {
  background: #f3f4f6;
  align-self: flex-start;
  margin-right: auto;
}

.bubble.user {
  background: #111827;
  color: #fff;
  align-self: flex-end;
  margin-left: auto;
}

.agent-input {
  border-top: 1px solid var(--line);
  padding: 12px;
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 8px;
}

input {
  width: 100%;
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 9px 10px;
  font-size: 13px;
}
</style>
