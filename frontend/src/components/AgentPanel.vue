<template>
  <section id="agent" class="agent-panel" aria-label="旅行助手" :inert="!open">
    <header>
      <strong>旅行对话</strong>
      <span class="day-context">第 {{ dayNumber }} 天</span>
      <button id="agent-close" type="button" class="thread-close" aria-label="关闭旅行对话" @click="emit('close')">×</button>
    </header>
    <button v-if="place" class="place-chip" type="button" :title="place" aria-label="取消关联选中地点" @click="emit('clear-place')">这里 · {{ place }} ×</button>
    <div id="agent-messages" ref="scroller" class="messages" role="log" aria-label="对话记录">
      <p v-if="!messages.length" class="empty">行程已准备好。你可以问附近有什么推荐，或告诉我想怎么调整。</p>
      <div v-for="(item, index) in messages" :key="index" class="message" :class="item.role">
        <strong v-if="item.role === 'assistant'" class="author">旅行助手</strong>
        <div class="bubble">{{ item.content }}</div>
        <small v-if="item.role === 'assistant' && item.actions?.length">已查询：{{ formatActions(item.actions) }}</small>
        <small v-if="item.role === 'assistant' && item.changed" class="updated">行程已更新</small>
      </div>
      <p v-if="loading" class="thinking"><span></span>正在判断需求并核实地点…</p>
      <slot />
    </div>
    <div v-if="!messages.length" class="prompts">
      <button v-for="prompt in prompts" :key="prompt" type="button" :disabled="disabled" @click="emit('send', prompt)">{{ prompt }}</button>
    </div>
    <form class="compose" @submit.prevent="emit('send')">
      <label class="sr-only" for="agent-input">对旅行助手说</label>
      <textarea id="agent-input" :value="modelValue" rows="2" maxlength="1500" :disabled="disabled"
        placeholder="继续问推荐，或说说想改哪里…" @input="emit('update:modelValue', ($event.target as HTMLTextAreaElement).value)"
        @keydown.enter.exact="sendOnEnter"></textarea>
      <button type="submit" :disabled="disabled || !modelValue.trim()">{{ loading ? '处理中' : '发送' }} <span aria-hidden="true">↑</span></button>
    </form>
  </section>
</template>

<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import type { ChatTurn } from '@/types'

type AgentMessage = ChatTurn & { actions?: string[]; changed?: boolean }
const props = defineProps<{
  place?: string; messages: AgentMessage[]; loading: boolean; disabled: boolean; prompts: string[]
  formatActions: (actions: string[]) => string; modelValue: string; open: boolean; dayNumber: number
}>()
const emit = defineEmits<{ send: [preset?: string]; close: []; 'clear-place': []; 'update:modelValue': [value: string] }>()
const scroller = ref<HTMLElement | null>(null)

function sendOnEnter(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  if (!props.disabled && props.modelValue.trim()) emit('send')
}

async function scrollToEnd() {
  await nextTick()
  scroller.value?.scrollTo({ top: scroller.value.scrollHeight, behavior: 'instant' })
}
watch(() => [props.messages.length, props.loading, props.open], scrollToEnd)
defineExpose({ scrollToEnd })
</script>

<style scoped>
.agent-panel { display: flex; flex-direction: column; min-height: 0; height: 100%; color: var(--color-text); }
header { display: flex; align-items: center; gap: 9px; padding: 0 0 14px; }
header strong { font-size: 16px; }
.day-context { margin-left: auto; padding: 3px 8px; border-radius: 7px; background: var(--agent-tint); color: var(--agent-ink); font-size: 11px; }
.thread-close { display: grid; place-items: center; width: 34px; height: 34px; padding: 0; border: 0; border-radius: 50%; background: var(--color-subtle); color: var(--color-text); font: inherit; font-size: 22px; line-height: 1; cursor: pointer; }
.place-chip { max-width: 100%; align-self: flex-start; margin-bottom: 10px; padding: 6px 10px; border-radius: 12px; background: var(--agent-tint); color: var(--agent-ink); border: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; cursor: pointer; }
.messages { flex: 1; overflow-y: auto; min-height: 0; padding: 0 3px 12px; display: flex; flex-direction: column; gap: 17px; overscroll-behavior: contain; }
.empty { color: var(--color-muted); font-size: 13px; line-height: 1.7; margin: 0; }
.message { display: flex; flex-direction: column; gap: 4px; max-width: 93%; }
.message.user { align-self: flex-end; align-items: flex-end; }
.author { font-size: 12px; color: var(--agent-ink); }
.bubble { font-size: 14px; line-height: 1.65; white-space: pre-wrap; overflow-wrap: anywhere; }
.message.user .bubble { padding: 10px 13px; border-radius: 12px 12px 3px 12px; background: var(--agent-tint); }
.message small { font-size: 11px; color: var(--color-muted); }
.message .updated { color: var(--color-success, var(--color-text)); }
.thinking { font-size: 12px; color: var(--color-muted); margin: 0; }
.thinking span { display: inline-block; width: 6px; height: 6px; margin-right: 7px; border-radius: 50%; background: currentColor; }
.prompts { display: flex; flex-wrap: wrap; gap: 6px; padding: 8px 0; }
.prompts button { border: 1px solid var(--color-border); background: var(--color-surface); color: var(--color-text); border-radius: 8px; padding: 5px 8px; font: inherit; font-size: 12px; cursor: pointer; }
.prompts button:disabled { opacity: .5; cursor: not-allowed; }
.compose { display: flex; align-items: flex-end; gap: 6px; padding: 9px; border: 1px solid var(--color-border); border-radius: 14px; background: var(--color-surface); }
.compose:focus-within { border-color: var(--agent-ink); }
.compose textarea { flex: 1; min-width: 0; resize: none; border: 0; outline: 0; padding: 6px; font: inherit; font-size: 14px; background: transparent; color: var(--color-text); }
.compose textarea::placeholder { color: var(--color-muted); }
.compose button { border: 0; border-radius: 8px; padding: 8px 10px; background: var(--agent-action); color: #fff; white-space: nowrap; cursor: pointer; font: inherit; font-size: 13px; }
.compose button:disabled { background: var(--color-subtle); color: var(--color-muted); cursor: not-allowed; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
@media (max-width: 1023px) {
  header { padding: 0 0 6px; }
  header strong { font-size: 13px; }
  .compose textarea { font-size: 16px; }
}
</style>
