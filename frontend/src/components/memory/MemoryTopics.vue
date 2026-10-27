<script setup>
import { ref, onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import { useClientPage } from '../../composables/useClientPage'
import Button from '../ui/Button.vue'
import PageControls from '../PageControls.vue'

// Named clusters synthesised by reflect. Each card expands to its members;
// clicking a member surfaces it in the parent's detail pane.
const emit = defineEmits(['select'])
const { t } = useI18n()

const topics = ref([])
const expandedId = ref(null)
const members = ref({})
const loading = ref(false)

async function reload() {
  loading.value = true
  try {
    topics.value = (await api.get('/memory/topics')).topics || []
  } finally {
    loading.value = false
  }
}

// Client-side search + paging over the fetched clusters (the API returns a
// bounded list with no offset / `q`).
const {
  query, paged, rawCount, total, page, pageSize, pageCount, hasNext, hasPrev,
  next, prev, goto, setSize,
} = useClientPage(topics, {
  searchText: (t) => `${t.name || ''} ${t.summary || ''}`,
  size: 24,
})

async function toggle(topic) {
  if (expandedId.value === topic.id) {
    expandedId.value = null
    return
  }
  expandedId.value = topic.id
  if (!members.value[topic.id]) {
    const data = await api.get(`/memory/topics/${topic.id}`)
    members.value = { ...members.value, [topic.id]: data.members || [] }
  }
}

function snippet(text) {
  const t = (text || '').replace(/\s+/g, ' ').trim()
  return t.length > 120 ? `${t.slice(0, 120)}…` : t
}

onMounted(reload)
defineExpose({ reload })
</script>

<template>
  <section>
    <div class="flex items-baseline gap-2 mb-1">
      <h2 class="text-sm font-semibold text-slate-800">{{ t('guidance.memory_topics.title') }}</h2>
      <span class="text-[11px] text-slate-400 font-mono">{{ t('guidance.memory_topics.clusters', { n: topics.length }) }}</span>
      <input
        v-if="rawCount > 0"
        v-model="query"
        type="search"
        :placeholder="t('guidance.memory_topics.filter')"
        class="ml-auto w-44 text-xs border border-slate-200 rounded-md px-2.5 py-1 focus-visible:outline-2 focus-visible:outline-blue-500"
      />
    </div>
    <p class="text-xs text-slate-500 mb-3 leading-relaxed">
      {{ t('guidance.memory_topics.intro') }}
    </p>
    <ul v-if="paged.length" class="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
      <li v-for="topic in paged" :key="topic.id" class="relative overflow-hidden rounded-lg border border-slate-200 bg-white transition-shadow hover:shadow-sm">
        <span class="absolute inset-y-0 left-0 w-1 bg-violet-400" aria-hidden="true"></span>
        <Button
          variant="ghost"
          :class="['w-full flex flex-col items-stretch gap-0 h-auto px-0 pl-4 pr-3 py-2 text-left font-normal whitespace-normal rounded-lg focus-visible:ring-2 focus-visible:ring-blue-400', expandedId === topic.id ? 'bg-slate-50' : 'hover:bg-slate-50']"
          @click="toggle(topic)"
        >
          <span class="flex items-center gap-2 mb-0.5">
            <span class="text-[9px] font-semibold uppercase tracking-wider px-1.5 py-0.5 rounded bg-violet-100 text-violet-700">{{ t('guidance.memory_topics.badge') }}</span>
            <span class="text-[10px] font-mono text-slate-400">{{ topic.member_count }}×</span>
          </span>
          <span class="block text-sm font-medium text-slate-800 leading-snug">{{ topic.name }}</span>
          <span v-if="topic.summary" class="block text-xs text-slate-500 leading-snug mt-0.5">{{ snippet(topic.summary) }}</span>
        </Button>
        <ul v-if="expandedId === topic.id" class="border-t border-slate-100 pl-4 pr-3 py-2 space-y-1">
          <li v-for="m in (members[topic.id] || [])" :key="m.id">
            <Button
              variant="link"
              size="sm"
              class="min-h-9 py-2 justify-start text-left text-slate-600 hover:text-blue-600 hover:no-underline w-full truncate focus-visible:ring-2 focus-visible:ring-blue-400"
              @click="emit('select', m.id)"
            >· {{ m.title || m.kind }}</Button>
          </li>
          <li v-if="!(members[topic.id] || []).length" class="text-xs text-slate-400">{{ t('guidance.memory_topics.no_members') }}</li>
        </ul>
      </li>
    </ul>
    <PageControls
      v-if="rawCount > pageSize"
      class="mt-2 rounded-lg border border-slate-200 overflow-hidden"
      :page="page"
      :page-count="pageCount"
      :total="total"
      :size="pageSize"
      :has-next="hasNext"
      :has-prev="hasPrev"
      :sizes="[12, 24, 48, 96]"
      @prev="prev"
      @next="next"
      @goto="goto"
      @set-size="setSize"
    />
    <p v-if="rawCount && !paged.length" class="text-sm text-slate-400">{{ t('guidance.memory_topics.no_match', { q: query }) }}</p>
    <p v-else-if="!rawCount && !loading" class="text-sm text-slate-400">{{ t('guidance.memory_topics.empty') }}</p>
  </section>
</template>
