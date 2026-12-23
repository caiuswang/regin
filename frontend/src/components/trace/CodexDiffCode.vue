<script setup>
import { computed, h } from 'vue'
import DiffBlock from '../DiffBlock.vue'
import { diffRows } from '../../utils/codexDiff'
import { diffLanguage } from '../../utils/diffLanguage'
import { inlineTokens, tokens } from '../../utils/diffTokens'

const props = defineProps({
  diff: { type: String, required: true },
  filePath: { type: String, required: true },
  mode: { type: String, required: true },
  singleSide: Boolean,
  wrap: Boolean,
})
const split = computed(() => props.mode === 'split' && !props.singleSide)
const rows = computed(() => {
  const language = diffLanguage(props.filePath, props.diff)
  return diffRows(props.diff).map(row => {
    if (row.context != null) row.context = tokens(row.context, language)
    else if (row.meta == null && !split.value) row.parts = inlineTokens(row, language)
    else {
      if (row.before) row.before.tokens = tokens(row.before.text, language)
      if (row.after) row.after.tokens = tokens(row.after.text, language)
    }
    return row
  })
})
const spacing = computed(() => props.wrap ? 'whitespace-pre-wrap [overflow-wrap:anywhere]' : 'whitespace-pre')
const CodeTokens = ({ parts }) => parts.map(({ text, classes }) => classes ? h('span', { class: classes }, text) : text)
</script>

<template>
  <DiffBlock v-if="mode === 'unified' || (mode === 'split' && singleSide)"
    :diff="diff" :file-path="filePath" flush class="grid content-start"
    :class="[spacing, wrap ? 'grid-cols-1' : 'grid-cols-[minmax(max-content,1fr)]']" />
  <div v-else class="diff-block overflow-auto py-2 text-xs font-mono text-slate-300" :class="spacing">
    <div class="grid min-w-full" :class="{ 'w-max': !wrap, 'grid-cols-2': split }">
      <template v-for="(row, i) in rows" :key="i">
        <div v-if="row.meta != null" class="col-span-full px-3 text-cyan-300">{{ row.meta }}</div>
        <template v-else-if="row.context != null">
          <div v-for="side in split ? 2 : 1" :key="side" class="px-3 min-h-4"
            :class="{ 'border-l border-slate-700': side === 2 }">{{ '  ' }}<CodeTokens :parts="row.context" /></div>
        </template>
        <div v-else-if="row.parts" class="px-3">
          <span class="select-none mr-2">{{ row.before && row.after ? '±' : row.before ? '−' : '+' }}</span>
          <template v-for="(part, j) in row.parts" :key="j">
            <del v-if="part.removed" class="bg-red-500/30 text-red-100"><CodeTokens :parts="part.tokens" /></del>
            <ins v-else-if="part.added" class="bg-emerald-500/30 text-emerald-100 no-underline"><CodeTokens :parts="part.tokens" /></ins>
            <CodeTokens v-else :parts="part.tokens" />
          </template>
          <div v-if="row.before?.note" class="text-red-200">− {{ row.before.note }}</div>
          <div v-if="row.after?.note" class="text-emerald-200">+ {{ row.after.note }}</div>
        </div>
        <template v-else>
          <div class="px-3" :class="{ 'bg-red-500/10 text-red-100': row.before }">
            <template v-if="row.before">− <CodeTokens :parts="row.before.tokens" /><div v-if="row.before.note">{{ row.before.note }}</div></template>
          </div>
          <div class="px-3 border-l border-slate-700" :class="{ 'bg-emerald-500/10 text-emerald-100': row.after }">
            <template v-if="row.after">+ <CodeTokens :parts="row.after.tokens" /><div v-if="row.after.note">{{ row.after.note }}</div></template>
          </div>
        </template>
      </template>
    </div>
  </div>
</template>
