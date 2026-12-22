<script setup>
import MarkdownContent from './MarkdownContent.vue'

defineProps({ attributes: { type: Object, required: true } })
</script>

<template>
  <div class="min-w-0 break-words text-sm text-slate-800" data-testid="user-notice-body">
    <div v-if="attributes.user_message_title" class="mb-1 font-semibold">{{ attributes.user_message_title }}</div>
    <MarkdownContent v-if="attributes.user_message" :markdown="attributes.user_message" />
  </div>
</template>
