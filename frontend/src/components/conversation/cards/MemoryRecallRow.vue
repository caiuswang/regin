<script setup>
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../../ui/Button.vue'

// memory.recall row: the <recalled_experience> block regin injected into
// this prompt. The compact row shows how many memories were recalled and
// their titles as chips; a `block` toggle reveals the exact injected text
// inline (it's what the model actually received). Selecting the row also
// opens the full per-hit list in the Span details side panel.
//
// Layout caveat mirrors RuleCheckRow: the text content sits in ONE flex
// child so drag-selection copy doesn't inject stray newlines between
// flex items.
const props = defineProps({
  span: { type: Object, required: true },
  selectedSpan: { type: Object, default: null },
})
const emit = defineEmits(['activate'])
const { t } = useI18n()

const expanded = ref(false)
const hits = computed(() => props.span.attributes?.hits || [])
const hitCount = computed(() =>
  props.span.attributes?.hit_count ?? hits.value.length)
const block = computed(() => props.span.attributes?.block || '')
// A routed authoritative topic, when the prompt matched one. May be the
// only thing injected (topic-only route → hit_count 0).
const topic = computed(() => props.span.attributes?.topic || null)
// A `memory.recall` span marked source='skill_experience' is the
// <skill_experience> block injected for an invoked skill — labelled
// distinctly from generic recalled experience.
const isSkill = computed(() =>
  props.span.attributes?.source === 'skill_experience')
const skillId = computed(() => props.span.attributes?.skill_id || '')

function hitTitle(h) {
  const kind = h.kind || t('sessions.memory_recall_row.memory')
  return h.score != null ? t('sessions.memory_recall_row.hit_scored', { kind, score: h.score }) : kind
}

function onRowClick() {
  if (typeof window !== 'undefined') {
    const sel = window.getSelection?.()
    if (sel && sel.toString().length > 0) return
  }
  emit('activate', props.span)
}

// Reveal the injected text inline. Also fire `activate` so the lazy
// content fetch hydrates `block` if this span hasn't been selected yet.
function toggleBlock(e) {
  e.stopPropagation()
  expanded.value = !expanded.value
  if (expanded.value && !block.value) emit('activate', props.span)
}
</script>

<template>
  <div>
    <div
      tabindex="0"
      class="flex items-baseline gap-[9px] text-xs cursor-pointer rounded-lg border border-transparent px-2.5 py-[5px] hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-blue-500"
      :class="selectedSpan && selectedSpan.span_id === span.span_id ? 'event-selected' : ''"
      @click="onRowClick"
    >
      <span
        class="text-[12.5px] font-semibold shrink-0"
        :class="isSkill ? 'text-emerald-700' : 'text-fuchsia-700'"
      >{{ isSkill ? t('sessions.memory_recall_row.skill_experience') : t('sessions.memory_recall_row.recall') }}</span>
      <div class="flex-1 min-w-0 truncate cursor-text select-text whitespace-nowrap text-[12.5px]">
        <span
          v-if="isSkill && skillId"
          class="font-mono text-[10px] text-emerald-700 bg-emerald-50 border border-emerald-200 px-1 rounded"
        >{{ skillId }}</span>
        {{ ' ' }}<span class="text-slate-500">{{ t('sessions.memory_recall_row.memories', { n: hitCount }, hitCount) }}</span>
        {{ ' ' }}<span
          v-if="topic"
          class="font-mono text-[10px] text-indigo-700 bg-indigo-50 border border-indigo-200 px-1 rounded"
          :title="topic.label || ''"
        >{{ t('sessions.memory_recall_row.topic', { id: topic.id }) }}</span>
        {{ ' ' }}<template v-for="(h, i) in hits" :key="i"
          ><span
            class="font-mono text-[10px] text-fuchsia-700 bg-fuchsia-50 border border-fuchsia-200 px-1 rounded"
            :title="hitTitle(h)"
          >{{ h.title || h.kind || t('sessions.memory_recall_row.memory') }}</span>{{ ' ' }}</template>
      </div>
      <Button
        variant="ghost"
        size="sm"
        class="font-mono text-[10.5px] text-slate-400 shrink-0 hover:bg-transparent hover:text-slate-600"
        :title="expanded ? t('sessions.memory_recall_row.hide_block') : t('sessions.memory_recall_row.show_block')"
        @click="toggleBlock"
      >{{ expanded ? t('sessions.memory_recall_row.block_open') : t('sessions.memory_recall_row.block_closed') }}</Button>
    </div>
    <pre
      v-if="expanded"
      class="mt-1 ml-2.5 mb-1 p-2 text-[11px] leading-snug bg-slate-50 border border-slate-200 rounded-lg whitespace-pre-wrap break-words text-slate-700 max-h-80 overflow-auto select-text"
    >{{ block || t('sessions.memory_recall_row.block_not_loaded') }}</pre>
  </div>
</template>
