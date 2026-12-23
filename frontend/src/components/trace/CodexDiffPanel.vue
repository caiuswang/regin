<script setup>
import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { getTraceScroller } from '../../utils/traceScroller'
import api from '../../api'
import Button from '../ui/Button.vue'
import Dialog from '../ui/Dialog.vue'
import DiffBlock from '../DiffBlock.vue'

const props = defineProps({ traceId: { type: String, required: true } })
const emit = defineEmits(['close'])
const reader = getTraceScroller()
const position = reader.scrollTop

function close() {
  emit('close')
  nextTick(() => { reader.scrollTop = position })
}

const { t } = useI18n()
const label = (key, params) => t(`sessions.changes.${key}`, params)
const scope = ref('workspace')
const listing = shallowRef(null)
const detail = shallowRef(null)
const selectedId = ref(null)
const showList = ref(false)
const revision = ref(0)
const selected = computed(() => listing.value?.entries?.find(row => row.id === selectedId.value))
const path = row => row.to ? `${row.path} → ${row.to}` : row.path

async function read(scope, id) {
  const query = new URLSearchParams({ scope })
  if (id) query.set('id', id)
  try {
    return await api.get(`/sessions/${props.traceId}/changes?${query}`)
  } catch (error) {
    return { reason: id && error.status === 404 ? 'expired' : 'unreadable' }
  }
}

watch([scope, revision], async ([current], [previous], onCleanup) => {
  let active = true
  onCleanup(() => { active = false })
  listing.value = null
  if (current !== previous) {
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
  <Dialog open wide :title="label('title')" :description="label(scope + '_hint')"
    data-testid="diff-panel" @open-auto-focus="$event.target.focus()"
    @keydown.esc.stop.prevent="close()" @update:open="!$event && close()">
    <div class="flex flex-wrap items-center gap-2 mb-3">
      <Button v-for="key in ['workspace', 'session']" :key="key" size="sm"
        :variant="scope === key ? 'secondary' : 'ghost'" :aria-pressed="scope === key"
        :data-testid="'diff-' + key" @click="scope = key">{{ label(key) }}</Button>
      <span v-if="listing?.entries && status !== 'partial'">
        {{ label(scope === 'workspace' ? 'files' : 'patches', { n: listing.entries.length }) }}
      </span>
      <Button size="sm" class="ml-auto" data-testid="diff-refresh" @click="revision++">
        {{ label('refresh') }}
      </Button>
    </div>
    <p v-if="status" role="status" class="py-8 text-center">{{ label(status) }}</p>
    <template v-else>
      <p v-if="listing.partial" role="status" class="mb-2 text-amber-700">{{ label('partial') }}</p>
      <div class="grid md:grid-cols-[minmax(0,1fr)_minmax(0,3fr)] gap-3 h-[55dvh] grid-rows-1">
        <div class="min-w-0 overflow-y-auto md:block" :class="{ hidden: !showList }">
          <Button variant="ghost" v-for="row in listing.entries" :key="row.id" type="button"
            class="block w-full h-auto whitespace-normal text-left p-2 [overflow-wrap:anywhere]"
            :class="{ 'bg-surface-3 font-semibold': selectedId === row.id }"
            :aria-pressed="selectedId === row.id" data-testid="diff-entry"
            @click="selectedId = row.id; showList = false">
            <span class="block text-xs text-fg-muted">{{ label(row.op) }}
              <template v-if="row.event"> · {{ label('turn', { id: row.event.turn_id }) }}</template>
            </span>
            {{ path(row) }}
          </Button>
        </div>
        <section v-if="selected" class="min-w-0 flex-col gap-2 md:flex" :class="showList ? 'hidden' : 'flex'">
          <Button class="md:hidden self-start" size="sm" data-testid="diff-back" @click="showList = true">
            ← {{ label('back') }}
          </Button>
          <div class="[overflow-wrap:anywhere] overflow-auto max-h-1/3">
            {{ label(selected.op) }} · {{ path(selected) }}
            <span v-if="selected.event"> · {{ label('turn', { id: selected.event.turn_id }) }}</span>
          </div>
          <template v-if="detail?.state === 'text'">
            <div class="font-mono tabular-nums">+{{ detail.added }} / −{{ detail.removed }}</div>
            <DiffBlock :diff="detail.diff" :file-path="selected.to || selected.path" flush
              class="code-surface bg-slate-900 rounded-md min-h-0" />
          </template>
          <p v-else role="status">{{ label(detail?.reason || detail?.state || 'loading') }}</p>
        </section>
      </div>
    </template>
  </Dialog>
</template>
