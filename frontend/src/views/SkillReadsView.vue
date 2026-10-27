<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import SkillRoiTable from '../components/SkillRoiTable.vue'
import CursorControls from '../components/CursorControls.vue'
import Button from '../components/ui/Button.vue'
import Checkbox from '../components/ui/Checkbox.vue'
import { AGO_DATED, fmtAgo, fmtLocalDateTime } from '../utils/time.js'
import { shortTraceId } from '../utils/traceFormatters.js'
import { useFlash } from '../composables/useFlash'
import { useConfirm } from '../composables/useConfirm'
import { useCursor } from '../composables/useCursor'
import { useStickyHeader } from '../composables/useStickyHeader'

const TEST_TOGGLE_KEY = 'regin_skillreads_show_tests'
const route = useRoute()
const router = useRouter()
const { t } = useI18n()
const { flash } = useFlash()
const { confirm } = useConfirm()
const showTests = ref(localStorage.getItem(TEST_TOGGLE_KEY) === '1')

const {
  items, extras, loading, loadingMore, hasNext,
  load, loadMore,
} = useCursor({
  path: '/skill-reads',
  size: 100,
  buildQuery: () => ({
    skill: route.query.skill,
    session: route.query.session,
    include_tests: showTests.value ? 'true' : undefined,
  }),
})

const { stickyHeaderEl, stickyHeaderHeight } = useStickyHeader(loading)

const skillFilter = computed(() => extras.value.skill_filter || null)
const sessionFilter = computed(() => extras.value.session_filter || null)
const stats = computed(() => extras.value.stats || [])
const sessions = computed(() => extras.value.sessions || [])
const neverFired = computed(() => extras.value.never_fired || [])
const totalUses = computed(() => stats.value.reduce((n, r) => n + (r.total || 0), 0))
const showEvents = ref(false)

onMounted(load)
watch(() => route.query, load)
watch(showTests, (v) => {
  localStorage.setItem(TEST_TOGGLE_KEY, v ? '1' : '0')
  load()
})

function filterBy(key, value) {
  const q = { ...route.query }
  if (value) { q[key] = value } else { delete q[key] }
  router.push({ query: q })
}

function clearFilters() {
  router.push({ query: {} })
}

async function resetReads() {
  const scope = skillFilter.value ? `skill=${skillFilter.value}`
    : sessionFilter.value ? `session=${shortTraceId(sessionFilter.value)}`
    : t('guidance.skill_reads_view.reset_scope_all')
  const ok = await confirm(t('guidance.skill_reads_view.reset_title'), t('guidance.skill_reads_view.reset_confirm', { scope }), true)
  if (!ok) return
  const body = {}
  if (skillFilter.value) body.skill = skillFilter.value
  if (sessionFilter.value) body.session = sessionFilter.value
  const result = await api.post('/skill-reads/reset', body)
  if (!result.ok) { flash(result.msg || t('guidance.skill_reads_view.failed_to_reset'), 'error'); return }
  flash(result.msg)
  await load()
}

function fmtDate(iso) {
  if (!iso) return '-'
  return fmtLocalDateTime(iso, 'long', '-')
}

function shortTestName(nodeid) {
  if (!nodeid) return ''
  const idx = nodeid.indexOf('::')
  return idx >= 0 ? nodeid.slice(idx + 2) : nodeid
}
</script>

<template>
  <div v-if="loading" class="empty-state">{{ t('guidance.skill_reads_view.loading') }}</div>
  <div
    v-else
    class="sticky-page-root"
    :style="{ '--regin-trace-header-h': stickyHeaderHeight ? stickyHeaderHeight + 'px' : '0px' }"
  >
    <!-- Sticky page header: subtitle + filter toolbar pin to the top of
         `.content-scroll` so filter context stays visible while scrolling
         the long Recent events table below. -->
    <div
      ref="stickyHeaderEl"
      class="sticky -top-4 lg:-top-6 z-20 bg-white -mx-4 -mt-4 px-4 pt-4 lg:-mx-8 lg:-mt-6 lg:px-8 lg:pt-6 pb-3 mb-4 border-b border-slate-200 shadow-[0_2px_4px_-2px_rgba(15,23,42,0.06)]"
    >
    <i18n-t keypath="guidance.skill_reads_view.subtitle" tag="p" class="page-subtitle mb-4" scope="global">
      <template #read><code class="cell-code">source=read</code></template>
      <template #invoke><code class="cell-code">source=invoke</code></template>
      <template #launch><code class="cell-code">source=launch</code></template>
    </i18n-t>

    <div class="toolbar">
      <Checkbox v-model="showTests" :label="t('guidance.skill_reads_view.show_tests')" :aria-label="t('guidance.skill_reads_view.show_tests')" />
      <span class="toolbar-divider"></span>
      <button type="button"
        class="filter-chip focus-visible:outline-2 focus-visible:outline-blue-500"
        :class="{ active: !skillFilter && !sessionFilter }"
        @click="clearFilters">{{ t('guidance.skill_reads_view.all') }}</button>
      <Badge v-if="skillFilter" color="yellow">
        {{ t('guidance.skill_reads_view.skill_filter', { skill: skillFilter }) }}
        <button type="button" class="badge-x focus-visible:outline-2 focus-visible:outline-blue-500"
          :aria-label="t('guidance.skill_reads_view.clear_skill_filter')" @click="filterBy('skill', null)">&times;</button>
      </Badge>
      <Badge v-if="sessionFilter" color="blue">
        {{ t('guidance.skill_reads_view.session_filter', { session: shortTraceId(sessionFilter) }) }}
        <button type="button" class="badge-x focus-visible:outline-2 focus-visible:outline-blue-500"
          :aria-label="t('guidance.skill_reads_view.clear_session_filter')" @click="filterBy('session', null)">&times;</button>
      </Badge>
      <Button variant="danger" size="sm" class="ml-auto" @click="resetReads">
        {{ skillFilter || sessionFilter ? t('guidance.skill_reads_view.reset_filtered') : t('guidance.skill_reads_view.reset_all') }}
      </Button>
    </div>
    </div>
    <!-- /sticky page header -->

    <Card :no-padding="true" class="mb-4">
      <div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 font-semibold text-sm">
        {{ t('guidance.skill_reads_view.skill_usage') }}
        <span class="text-gray-400 font-normal">
          {{ t('guidance.skill_reads_view.usage_counts', { skills: stats.length, uses: totalUses }) }}
        </span>
      </div>
      <div class="overflow-x-auto lg:overflow-x-clip">
        <SkillRoiTable :rows="stats" />
      </div>
    </Card>

    <div class="grid grid-cols-1 md:grid-cols-2 gap-4 mb-6">
      <Card :no-padding="true">
        <div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 font-semibold text-sm">{{ t('guidance.skill_reads_view.sessions') }} <span class="text-gray-400 font-normal">{{ t('guidance.skill_reads_view.recent_n', { n: 50 }) }}</span></div>
        <div class="overflow-x-auto lg:overflow-x-clip">
        <table v-if="sessions.length" class="tbl">
          <thead><tr><th>{{ t('guidance.skill_reads_view.col_session') }}</th><th class="text-right">{{ t('guidance.skill_reads_view.col_reads') }}</th><th class="text-right">{{ t('guidance.skill_reads_view.col_skills') }}</th><th class="hidden sm:table-cell">{{ t('guidance.skill_reads_view.col_plan') }}</th><th>{{ t('guidance.skill_reads_view.col_last') }}</th></tr></thead>
          <tbody>
            <tr v-for="s in sessions" :key="s.session_id" :class="{ 'bg-blue-50': sessionFilter === s.session_id }">
              <td>
                <span v-if="s.session_id" class="text-blue-600 hover:underline cursor-pointer whitespace-nowrap" @click="filterBy('session', s.session_id)"><code class="text-xs">{{ shortTraceId(s.session_id) }}...</code></span>
                <span v-else class="text-gray-400 text-xs">{{ t('guidance.skill_reads_view.unknown') }}</span>
                <template v-if="s.is_test">
                  <span
                    class="ml-2 inline-block rounded bg-amber-100 text-amber-800 text-[10px] font-semibold px-1.5 py-0.5 uppercase tracking-wide"
                    :title="t('guidance.skill_reads_view.test_session_title')"
                  >{{ t('guidance.skill_reads_view.test') }}</span>
                  <span
                    v-if="s.test_name"
                    class="ml-1 text-xs text-gray-600 font-mono"
                    :title="s.test_name"
                  >{{ shortTestName(s.test_name) }}</span>
                </template>
              </td>
              <td class="text-right">{{ s.total }}</td>
              <td class="text-right">{{ s.skills }}</td>
              <td class="hidden sm:table-cell">
                <router-link v-if="s.plan_filename" :to="`/plans/${s.plan_filename}`" class="text-blue-600 hover:underline text-xs"
                  :title="s.plan_filename"
                >
                  <code class="text-xs">{{ s.plan_filename }}</code>
                </router-link>
                <span v-else class="text-gray-300 text-xs">-</span>
              </td>
              <td class="text-gray-400 text-xs whitespace-nowrap">
                <span class="sm:hidden">{{ fmtAgo(s.last_seen, AGO_DATED) }}</span>
                <span class="hidden sm:inline">{{ fmtDate(s.last_seen) }}</span>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else class="p-4 text-sm text-gray-400">{{ t('guidance.skill_reads_view.no_sessions') }}</p>
        </div>
      </Card>

      <Card :no-padding="true">
        <div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 font-semibold text-sm">
          {{ t('guidance.skill_reads_view.never_fired') }}
          <span class="text-gray-400 font-normal">
            {{ t('guidance.skill_reads_view.never_fired_counts', { n: neverFired.length }) }}
          </span>
        </div>
        <p v-if="skillFilter || sessionFilter" class="p-4 text-sm text-gray-400">
          {{ t('guidance.skill_reads_view.clear_filter_hint') }}
        </p>
        <div v-else-if="neverFired.length" class="p-3 flex flex-wrap gap-1.5">
          <code v-for="id in neverFired" :key="id" class="never-chip">{{ id }}</code>
        </div>
        <p v-else class="p-4 text-sm text-gray-400">
          {{ t('guidance.skill_reads_view.all_used') }}
        </p>
      </Card>
    </div>

    <Card :no-padding="true">
      <div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 font-semibold text-sm flex items-center gap-2">
        <span>{{ t('guidance.skill_reads_view.recent_events') }}</span>
        <span class="text-gray-400 font-normal">{{ t('guidance.skill_reads_view.raw_log') }}</span>
        <Button variant="ghost" size="sm" class="ml-auto"
          :aria-expanded="showEvents ? 'true' : 'false'"
          @click="showEvents = !showEvents">
          {{ showEvents ? t('guidance.skill_reads_view.hide') : t('guidance.skill_reads_view.show') }}
        </Button>
      </div>
      <div v-if="showEvents" class="overflow-x-auto lg:overflow-x-clip">
      <table v-if="items.length" class="tbl hidden sm:table">
        <thead><tr><th>{{ t('guidance.skill_reads_view.col_when') }}</th><th>{{ t('guidance.skill_reads_view.col_skill') }}</th><th>{{ t('guidance.skill_reads_view.col_source') }}</th><th>{{ t('guidance.skill_reads_view.col_session') }}</th><th>{{ t('guidance.skill_reads_view.col_file_args') }}</th></tr></thead>
        <tbody>
          <tr v-for="r in items" :key="r.id">
            <td class="text-gray-400 text-xs whitespace-nowrap">{{ fmtDate(r.read_at) }}</td>
            <td><router-link :to="`/skills/${r.skill_id}`" class="text-blue-600 hover:underline"><code class="text-xs">{{ r.skill_id }}</code></router-link></td>
            <td>
              <span v-if="r.source === 'invoke'" class="inline-block rounded bg-green-100 text-green-800 text-[10px] font-semibold px-1.5 py-0.5 uppercase tracking-wide">{{ t('guidance.skill_reads_view.source.invoke') }}</span>
              <span v-else-if="r.source === 'launch'" class="inline-block rounded bg-purple-100 text-purple-800 text-[10px] font-semibold px-1.5 py-0.5 uppercase tracking-wide">{{ t('guidance.skill_reads_view.source.launch') }}</span>
              <span v-else class="inline-block rounded bg-blue-100 text-blue-800 text-[10px] font-semibold px-1.5 py-0.5 uppercase tracking-wide">{{ t('guidance.skill_reads_view.source.read') }}</span>
            </td>
            <td>
              <span v-if="r.session_id" class="text-blue-600 hover:underline cursor-pointer" @click="filterBy('session', r.session_id)"><code class="text-xs">{{ shortTraceId(r.session_id) }}</code></span>
              <span v-else class="text-gray-300">-</span>
            </td>
            <td class="max-w-xs">
              <code v-if="r.source === 'invoke' && r.command_args" class="text-xs text-gray-500 block truncate" :title="r.command_args">{{ r.command_args }}</code>
              <code v-else class="text-xs text-gray-500 block truncate" :title="r.file_path">{{ r.file_path }}</code>
            </td>
          </tr>
        </tbody>
      </table>
      </div>
      <ul v-if="showEvents && items.length" class="sm:hidden divide-y divide-gray-200">
        <li v-for="r in items" :key="r.id" class="p-3 text-sm">
          <div class="flex flex-wrap items-center gap-2 mb-1">
            <router-link :to="`/skills/${r.skill_id}`" class="text-blue-600 hover:underline"><code class="text-xs">{{ r.skill_id }}</code></router-link>
            <span v-if="r.source === 'invoke'" class="rounded bg-green-100 text-green-800 text-[10px] font-semibold px-1.5 py-0.5 uppercase tracking-wide">{{ t('guidance.skill_reads_view.source.invoke') }}</span>
            <span v-else-if="r.source === 'launch'" class="rounded bg-purple-100 text-purple-800 text-[10px] font-semibold px-1.5 py-0.5 uppercase tracking-wide">{{ t('guidance.skill_reads_view.source.launch') }}</span>
            <span v-else class="rounded bg-blue-100 text-blue-800 text-[10px] font-semibold px-1.5 py-0.5 uppercase tracking-wide">{{ t('guidance.skill_reads_view.source.read') }}</span>
            <span class="ml-auto text-gray-400 text-xs">{{ fmtDate(r.read_at) }}</span>
          </div>
          <code v-if="r.source === 'invoke' && r.command_args" class="block text-xs text-gray-600 break-all">{{ r.command_args }}</code>
          <code v-else-if="r.file_path" class="block text-xs text-gray-600 break-all">{{ r.file_path }}</code>
          <div v-if="r.session_id" class="mt-1 text-xs">
            <i18n-t keypath="guidance.skill_reads_view.session_id" tag="span" class="text-blue-600 hover:underline cursor-pointer" scope="global" @click="filterBy('session', r.session_id)"><template #id><code>{{ shortTraceId(r.session_id) }}</code></template></i18n-t>
          </div>
        </li>
      </ul>
      <p v-if="showEvents && !items.length" class="p-4 text-sm text-gray-400">{{ t('guidance.skill_reads_view.no_events') }}</p>
      <CursorControls
        v-if="showEvents && items.length"
        :count="items.length"
        :has-next="hasNext"
        :loading-more="loadingMore"
        :label="t('common.cursor_controls.events')"
        @load-more="loadMore"
      />
    </Card>
  </div>
</template>

<style scoped>
/* Make each table's column header pin under the sticky page header
   while scrolling. See SessionTraceView for the same pattern. Sticky th
   needs the page scroller as its scrollport, so the table wrappers use
   overflow-x: clip at >=lg (clip creates no scroll container); below lg
   the wrappers must genuinely scroll — tablet-width tables can exceed
   the card — so the th stays static there. */
.sticky-page-root :deep(.card) {
  overflow: visible !important;
}
.never-chip {
  font-size: 0.6875rem;
  color: var(--color-slate-600);
  background: var(--color-slate-50);
  border: 1px solid var(--color-slate-200);
  border-radius: 0.25rem;
  padding: 0.1rem 0.35rem;
}
@media (min-width: 1024px) {
  .sticky-page-root :deep(.tbl > thead > tr > th) {
    position: sticky;
    top: calc(var(--regin-trace-header-h, 0px) - 1.5rem);
    z-index: 5;
    background: var(--color-slate-50);
  }
}
</style>
