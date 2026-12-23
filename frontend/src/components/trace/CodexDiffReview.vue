<script setup>
import { computed, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { RouterLink, useRouter } from 'vue-router'
import api from '../../api'
import { diffModes } from '../../utils/codexDiff'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import CodexDiffFiles from './CodexDiffFiles.vue'
import CodexDiffCode from './CodexDiffCode.vue'

const props = defineProps({
  traceId: { type: String, required: true },
  pageQuery: Object,
})
const scope = defineModel('scope', { type: String, required: true })
const { t } = useI18n()
const label = (key, params) => t(`sessions.changes.${key}`, params)
const router = useRouter()
const initial = props.pageQuery
const mode = ref(diffModes.includes(initial?.mode) ? initial.mode : 'unified')
const tree = ref(initial?.files !== 'list')
const wrap = ref(initial?.wrap === '1')
const listing = shallowRef(null)
const detail = shallowRef(null)
const selectedId = ref(initial?.entry ?? null)
const showList = ref(false)
const revision = ref(0)
const selected = computed(() => listing.value?.entries?.find(row => row.id === selectedId.value))
const empty = computed(() => detail.value?.state === 'text' && !detail.value.diff)
const singleSide = computed(() => ['add', 'untracked', 'delete'].includes(selected.value?.op))
const path = row => row.to ? `${row.path} → ${row.to}` : row.path

const pageLink = computed(() => ({
  name: 'codex-changes',
  params: { id: props.traceId },
  query: {
    scope: scope.value, entry: selectedId.value ?? undefined, mode: mode.value,
    wrap: wrap.value ? '1' : undefined, files: tree.value ? undefined : 'list',
  },
}))
if (initial) watch(pageLink, link => router.replace(link))

async function read(scope, id) {
  const query = new URLSearchParams({ scope })
  if (id) query.set('id', id)
  try {
    return await api.get(`/sessions/${encodeURIComponent(props.traceId)}/changes?${query}`)
  } catch (error) {
    return { reason: id && error.status === 404 ? 'expired' : 'unreadable' }
  }
}

watch([scope, revision], async ([current], [previous], onCleanup) => {
  let active = true
  onCleanup(() => { active = false })
  listing.value = null
  if (previous && current !== previous) {
    selectedId.value = null
    showList.value = false
  }
  const result = await read(current)
  if (!active) return
  listing.value = result
  if (!selected.value) selectedId.value = result.entries?.[0]?.id ?? null
}, { immediate: true, flush: 'sync' })

watch(selected, async (entry, _, onCleanup) => {
  detail.value = null
  if (!entry) return
  let active = true
  onCleanup(() => { active = false })
  const result = await read(scope.value, entry.id)
  if (active) detail.value = result
}, { flush: 'sync' })

const status = computed(() => {
  if (!listing.value) return 'loading'
  if (listing.value.reason) return listing.value.reason
  if (listing.value.entries.length) return null
  if (listing.value.partial) return 'partial'
  return scope.value === 'workspace' ? 'clean' : 'empty'
})
</script>

<template>
  <div class="flex flex-wrap items-center gap-2 mb-3">
    <Button v-for="key in ['session', 'workspace']" :key="key" size="sm"
      :variant="scope === key ? 'secondary' : 'ghost'" :aria-pressed="scope === key"
      :data-testid="'diff-' + key" @click="scope = key">{{ label(key) }}</Button>
    <span v-if="listing?.entries && status !== 'partial'">
      {{ label(scope === 'workspace' ? 'files' : 'patches', { n: listing.entries.length }) }}
    </span>
    <Button v-if="!pageQuery" :as="RouterLink" :to="pageLink" target="_blank" rel="noopener" :aria-label="label('new_tab')"
      size="sm" variant="ghost" class="ml-auto" data-testid="diff-open-page">
      <Icon name="external-link" :size="14" />{{ label('new_tab') }}
    </Button>
    <Button size="sm" :class="{ 'ml-auto': pageQuery }" data-testid="diff-refresh" @click="revision++">
      {{ label('refresh') }}
    </Button>
  </div>
  <p v-if="status" role="status" class="py-8 text-center">{{ label(status) }}</p>
  <template v-else>
    <p v-if="listing.partial" role="status" class="mb-2 text-amber-700">{{ label('partial') }}</p>
    <div class="grid md:grid-cols-[minmax(0,1fr)_minmax(0,3fr)] gap-3 grid-rows-1"
      :class="empty ? 'max-h-[55dvh]' : pageQuery ? 'flex-1 min-h-48' : 'h-[55dvh]'">
      <CodexDiffFiles v-model:tree="tree" :entries="listing.entries" :selected-id="selectedId"
        class="md:block" :class="{ hidden: !showList }" @select="selectedId = $event; showList = false" />
      <section v-if="selected" class="min-h-0 min-w-0 flex-col gap-2 md:flex" :class="showList ? 'hidden' : 'flex'">
        <Button class="md:hidden self-start shrink-0" size="sm" :aria-label="label('back')" data-testid="diff-back" @click="showList = true">
          <Icon name="chevron-left" :size="14" />{{ label('back') }}
        </Button>
        <div data-testid="diff-path" class="shrink-0 [overflow-wrap:anywhere] overflow-auto max-h-1/3">
          {{ label(selected.op) }} · {{ path(selected) }}
          <span v-if="selected.event?.commit" :title="selected.event.commit"> · {{ label('commit', { id: selected.event.commit.slice(0, 8) }) }}</span>
          <span v-if="selected.event"> · {{ label('turn', { id: selected.event.turn_id }) }}</span>
        </div>
        <p v-if="empty" class="text-fg-muted" role="status">{{ label('empty_file') }} · +0 / −0</p>
        <template v-else-if="detail?.state === 'text'">
          <div class="flex shrink-0 flex-wrap items-center gap-2">
            <span class="font-mono tabular-nums mr-auto">+{{ detail.added }} / −{{ detail.removed }}</span>
            <div role="group" :aria-label="label('layout')" class="flex flex-wrap gap-1">
              <Button v-for="key in diffModes" :key="key" size="sm" :data-testid="'diff-' + key"
                :variant="mode === key ? 'secondary' : 'ghost'" :aria-pressed="mode === key"
                @click="mode = key">{{ label(key) }}</Button>
            </div>
            <Button size="sm" :variant="wrap ? 'secondary' : 'ghost'" :aria-pressed="wrap"
              data-testid="diff-wrap" @click="wrap = !wrap">{{ label('wrap') }}</Button>
          </div>
          <CodexDiffCode :diff="detail.diff" :file-path="selected.to || selected.path" :mode="mode"
            :single-side="singleSide" :wrap="wrap" class="code-surface bg-slate-900 rounded-md min-h-0" />
        </template>
        <p v-else role="status">{{ label(detail?.reason || detail?.state || 'loading') }}</p>
      </section>
    </div>
  </template>
</template>
