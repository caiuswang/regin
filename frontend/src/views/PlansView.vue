<script setup>
import { ref, onMounted, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Card from '../components/Card.vue'
import Select from '../components/ui/Select.vue'
import { fmtLocalDateTime } from '../utils/time.js'

const { t } = useI18n()
const plans = ref([])
const loading = ref(true)

// Repo filter — a plan file matches a repo when one of its plan-sessions
// ran in a session tagged with that repo. Persisted across visits.
const REPO_KEY = 'regin_plans_repo'
const repoFilter = ref(localStorage.getItem(REPO_KEY) || 'all')
const repoOptions = ref([])

async function loadRepoOptions() {
  try {
    const res = await api.get('/repos')
    repoOptions.value = (res.repos || []).map(r => r.name)
    if (repoFilter.value !== 'all' && !repoOptions.value.includes(repoFilter.value)) {
      repoFilter.value = 'all'
    }
  } catch {
    repoOptions.value = []
  }
}

async function loadPlans() {
  loading.value = true
  const q = repoFilter.value !== 'all' ? `?repo=${encodeURIComponent(repoFilter.value)}` : ''
  const data = await api.get(`/plans${q}`)
  plans.value = data.plans || []
  loading.value = false
}

onMounted(() => {
  loadRepoOptions()
  loadPlans()
})

watch(repoFilter, (v) => {
  localStorage.setItem(REPO_KEY, v)
  loadPlans()
})

function fmtDate(iso) {
  if (!iso) return '-'
  return fmtLocalDateTime(iso, 'long', '-')
}
</script>

<template>
  <div>
    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('pipeline.plans.eyebrow') }}</div>
        <h1 class="page-title">{{ t('pipeline.plans.title') }}</h1>
        <i18n-t v-if="repoFilter !== 'all'" keypath="pipeline.plans.subtitle_repo" tag="p" class="page-subtitle" :plural="plans.length">
          <template #path><code>~/.claude/plans/</code></template>
          <template #n>{{ plans.length }}</template>
          <template #repo><code>{{ repoFilter }}</code></template>
        </i18n-t>
        <i18n-t v-else keypath="pipeline.plans.subtitle" tag="p" class="page-subtitle" :plural="plans.length">
          <template #path><code>~/.claude/plans/</code></template>
          <template #n>{{ plans.length }}</template>
        </i18n-t>
      </div>
    </header>

    <div class="mb-4 flex items-center gap-2">
      <label for="plans-repo-filter" class="text-xs font-medium text-slate-500 uppercase tracking-wide">{{ t('pipeline.plans.repo') }}</label>
      <span class="inline-block w-44">
        <Select
          id="plans-repo-filter"
          v-model="repoFilter"
          block
          :aria-label="t('pipeline.plans.filter_aria')"
          :options="[{ value: 'all', label: t('pipeline.plans.all_repos') }, ...repoOptions.map(n => ({ value: n, label: n }))]"
        />
      </span>
    </div>

    <Card :no-padding="true">
      <div v-if="loading" class="empty-state">{{ t('pipeline.plans.loading') }}</div>
      <div v-else class="overflow-x-auto">
      <table class="tbl">
        <thead>
          <tr>
            <th>{{ t('pipeline.plans.col_title') }}</th>
            <th class="hidden md:table-cell">{{ t('pipeline.plans.col_filename') }}</th>
            <th>{{ t('pipeline.plans.repo') }}</th>
            <th>{{ t('pipeline.plans.col_updated') }}</th>
            <th class="hidden md:table-cell text-right">{{ t('pipeline.plans.col_size') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="p in plans" :key="p.filename">
            <td>
              <router-link :to="`/plans/${p.filename}`"
                class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">
                {{ p.title }}
              </router-link>
            </td>
            <td class="hidden md:table-cell"><code class="cell-code">{{ p.filename }}</code></td>
            <td class="whitespace-nowrap">
              <span
                v-for="name in (p.repos || [])"
                :key="name"
                class="mr-1 inline-block rounded border border-slate-300 bg-slate-50 text-slate-700 text-[11px] px-1.5 py-0.5"
              >{{ name }}</span>
              <span v-if="!p.repos || !p.repos.length" class="text-gray-300 text-xs" :title="t('pipeline.plans.no_repo_title')">-</span>
            </td>
            <td class="text-slate-500">{{ fmtDate(p.updated_at) }}</td>
            <td class="hidden md:table-cell text-right text-slate-500 font-mono text-xs">{{ t('pipeline.plans.size', { size: p.size }) }}</td>
          </tr>
          <tr v-if="!plans.length">
            <i18n-t keypath="pipeline.plans.empty" tag="td" colspan="5" class="empty-row">
              <template #path><code>~/.claude/plans/</code></template>
            </i18n-t>
          </tr>
        </tbody>
      </table>
      </div>
    </Card>
  </div>
</template>

<style scoped>
.empty-row {
    color: var(--color-slate-400);
    text-align: center;
    padding: 1.5rem;
    font-size: 0.875rem;
}
</style>
