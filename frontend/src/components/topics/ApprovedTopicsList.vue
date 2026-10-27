<script setup>
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import Badge from '../Badge.vue'
import Button from '../ui/Button.vue'
import Card from '../Card.vue'
import Select from '../ui/Select.vue'

const props = defineProps({
  data: { type: Object, default: null },
})

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const SEARCH_KEY = 'regin_approved_topics_search'
const STATUS_KEY = 'regin_approved_topics_status'
const BROKEN_KEY = 'regin_approved_topics_broken'
const SORT_KEY = 'regin_approved_topics_sort'

const brokenOptions = computed(() => ['all', 'broken', 'clean'].map((value) => ({
  value,
  label: t(`guidance.approved_topics_list.broken_option.${value}`),
})))
const sortOptions = computed(() => ['label', 'label_desc', 'refs', 'edges', 'broken'].map((value) => ({
  value,
  label: t(`guidance.approved_topics_list.sort_option.${value}`),
})))

const PAGE_SIZE = 25

const search = ref(localStorage.getItem(SEARCH_KEY) || '')
const statusFilter = ref(localStorage.getItem(STATUS_KEY) || 'all')
const brokenFilter = ref(localStorage.getItem(BROKEN_KEY) || 'all')
const sort = ref(localStorage.getItem(SORT_KEY) || 'label')
const page = ref(1)

watch(search, (v) => { localStorage.setItem(SEARCH_KEY, v); page.value = 1 })
watch(statusFilter, (v) => { localStorage.setItem(STATUS_KEY, v); page.value = 1 })
watch(brokenFilter, (v) => { localStorage.setItem(BROKEN_KEY, v); page.value = 1 })
watch(sort, (v) => { localStorage.setItem(SORT_KEY, v) })

const allTopics = computed(() => props.data?.table || [])

const statusOptions = computed(() => {
  const seen = new Set()
  for (const t of allTopics.value) {
    if (t.status) seen.add(t.status)
  }
  return [{ value: 'all', label: t('guidance.approved_topics_list.all_statuses') }, ...Array.from(seen).sort().map((s) => ({ value: s, label: s }))]
})

const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  const rows = allTopics.value.filter((t) => {
    if (statusFilter.value !== 'all' && t.status !== statusFilter.value) return false
    if (brokenFilter.value === 'broken' && !t.broken_ref_count) return false
    if (brokenFilter.value === 'clean' && t.broken_ref_count) return false
    if (q) {
      const blob = `${t.label || ''} ${t.intent || ''} ${(t.aliases || []).join(' ')} ${t.id || ''}`.toLowerCase()
      if (!blob.includes(q)) return false
    }
    return true
  })
  const cmp = ({
    label: (a, b) => (a.label || '').localeCompare(b.label || ''),
    label_desc: (a, b) => (b.label || '').localeCompare(a.label || ''),
    refs: (a, b) => (b.ref_count || 0) - (a.ref_count || 0),
    edges: (a, b) => (b.edge_count || 0) - (a.edge_count || 0),
    broken: (a, b) => (b.broken_ref_count || 0) - (a.broken_ref_count || 0),
  })[sort.value] || (() => 0)
  return rows.slice().sort(cmp)
})

const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / PAGE_SIZE)))
const pagedTopics = computed(() => {
  const start = (page.value - 1) * PAGE_SIZE
  return filtered.value.slice(start, start + PAGE_SIZE)
})

watch(totalPages, (n) => {
  if (page.value > n) page.value = n
})

const hasActiveFilter = computed(() =>
  search.value || statusFilter.value !== 'all' || brokenFilter.value !== 'all' || sort.value !== 'label'
)

function clearFilters() {
  search.value = ''
  statusFilter.value = 'all'
  brokenFilter.value = 'all'
  sort.value = 'label'
}

function withQuery(next) {
  return { ...route.query, ...next }
}

function chooseTopic(id) {
  router.replace({ query: withQuery({ tab: 'wiki', topic: id || undefined }) })
}
</script>

<template>
  <Card :no-padding="true">
    <div class="topics-panel-header">
      <div>
        <h2>{{ t('guidance.approved_topics_list.title') }}</h2>
        <p class="topics-panel-caption">{{ t('guidance.approved_topics_list.caption') }}</p>
      </div>
      <Badge color="blue" :label="`${filtered.length} / ${allTopics.length}`" />
    </div>
    <div class="topics-runs-filterbar">
      <input
        v-model="search"
        type="search"
        class="topics-input topics-input-grow focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
        :placeholder="t('guidance.approved_topics_list.search_placeholder')"
        :aria-label="t('guidance.approved_topics_list.search_aria')"
      >
      <span class="inline-block w-40">
        <Select v-model="statusFilter" :options="statusOptions" block :aria-label="t('guidance.approved_topics_list.status_aria')" />
      </span>
      <span class="inline-block w-40">
        <Select v-model="brokenFilter" :options="brokenOptions" block :aria-label="t('guidance.approved_topics_list.broken_aria')" />
      </span>
      <span class="inline-block w-40">
        <Select v-model="sort" :options="sortOptions" block :aria-label="t('guidance.approved_topics_list.sort_aria')" />
      </span>
      <Button
        v-if="hasActiveFilter"
        variant="secondary"
        size="sm"
        @click="clearFilters"
      >{{ t('common.actions.clear') }}</Button>
    </div>
    <div class="overflow-x-auto">
    <table class="tbl tbl-workbench">
      <thead>
        <tr>
          <th>{{ t('guidance.approved_topics_list.col.label') }}</th>
          <th>{{ t('guidance.approved_topics_list.col.status') }}</th>
          <th class="text-right">{{ t('guidance.approved_topics_list.col.refs') }}</th>
          <th class="text-right">{{ t('guidance.approved_topics_list.col.edges') }}</th>
          <th class="text-right">{{ t('guidance.approved_topics_list.col.broken') }}</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="topic in pagedTopics"
          :key="topic.id"
          class="topics-row-selectable cursor-pointer"
          @click="chooseTopic(topic.id)"
        >
          <td>
            <Button
              variant="link"
              class="topics-row-button"
              @click.stop="chooseTopic(topic.id)"
            >
              <div class="topics-row-title">{{ topic.label }}</div>
            </Button>
          </td>
          <td><Badge :color="topic.broken_ref_count ? 'red' : 'green'" :label="topic.status" /></td>
          <td class="text-right">{{ topic.ref_count }}</td>
          <td class="text-right">{{ topic.edge_count }}</td>
          <td class="text-right">{{ topic.broken_ref_count }}</td>
        </tr>
        <tr v-if="!allTopics.length">
          <td colspan="5" class="text-gray-500">{{ t('guidance.approved_topics_list.empty') }}</td>
        </tr>
        <tr v-else-if="!pagedTopics.length">
          <td colspan="5" class="text-gray-500">
            {{ t('guidance.approved_topics_list.no_match') }}
            <Button variant="link" size="sm" class="ml-2" @click="clearFilters">{{ t('guidance.approved_topics_list.clear_filters') }}</Button>
          </td>
        </tr>
      </tbody>
    </table>
    </div>
    <div v-if="totalPages > 1" class="topics-runs-pagination">
      <Button variant="secondary" size="sm" :disabled="page <= 1" @click="page--">{{ t('guidance.approved_topics_list.prev') }}</Button>
      <span class="text-xs text-slate-600">{{ t('guidance.approved_topics_list.page_of', { page, total: totalPages, n: filtered.length }, filtered.length) }}</span>
      <Button variant="secondary" size="sm" :disabled="page >= totalPages" @click="page++">{{ t('guidance.approved_topics_list.next') }}</Button>
    </div>
  </Card>
</template>
