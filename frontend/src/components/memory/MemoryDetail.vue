<script setup>
import { useI18n } from 'vue-i18n'
import { enumLabel } from '../../utils/enumLabel.js'
import { ref, computed, watch, nextTick } from 'vue'
import api from '../../api'
import { useConfirm } from '../../composables/useConfirm'
import { useFlash } from '../../composables/useFlash'
import MarkdownContent from '../MarkdownContent.vue'
import Button from '../ui/Button.vue'
import CopyId from '../ui/CopyId.vue'
import Icon from '../ui/Icon.vue'
import Select from '../ui/Select.vue'
import { fmtLocalDateTime } from '../../utils/time.js'

const props = defineProps({
  memoryId: { type: String, default: null },
})
const emit = defineEmits(['changed', 'navigate', 'close'])
const i18n = useI18n()
const { t } = i18n
const { confirm } = useConfirm()
const { flash } = useFlash()

const memory = ref(null)
const related = ref(null)
const editing = ref(false)
const form = ref({ title: '', body: '', tags: '' })
const bodyTextarea = ref(null)

// Authoritative-topic ("Filed under") wiring — distinct from the emergent
// related.topics block. The {id,label} catalogue is fetched once and cached;
// linked ids come off the memory itself (authoritative_topics).
const topicNodes = ref([])
const topicLabel = (id) => topicNodes.value.find(t => t.id === id)?.label || id
// Linked node ids come from the /related payload (store.related includes
// `authoritative_topics`); get_dict / the bare memory does not carry them.
const filedUnder = computed(() => related.value?.authoritative_topics || [])
const unfiledOptions = computed(() => topicNodes.value
  .filter(t => !filedUnder.value.includes(t.id))
  .map(t => ({ value: t.id, label: t.label })))
const pickNode = ref('')
const topicBusy = ref(false)

async function loadTopicNodes() {
  if (topicNodes.value.length) return
  try {
    const data = await api.get('/memory/topic-nodes')
    topicNodes.value = data.topics || []
  } catch { topicNodes.value = [] }
}

async function fileUnder() {
  if (!pickNode.value || topicBusy.value) return
  topicBusy.value = true
  try {
    await api.post(`/memory/${memory.value.id}/topics`, { node_id: pickNode.value })
    pickNode.value = ''
    await load(memory.value.id)
    emit('changed')
  } finally {
    topicBusy.value = false
  }
}

async function unfile(nodeId) {
  if (topicBusy.value) return
  topicBusy.value = true
  try {
    await api.del(`/memory/${memory.value.id}/topics/${nodeId}`)
    await load(memory.value.id)
    emit('changed')
  } finally {
    topicBusy.value = false
  }
}

function autosize() {
  const el = bodyTextarea.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${el.scrollHeight}px`
}

watch(() => props.memoryId, (id) => {
  editing.value = false
  memory.value = null
  related.value = null
  pickNode.value = ''
  if (id) { load(id); loadTopicNodes() }
}, { immediate: true })

async function load(id) {
  try {
    const [m, rel] = await Promise.all([
      api.get(`/memory/${id}`),
      api.get(`/memory/${id}/related`),
    ])
    memory.value = m.memory
    related.value = rel
  } catch {
    related.value = { neighbors: [], supersedes: [], superseded_by: null }
  }
}

function startEdit() {
  form.value = {
    title: memory.value.title || '',
    body: memory.value.body,
    tags: (memory.value.tags || []).join(', '),
  }
  editing.value = true
  nextTick(autosize)
}

// A lesson's title is mandatory (it is the one-line rule the tree keys off);
// the server enforces this too, but block it client-side for a clean message.
const titleRequired = computed(() => memory.value?.kind === 'lesson')
const titleMissing = computed(
  () => titleRequired.value && !form.value.title.trim())

async function save() {
  if (titleMissing.value) {
    flash(t('guidance.memory_detail.title_required_msg'))
    return
  }
  await api.patch(`/memory/${memory.value.id}`, {
    title: form.value.title || null,
    body: form.value.body,
    tags: form.value.tags.split(',').map(t => t.trim()).filter(Boolean),
  })
  editing.value = false
  await load(memory.value.id)
  emit('changed')
}

async function approve() {
  await api.post(`/memory/${memory.value.id}/approve`)
  await load(memory.value.id)
  flash(t('guidance.memory_detail.approved'))
  emit('changed')
}

async function retire() {
  await api.post(`/memory/${memory.value.id}/retire`, {})
  await load(memory.value.id)
  flash(t('guidance.memory_detail.retired'))
  emit('changed')
}

async function restore() {
  await api.post(`/memory/${memory.value.id}/restore`)
  await load(memory.value.id)
  flash(t('guidance.memory_detail.restored'))
  emit('changed')
}

async function forget() {
  const ok = await confirm(
    t('guidance.memory_detail.forget'), t('guidance.memory_detail.forget_confirm'), true)
  if (!ok) return
  await api.del(`/memory/${memory.value.id}`)
  emit('changed')
}

function timeLabel(iso) {
  if (!iso) return '—'
  return fmtLocalDateTime(iso, 'long', '—')
}
</script>

<template>
  <section class="flex-1 min-w-0">
    <div v-if="!memory" class="text-slate-400 text-sm py-24 text-center border border-dashed border-slate-200 rounded-xl">
      {{ t('guidance.memory_detail.empty') }}
    </div>
    <article v-else>
      <Button
        variant="link"
        size="sm"
        class="min-h-9 py-2 text-slate-500 hover:text-slate-800 hover:no-underline gap-1 mb-2"
        @click="emit('close')"
      ><Icon name="chevron-left" :size="14" /><span>{{ t('guidance.memory_detail.back') }}</span></Button>

      <div class="flex flex-col min-[1600px]:flex-row gap-8 min-[1600px]:gap-12 items-start">
        <div class="w-full min-[1600px]:flex-1 min-w-0">
          <div class="flex items-center gap-2 mb-3">
            <span class="text-[10px] font-semibold uppercase tracking-wider px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">{{ enumLabel(i18n, 'memory_kind', memory.kind) }}</span>
            <span class="text-[10px] font-mono text-slate-400">{{ enumLabel(i18n, 'memory_tier', memory.tier) }}</span>
            <span
              v-if="memory.status !== 'active'"
              class="text-[10px] font-semibold uppercase tracking-wider px-1.5 py-0.5 rounded bg-amber-100 text-amber-800"
            >{{ enumLabel(i18n, 'memory_status', memory.status) }}</span>
          </div>

          <template v-if="editing">
            <input v-model="form.title" type="text" :placeholder="titleRequired ? t('guidance.memory_detail.title_placeholder_required') : t('guidance.memory_detail.title_placeholder')" :aria-invalid="titleMissing" class="w-full text-sm border rounded-md px-2 py-1 mb-1 focus-visible:outline-2 focus-visible:outline-blue-500" :class="titleMissing ? 'border-red-400' : 'border-slate-200'" />
            <p v-if="titleMissing" class="text-xs text-red-600 mb-2">{{ t('guidance.memory_detail.title_required_msg') }}</p>
            <textarea ref="bodyTextarea" v-model="form.body" rows="12" class="w-full text-sm font-mono border border-slate-200 rounded-md px-2 py-1 mb-2 min-h-[12rem] max-h-[70vh] resize-y overflow-auto focus-visible:outline-2 focus-visible:outline-blue-500" @input="autosize"></textarea>
            <input v-model="form.tags" type="text" :placeholder="t('guidance.memory_detail.tags_placeholder')" class="w-full text-sm border border-slate-200 rounded-md px-2 py-1 mb-2 focus-visible:outline-2 focus-visible:outline-blue-500" />
            <div class="flex gap-3 text-sm">
              <Button variant="link" size="sm" class="font-medium hover:no-underline disabled:opacity-40" :disabled="titleMissing" @click="save">{{ t('common.actions.save') }}</Button>
              <Button variant="link" size="sm" class="text-slate-400 hover:text-slate-700 hover:no-underline" @click="editing = false">{{ t('common.actions.cancel') }}</Button>
            </div>
          </template>
          <template v-else>
            <h2 v-if="memory.title" class="text-xl font-semibold text-slate-900 mb-3 leading-snug">{{ memory.title }}</h2>
            <div class="text-[15px] text-slate-700 leading-7 mb-5">
              <MarkdownContent :markdown="memory.body" />
            </div>
            <div class="flex flex-wrap gap-3 text-sm">
              <Button v-if="memory.status === 'proposed'" variant="link" size="sm" class="font-semibold text-emerald-600 hover:text-emerald-800 hover:no-underline" @click="approve">{{ t('guidance.memory_detail.approve') }}</Button>
              <Button variant="link" size="sm" class="text-slate-500 hover:text-slate-800 hover:no-underline" @click="startEdit">{{ t('common.actions.edit') }}</Button>
              <Button v-if="memory.status === 'active'" variant="link" size="sm" class="text-slate-500 hover:text-slate-800 hover:no-underline" @click="retire">{{ t('guidance.memory_detail.retire') }}</Button>
              <Button v-if="memory.status === 'retired'" variant="link" size="sm" class="font-semibold text-emerald-600 hover:text-emerald-800 hover:no-underline" @click="restore">{{ t('guidance.memory_detail.restore') }}</Button>
              <Button variant="link" size="sm" class="text-slate-400 hover:text-red-600 hover:no-underline" @click="forget">{{ t('guidance.memory_detail.forget') }}</Button>
            </div>
          </template>
        </div>

        <aside class="w-full min-[1600px]:w-72 shrink-0 space-y-5 min-[1600px]:border-l min-[1600px]:border-slate-100 min-[1600px]:pl-6 pt-5 min-[1600px]:pt-0 border-t border-slate-100 min-[1600px]:border-t-0">
          <dl class="text-[11px] text-slate-500 grid grid-cols-[auto_1fr] items-center gap-x-3 gap-y-1">
            <dt class="text-slate-400">{{ t('guidance.memory_detail.meta.id') }}</dt><dd class="min-w-0"><CopyId :value="memory.id" :label="t('guidance.memory_detail.memory_id')" class="-ml-1" /></dd>
            <dt class="text-slate-400">{{ t('guidance.memory_detail.meta.importance') }}</dt><dd class="font-mono tabular-nums">{{ memory.importance.toFixed(2) }}</dd>
            <dt class="text-slate-400">{{ t('guidance.memory_detail.meta.recalled') }}</dt><dd class="font-mono tabular-nums">{{ memory.recall_count }}×</dd>
            <dt class="text-slate-400">{{ t('guidance.memory_detail.meta.scope') }}</dt><dd class="font-mono">{{ memory.scope }}</dd>
            <dt class="text-slate-400">{{ t('guidance.memory_detail.meta.created') }}</dt><dd class="font-mono">{{ timeLabel(memory.created_at) }}</dd>
            <dt class="text-slate-400">{{ t('guidance.memory_detail.meta.updated') }}</dt><dd class="font-mono">{{ timeLabel(memory.updated_at) }}</dd>
          </dl>

          <div v-if="(memory.tags || []).length" class="flex flex-wrap gap-1">
            <span v-for="tag in memory.tags" :key="tag" class="text-[11px] font-mono bg-slate-100 text-slate-500 px-1.5 py-0.5 rounded">#{{ tag }}</span>
          </div>

          <router-link
            v-if="memory.source_trace_id"
            :to="`/trace/sessions/${memory.source_trace_id}${memory.source_span_id ? `?span=${memory.source_span_id}` : ''}`"
            class="inline-flex items-center gap-1 text-xs font-mono text-slate-500 hover:text-blue-600 no-underline rounded focus-visible:outline-2 focus-visible:outline-blue-500"
          ><Icon name="arrow-up-right" :size="13" />{{ t('guidance.memory_detail.source_session') }}</router-link>

          <div v-if="related?.superseded_by">
            <p class="text-[10px] font-semibold uppercase tracking-wider text-slate-400 mb-1">{{ t('guidance.memory_detail.superseded_by') }}</p>
            <Button variant="link" size="sm" class="max-w-full min-w-0 justify-start text-left text-slate-600 hover:text-blue-600 hover:no-underline" @click="emit('navigate', related.superseded_by.id)">
              <span class="truncate">{{ related.superseded_by.title || related.superseded_by.kind }}</span>
            </Button>
          </div>

          <div v-if="related?.supersedes?.length">
            <p class="text-[10px] font-semibold uppercase tracking-wider text-slate-400 mb-1">{{ t('guidance.memory_detail.supersedes') }}</p>
            <ul class="space-y-0.5">
              <li v-for="s in related.supersedes" :key="s.id">
                <Button variant="link" size="sm" class="max-w-full min-w-0 justify-start text-left text-slate-600 hover:text-blue-600 hover:no-underline" @click="emit('navigate', s.id)">
                  <span class="truncate">{{ s.title || s.kind }}</span>
                </Button>
              </li>
            </ul>
          </div>

          <div>
            <p class="text-[10px] font-semibold uppercase tracking-wider text-slate-400 mb-1">{{ t('guidance.memory_detail.filed_under') }}</p>
            <div v-if="filedUnder.length" class="flex flex-wrap gap-1 mb-2">
              <span
                v-for="id in filedUnder" :key="id"
                class="inline-flex items-center gap-1 text-[11px] bg-surface-2 text-fg-muted border border-border-subtle pl-1.5 pr-1 py-0.5 rounded"
              >
                {{ topicLabel(id) }}
                <Button
                  variant="ghost" size="icon"
                  class="h-4 w-4 p-0 text-fg-faint hover:text-danger focus-visible:outline-2 focus-visible:outline-ring focus-visible:outline-offset-1"
                  :disabled="topicBusy"
                  :aria-label="t('guidance.memory_detail.unfile_aria', { topic: topicLabel(id) })"
                  @click="unfile(id)"
                ><Icon name="x" :size="11" /></Button>
              </span>
            </div>
            <p v-else class="text-[11px] text-slate-400 mb-2">{{ t('guidance.memory_detail.not_filed') }}</p>
            <div v-if="unfiledOptions.length" class="flex items-center gap-1.5">
              <Select
                v-model="pickNode"
                :options="unfiledOptions"
                :placeholder="t('guidance.memory_detail.file_placeholder')"
                :disabled="topicBusy"
                class="text-xs h-7 py-0!"
                :aria-label="t('guidance.memory_detail.file_aria')"
              />
              <Button
                variant="secondary" size="sm"
                class="h-7 gap-1 focus-visible:outline-2 focus-visible:outline-blue-500"
                :disabled="!pickNode || topicBusy"
                @click="fileUnder"
              ><Icon name="plus" :size="12" /> <span>{{ t('guidance.memory_detail.file') }}</span></Button>
            </div>
          </div>

          <div v-if="related?.topics?.length">
            <p class="text-[10px] font-semibold uppercase tracking-wider text-slate-400 mb-1">{{ t('guidance.memory_detail.topics_emergent') }}</p>
            <div class="flex flex-wrap gap-1">
              <span v-for="tp in related.topics" :key="tp.id" class="text-[11px] bg-violet-100 text-violet-700 px-1.5 py-0.5 rounded">{{ tp.name }}</span>
            </div>
          </div>

          <div v-if="related?.neighbors?.length">
            <p class="text-[10px] font-semibold uppercase tracking-wider text-slate-400 mb-1">{{ t('guidance.memory_detail.related') }}</p>
            <ul class="space-y-1">
              <li v-for="n in related.neighbors" :key="n.id" class="flex items-baseline gap-2">
                <span class="text-[10px] font-mono tabular-nums text-slate-400 shrink-0">{{ n.similarity.toFixed(2) }}</span>
                <Button variant="link" size="sm" class="flex-1 min-w-0 justify-start text-left text-slate-600 hover:text-blue-600 hover:no-underline" @click="emit('navigate', n.id)">
                  <span class="truncate">{{ n.title || n.kind }}</span>
                </Button>
              </li>
            </ul>
          </div>
        </aside>
      </div>
    </article>
  </section>
</template>
