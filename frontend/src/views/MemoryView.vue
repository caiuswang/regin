<script setup>
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { enumLabel } from '../utils/enumLabel.js'
import api from '../api'
import { useBreakpoint } from '../composables/useBreakpoint'
import { useConfirm } from '../composables/useConfirm'
import { useResizablePanel } from '../composables/useResizablePanel'
import { usePage } from '../composables/usePage'
import { useTabRoute } from '../composables/useTabRoute'
import { formatReflectSummary } from '../utils/reflectSummary'
import Card from '../components/Card.vue'
import PageControls from '../components/PageControls.vue'
import Button from '../components/ui/Button.vue'
import Select from '../components/ui/Select.vue'
import Tabs from '../components/ui/Tabs.vue'
import MemoryCategoryBar from '../components/memory/MemoryCategoryBar.vue'
import MemoryList from '../components/memory/MemoryList.vue'
import MemoryDetail from '../components/memory/MemoryDetail.vue'
import MemoryTopics from '../components/memory/MemoryTopics.vue'
import MemoryTopicFeedback from '../components/memory/MemoryTopicFeedback.vue'
import TopicRoutePlayground from '../components/memory/TopicRoutePlayground.vue'
import MemoryTaxonomy from '../components/memory/MemoryTaxonomy.vue'
import MemoryWikiRecalls from '../components/memory/MemoryWikiRecalls.vue'
import MemoryDoctor from '../components/memory/MemoryDoctor.vue'

const i18n = useI18n()
const { t } = i18n
const { confirm } = useConfirm()
const { isMdUp } = useBreakpoint()
const { width: listWidth, onResizeStart, onResizeKey } =
  useResizablePanel('regin_memory_list_width', { min: 200, max: 640, def: 288 })

const activeCategory = ref('all')
const query = ref('')
const searchDraft = ref('')
const sortKey = ref('recent')
const SORT_OPTIONS = computed(() => [
  { value: 'recent', label: t('guidance.memory_view.sort.recent') },
  { value: 'recalled', label: t('guidance.memory_view.sort.recalled') },
  { value: 'least_recalled', label: t('guidance.memory_view.sort.least_recalled') },
])
const scope = ref('')
const includeTests = ref(false)

// Three domain-coherent tabs replace the single long scroll: browse/manage,
// topic clustering + routing, and recall-ranking tuning.
const activeTab = useTabRoute({ default: 'memories', valid: ['memories', 'topics', 'tree', 'wikis', 'recall', 'doctor'] })
const TABS = computed(() => ['memories', 'topics', 'tree', 'wikis', 'recall', 'doctor']
  .map((value) => ({ value, label: t(`guidance.memory_view.tab.${value}`) })))

const route = useRoute()
const router = useRouter()
// The open memory is the URL's `?id=`, so a link to `/memory?id=<id>` — a
// memory reference's chip — opens it, and the address names what is open.
const MEMORY_ID = /^[\w-]{1,128}$/
const selectedId = computed(() => {
  const id = route.query.id
  return typeof id === 'string' && MEMORY_ID.test(id) ? id : null
})

// Selecting a memory from any tab (topic member, recall hit) jumps to the
// Memories tab so its detail pane is visible — in the same navigation as the
// id, since a second push in the same tick cancels the first. Only the tab
// change is a history step; picking another memory replaces the entry.
function selectMemory(id) {
  const switching = Boolean(id) && activeTab.value !== 'memories'
  if (!switching && (id || null) === selectedId.value) return undefined
  const query = { ...route.query }
  if (id) query.id = id
  else delete query.id
  if (switching) delete query.tab
  return switching ? router.push({ query }) : router.replace({ query })
}

// The page header pins to the top of the scroll area; the list rail pins just
// below it. Header height is dynamic (filters wrap, reflect summary toggles),
// so measure it and feed the offset to the rail's sticky `top`.
const headerEl = ref(null)
const headerH = ref(0)
let headerObserver = null

const reflecting = ref(false)
const lastResult = ref(null)
const reflectSummary = computed(() => (lastResult.value ? formatReflectSummary(lastResult.value) : ''))
const topicsRef = ref(null)
const topicFeedbackRef = ref(null)
const playgroundRef = ref(null)
const taxonomyRef = ref(null)

// Recent-injections 🔍 → load that prompt into the sibling route playground and
// run the preview (the playground scrolls itself into view).
function inspectInPlayground(query) {
  playgroundRef.value?.probe(query)
}
const recallQuery = ref('')
const recallHits = ref(null)

function categoryParams(key) {
  if (key === 'inbox') return { status: 'proposed' }
  if (key === 'retired') return { status: 'retired' }
  if (key.startsWith('kind:')) return { status: 'active', kind: key.slice(5) }
  if (key.startsWith('tier:')) return { status: 'active', tier: key.slice(5) }
  return { status: 'active' }
}

// Offset-limit pagination over /api/memory. `stats` rides back as an extra
// on the same envelope, so the category bar stays in sync per page.
const {
  items: memories, extras, loading: busy,
  page, pageSize, total, pageCount, hasNext, hasPrev,
  load, next, prev, goto, setSize, refresh,
} = usePage({
  path: '/memory',
  size: 50,
  buildQuery: () => ({
    include_tests: String(includeTests.value),
    ...categoryParams(activeCategory.value),
    q: query.value.trim() || undefined,
    scope: scope.value || undefined,
    sort: sortKey.value !== 'recent' ? sortKey.value : undefined,
  }),
})

const stats = computed(() => extras.value.stats || {})

// A filter change resets to page 0 and re-fetches; the selected memory may
// no longer be in scope, so drop the detail pane.
async function applyFilters() {
  selectMemory(null)
  await refresh()
}

function selectCategory(key) {
  activeCategory.value = key
  applyFilters()
}

function onSearch(value) {
  query.value = value
  applyFilters()
}

function clearSearch() {
  searchDraft.value = ''
  onSearch('')
}

function setScope(value) {
  scope.value = value
  applyFilters()
}

function setSort(value) {
  sortKey.value = value
  applyFilters()
}

function toggleTests() {
  includeTests.value = !includeTests.value
  applyFilters()
}

async function runReflect() {
  reflecting.value = true
  try {
    const r = await api.post('/memory/reflect', {})
    lastResult.value = r
  } finally {
    reflecting.value = false
  }
  await load()
  topicsRef.value?.reload()
  topicFeedbackRef.value?.reload()
  taxonomyRef.value?.reload()
}

// The Doctor's "Classify with agent" action: file the unfiled memories under
// authoritative topics, then refresh the census + tree so the orphan count
// drops. No scope — classifies every unfiled memory against the repo taxonomy.
const classifying = ref(false)
async function runClassify() {
  classifying.value = true
  try {
    await api.post('/memory/link-orphans', {})
  } finally {
    classifying.value = false
  }
  await load()
  taxonomyRef.value?.reload()
}

async function runRecall() {
  const q = recallQuery.value.trim()
  if (!q) return
  const data = await api.post('/memory/recall', { query: q, include_tests: includeTests.value })
  recallHits.value = data.hits || []
}

function clearRecall() {
  recallHits.value = null
  recallQuery.value = ''
}

// score_kind is a property of the whole recall (which retrieval path won),
// not per hit — every hit in one recall shares it. Surface it once, explained.
const SCORE_KIND = {
  rerank: 'bg-emerald-100 text-emerald-700',
  rrf: 'bg-blue-100 text-blue-700',
  fts: 'bg-amber-100 text-amber-800',
}
function scoreKindMeta(kind) {
  const cls = SCORE_KIND[kind]
  if (!cls) return { cls: 'bg-slate-100 text-slate-500', label: kind }
  return { cls, label: t(`guidance.memory_view.score_kind.${kind}`) }
}

const KIND_STYLES = {
  lesson: 'bg-violet-100 text-violet-700',
  gotcha: 'bg-amber-100 text-amber-800',
  preference: 'bg-blue-100 text-blue-700',
  fact: 'bg-slate-100 text-slate-600',
  procedure: 'bg-cyan-100 text-cyan-700',
}
const KIND_BAR = {
  lesson: 'bg-violet-400',
  gotcha: 'bg-amber-400',
  preference: 'bg-blue-400',
  fact: 'bg-slate-300',
  procedure: 'bg-cyan-400',
}
function kindCls(kind) {
  return KIND_STYLES[kind] || KIND_STYLES.fact
}
function kindBar(kind) {
  return KIND_BAR[kind] || KIND_BAR.fact
}
function snippet(body) {
  const text = (body || '').replace(/[#*`>_[\]]/g, '').replace(/\s+/g, ' ').trim()
  return text.length > 160 ? `${text.slice(0, 160)}…` : text
}

async function onBulk({ action, ids }) {
  if (action === 'forget') {
    const ok = await confirm(
      t('guidance.memory_view.forget'), t('guidance.memory_view.forget_confirm', { n: ids.length }), true)
    if (!ok) return
  }
  await api.post('/memory/bulk', { action, ids })
  if (ids.includes(selectedId.value)) selectMemory(null)
  await load()
}

onMounted(() => {
  load()
  headerObserver = new ResizeObserver(() => {
    headerH.value = headerEl.value?.offsetHeight || 0
  })
  if (headerEl.value) headerObserver.observe(headerEl.value)
})

onBeforeUnmount(() => headerObserver?.disconnect())
</script>

<template>
  <div>
    <!-- Pinned page header. The scroll container has 1.5rem top padding (1rem
         on mobile); the sticky anchor is pulled up by that amount (-top-6 /
         -top-4) with matching pt so the white background covers the gutter and
         no scrolled content peeks above it. -->
    <div ref="headerEl" class="sticky -top-6 z-20 -mx-8 px-8 pt-6 bg-white border-b border-slate-200 max-md:-top-4 max-md:-mx-4 max-md:px-4 max-md:pt-4">
    <div class="flex flex-wrap items-center gap-3 mb-1">
      <h1 class="text-xl font-semibold text-slate-900">{{ t('guidance.memory_view.title') }}</h1>
      <span class="text-xs text-slate-500 font-mono">{{ t('guidance.memory_view.count', { n: stats.total || 0 }) }}</span>
      <div class="ml-auto flex flex-wrap items-center gap-2">
        <Button
          :variant="includeTests ? 'primary' : 'secondary'"
          size="sm"
          @click="toggleTests"
        >{{ t('guidance.memory_view.include_tests') }}</Button>
      </div>
    </div>
    <i18n-t keypath="guidance.memory_view.intro" tag="p" class="text-sm text-slate-500 mb-3" scope="global">
      <template #code><code class="text-[12px]">send_to_user(type=lesson)</code></template>
    </i18n-t>

    <Tabs v-model="activeTab" :tabs="TABS" variant="underline" class="-mb-px" />
    </div>

    <!-- Memories: browse, search, and manage the store. -->
    <div v-show="activeTab === 'memories'">
    <div class="mt-4 mb-3 space-y-2.5">
      <MemoryCategoryBar
        :stats="stats"
        :active="activeCategory"
        :scope="scope"
        @select="selectCategory"
        @update:scope="setScope"
      />
      <div class="flex flex-wrap items-center gap-2">
        <input
          v-model="searchDraft"
          type="search"
          :placeholder="t('guidance.memory_view.search_placeholder')"
          class="flex-1 max-w-sm min-w-40 text-sm border border-slate-200 rounded-md px-3 py-1.5 focus-visible:outline-2 focus-visible:outline-blue-500"
          @keyup.enter="onSearch(searchDraft)"
          @search="onSearch(searchDraft)"
        />
        <Button variant="secondary" size="sm" @click="onSearch(searchDraft)">{{ t('guidance.memory_view.search') }}</Button>
        <Button v-if="query" variant="secondary" size="sm" @click="clearSearch">{{ t('common.actions.clear') }}</Button>
        <label class="ml-auto flex items-center gap-1.5 text-xs text-slate-500">
          <span class="max-sm:sr-only">{{ t('guidance.memory_view.sort_label') }}</span>
          <Select
            :model-value="sortKey"
            :options="SORT_OPTIONS"
            :aria-label="t('guidance.memory_view.sort_aria')"
            class="text-xs"
            @update:model-value="setSort"
          />
        </label>
      </div>
    </div>

    <div class="flex gap-6 items-start">
      <!-- When a memory is selected the list becomes a fixed, drag-resizable
           rail; otherwise it expands to fill the row. -->
      <div
        :class="selectedId ? 'max-md:hidden relative shrink-0 self-start sticky' : 'flex-1 min-w-0'"
        :style="selectedId && isMdUp ? { width: listWidth + 'px', top: (headerH - 16) + 'px' } : null"
      >
        <!-- When pinned, the rail scrolls its own overflow so a long list stays
             reachable without growing past the viewport. The resize handle is a
             sibling of this scroll box, so it is never clipped by the overflow. -->
        <div
          :class="selectedId ? 'overflow-y-auto pr-1' : ''"
          :style="selectedId ? { maxHeight: `calc(100vh - ${headerH + 40}px)` } : null"
        >
          <MemoryList
            :expanded="!selectedId"
            :memories="memories"
            :selected-id="selectedId"
            :sort="sortKey"
            :busy="busy || reflecting"
            @select="selectMemory"
            @bulk="onBulk"
          />
          <PageControls
            v-if="total > 0"
            class="mt-2 rounded-md border border-slate-200 overflow-hidden"
            :page="page"
            :page-count="pageCount"
            :total="total"
            :size="pageSize"
            :has-next="hasNext"
            :has-prev="hasPrev"
            :loading="busy"
            @prev="prev"
            @next="next"
            @goto="goto"
            @set-size="setSize"
          />
        </div>
        <!-- Drag handle sitting in the gutter on the rail's right edge. A
             <button> so it's keyboard focusable (←/→ resize). -->
        <Button
          v-if="selectedId"
          variant="ghost"
          class="max-md:hidden absolute top-0 -right-3 w-3 h-full p-0 hover:bg-transparent cursor-col-resize touch-none group z-10 select-none rounded focus-visible:ring-blue-400 focus-visible:ring-offset-0"
          :title="t('guidance.memory_view.resize_title')"
          :aria-label="t('guidance.memory_view.resize_aria')"
          @pointerdown="onResizeStart"
          @keydown="onResizeKey"
        >
          <span class="block mx-auto w-px h-full bg-slate-200 group-hover:bg-blue-400 transition-colors"></span>
        </Button>
      </div>
      <MemoryDetail
        v-if="selectedId"
        class="min-w-0 flex-1 max-md:w-full"
        :memory-id="selectedId"
        @changed="load"
        @navigate="selectMemory"
        @close="selectMemory(null)"
      />
    </div>
    </div>

    <!-- Topics: reflect-synthesised clusters, their routing feedback, and a
         query → route preview. -->
    <div v-show="activeTab === 'topics'" class="pt-4 space-y-8">
      <MemoryTopics ref="topicsRef" @select="selectMemory" />
      <MemoryTopicFeedback ref="topicFeedbackRef" @inspect="inspectInPlayground" />
      <TopicRoutePlayground ref="playgroundRef" />
    </div>

    <!-- Tree: the authoritative topic taxonomy — drill the parent_id tree to a
         node's wiki, source refs, and the memories filed under it. -->
    <div v-show="activeTab === 'tree'" class="pt-4">
      <MemoryTaxonomy ref="taxonomyRef" :scopes="stats.by_scope || {}" @select="selectMemory" />
    </div>

    <!-- Wikis: how often each topic's curated wiki has been consulted
         (distinct-session reads + index_fetch exposure). -->
    <div v-show="activeTab === 'wikis'" class="pt-4">
      <MemoryWikiRecalls />
    </div>

    <!-- Recall: probe what a query surfaces. -->
    <div v-show="activeTab === 'recall'" class="pt-4">
      <div class="flex flex-wrap items-center gap-2 mb-3">
        <input
          v-model="recallQuery"
          type="text"
          :placeholder="t('guidance.memory_view.recall_placeholder')"
          class="flex-1 min-w-48 text-sm border border-slate-200 rounded-md px-3 py-1.5 focus-visible:outline-2 focus-visible:outline-blue-500"
          @keyup.enter="runRecall"
        />
        <Button variant="secondary" size="sm" @click="runRecall">{{ t('guidance.memory_view.recall') }}</Button>
        <Button v-if="recallHits != null" variant="secondary" size="sm" @click="clearRecall">{{ t('common.actions.clear') }}</Button>
      </div>

      <Card v-if="recallHits != null" class="mb-4">
        <div class="p-4">
          <div class="flex flex-wrap items-center gap-2 mb-2">
            <h2 class="text-sm font-semibold text-slate-800">{{ t('guidance.memory_view.recall_results') }}</h2>
            <template v-if="recallHits.length">
              <span
                class="text-[10px] font-semibold uppercase tracking-wider px-1.5 py-0.5 rounded"
                :class="scoreKindMeta(recallHits[0].score_kind).cls"
              >{{ recallHits[0].score_kind }}</span>
              <span class="text-[11px] text-slate-400">{{ scoreKindMeta(recallHits[0].score_kind).label }}</span>
            </template>
          </div>
          <p v-if="!recallHits.length" class="text-sm text-slate-500">{{ t('guidance.memory_view.nothing_matched') }}</p>
          <ul v-else class="space-y-1.5">
            <li v-for="h in recallHits" :key="h.id">
              <Button
                variant="ghost"
                :class="['relative w-full flex flex-col items-stretch gap-0 h-auto pl-3.5 pr-2.5 py-2 text-left font-normal whitespace-normal rounded-md border overflow-hidden transition-all focus-visible:outline-2 focus-visible:outline-blue-500', selectedId === h.id ? 'border-blue-300 bg-blue-50/60 hover:bg-blue-50/60' : 'border-slate-200 bg-white hover:bg-white hover:border-slate-300 hover:shadow-sm']"
                @click="selectMemory(h.id)"
              >
                <span class="absolute inset-y-0 left-0 w-1" :class="kindBar(h.kind)" aria-hidden="true"></span>
                <div class="flex items-center gap-2 mb-0.5">
                  <span
                    class="text-[9px] font-semibold uppercase tracking-wider px-1.5 py-0.5 rounded"
                    :class="kindCls(h.kind)"
                  >{{ enumLabel(i18n, 'memory_kind', h.kind) }}</span>
                  <span class="font-mono tabular-nums text-[10px] text-slate-400">{{ h.score.toFixed(2) }}</span>
                  <span class="text-sm font-medium text-slate-800 truncate">{{ h.title || h.kind }}</span>
                </div>
                <p class="text-xs text-slate-500 leading-snug">{{ snippet(h.body) }}</p>
              </Button>
            </li>
          </ul>
        </div>
      </Card>
    </div>

    <!-- Doctor: store-health census + the reflect pipeline console — the
         operate side of the store, folded in from the old standalone page. -->
    <div v-show="activeTab === 'doctor'" class="pt-4">
      <p v-if="reflectSummary" class="text-xs text-slate-500 font-mono mb-3">{{ reflectSummary }}</p>
      <MemoryDoctor
        :stats="stats"
        :reflecting="reflecting"
        :classifying="classifying"
        :last-result="lastResult"
        @reflect="runReflect"
        @classify="runClassify"
      />
    </div>
  </div>
</template>
