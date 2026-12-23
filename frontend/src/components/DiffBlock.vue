<script setup>
import { computed } from 'vue'
import { diffLanguage } from '../utils/diffLanguage'
import hljs from 'highlight.js/lib/common'
// Side-effect import: hljs CSS classes (.hljs-keyword, .hljs-string, …)
// gain colors. Loaded globally so the diff renders against the dark
// slate-900 card the parent wraps it in.
import 'highlight.js/styles/github-dark.css'

const props = defineProps({
  diff: { type: String, required: true },
  filePath: { type: String, default: '' },
  // Presentation reader: number the lines and drop the height cap, because the
  // reader's own body is the scroll region — a second capped scroller inside
  // it traps the wheel halfway down a long hunk.
  numbered: { type: Boolean, default: false },
  flush: { type: Boolean, default: false },
})

const language = computed(() => diffLanguage(props.filePath || '', props.diff || ''))

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, m => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[m]))
}

function highlightCode(code) {
  if (!code) return ''
  try {
    if (language.value) {
      return hljs.highlight(code, { language: language.value, ignoreIllegals: true }).value
    }
    return hljs.highlightAuto(code).value
  } catch {
    return escapeHtml(code)
  }
}

// Each line gets a kind that drives both the prefix gutter and the
// background tint. `add`/`del` are the only kinds that highlight code
// — `hunk` headers and metadata stay unstyled so they don't compete
// for attention with the actual change.
const lines = computed(() => {
  return (props.diff || '').split('\n').map((raw, i) => {
    const num = String(i + 1).padStart(3, ' ')
    if (!raw.length) return { num, kind: 'ctx', prefix: ' ', html: '' }
    const c = raw[0]
    // `\` lines like "\ No newline at end of file" are diff metadata.
    if (c === '@') return { num, kind: 'hunk', prefix: '', html: escapeHtml(raw) }
    if (c === '\\') return { num, kind: 'meta', prefix: '', html: escapeHtml(raw) }
    if (c === '+') return { num, kind: 'add', prefix: '+', html: highlightCode(raw.slice(1)) }
    if (c === '-') return { num, kind: 'del', prefix: '-', html: highlightCode(raw.slice(1)) }
    return { num, kind: 'ctx', prefix: ' ', html: highlightCode(raw.slice(1)) }
  })
})
</script>

<template>
  <pre
    class="diff-block text-[12px] font-mono leading-snug overflow-auto py-2"
    :class="flush ? '' : 'max-h-[32rem]'"
  ><span
    v-for="(line, lineNo) in lines"
    :key="lineNo"
    class="block px-3"
    :class="{
      'bg-emerald-500/10 text-emerald-100': line.kind === 'add',
      'bg-red-500/10 text-red-100': line.kind === 'del',
      'text-cyan-300': line.kind === 'hunk',
      'text-slate-400': line.kind === 'meta',
      'text-slate-300': line.kind === 'ctx',
    }"
  ><span
      v-if="numbered"
      class="select-none mr-2 inline-block text-right text-slate-500 tabular-nums"
    >{{ line.num }}</span><span class="select-none mr-2 w-3 inline-block text-center" :class="{
      'text-emerald-300/70': line.kind === 'add',
      'text-red-300/70': line.kind === 'del',
      'text-slate-500': line.kind === 'ctx',
    }">{{ line.prefix }}</span><span v-html="line.html || '&nbsp;'"></span></span></pre>
</template>

<style scoped>
/* Push hljs colors slightly toward the line's tint so highlighted
   tokens still read as "added" or "removed" instead of looking like
   stray editor chrome. */
.diff-block :deep(.hljs-comment),
.diff-block :deep(.hljs-quote) { font-style: italic; }
</style>
