<script setup>
import { ref, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import RuleCard from '../components/triggers/RuleCard.vue'
import Select from '../components/ui/Select.vue'
import { useTriggerRules } from '../composables/useTriggerRules'
import { useStickyHeader } from '../composables/useStickyHeader'
import { useBreakpoint } from '../composables/useBreakpoint'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const {
  kpis, rules, thresholds, loading, error,
  filters, setFilter, clearFilters, load,
} = useTriggerRules(route, router)

const { stickyHeaderEl, stickyHeaderHeight } = useStickyHeader(loading)
const { isMdUp } = useBreakpoint()

const expandedId = ref(null)
function toggle(ruleId) {
  expandedId.value = expandedId.value === ruleId ? null : ruleId
}

const ranges = computed(() => [
  '24h', '7d', '30d', { value: 'all', label: t('misc.triggers_view.range_all') },
])
const statuses = computed(() => ['all', 'active', 'noisy', 'dead'].map((value) => ({
  value,
  label: t(`misc.triggers_view.status.${value}`),
  hint: t(`misc.triggers_view.status_hint.${value}`),
})))
const sorts = computed(() => ['rate', 'fires', 'last_seen', 'rule_id'].map((value) => ({
  value, label: t(`misc.triggers_view.sort_opt.${value}`),
})))

const kpiTiles = computed(() => [
  { key: 'configured', value: kpis.value.configured, label: t('misc.triggers_view.kpi.configured'), cls: '', hint: null },
  { key: 'active', value: kpis.value.active, label: t('misc.triggers_view.kpi.active'), cls: 'kpi-tile--active', hint: null },
  { key: 'noisy', value: kpis.value.noisy, label: t('misc.triggers_view.kpi.noisy'), cls: 'kpi-tile--noisy',
    hint: thresholds.value ? t('misc.triggers_view.kpi.noisy_hint', {
      rate: thresholds.value.noisy_min_rate_pct, fires: thresholds.value.noisy_min_fires,
    }) : null },
  { key: 'dead', value: kpis.value.dead, label: t('misc.triggers_view.kpi.dead'), cls: 'kpi-tile--dead',
    hint: thresholds.value ? t('misc.triggers_view.kpi.dead_hint', { checks: thresholds.value.dead_min_checks }) : null },
])

// Empty-state mode. Distinguishes the four root causes so the message
// can point at a fix instead of just saying "nothing here".
const emptyMode = computed(() => {
  if (loading.value || error.value) return null
  if (rules.value.length > 0) return null
  // Did the user filter the list to zero?
  const f = filters.value
  if (f.search || f.severity || f.engine || f.status !== 'all') return 'filtered'
  // Engines configured but no rules in the catalog?
  if (kpis.value.configured === 0) return 'no-engines-or-rules'
  // Rules exist but nothing fired in the window — typically just "agent stayed clean".
  if (kpis.value.active === 0 && kpis.value.noisy === 0) return 'window-quiet'
  return 'empty'
})
</script>

<template>
  <div v-if="loading && !rules.length" class="empty-state">{{ t('misc.triggers_view.loading') }}</div>
  <div v-else-if="error" class="empty-state text-red-700">⚠ {{ error }}</div>
  <div
    v-else
    class="sticky-page-root"
    :style="{ '--regin-trace-header-h': stickyHeaderHeight ? stickyHeaderHeight + 'px' : '0px' }"
  >
    <!-- Below md the KPI strip renders here, in normal flow, so the pinned
         band stays small on a phone. v-if (not a CSS toggle) keeps a single
         DOM instance for the e2e strict-mode locators. -->
    <div v-if="!isMdUp" class="kpi-strip">
      <div v-for="t in kpiTiles" :key="t.key" class="kpi-tile" :class="t.cls">
        <div class="kpi-tile__value">{{ t.value }}</div>
        <div class="kpi-tile__label">
          {{ t.label }}
          <span v-if="t.hint" class="kpi-tile__hint">{{ t.hint }}</span>
        </div>
      </div>
    </div>

    <!-- Sticky toolbar: below md only the search/sort row pins; the KPI
         strip and chip row move to the flow copies above/below. -->
    <div
      ref="stickyHeaderEl"
      class="sticky -top-4 lg:-top-6 z-20 bg-white -mx-4 md:-mt-4 px-4 pt-4 lg:-mx-8 lg:-mt-6 lg:px-8 lg:pt-6 pb-3 mb-4 border-b border-slate-200 shadow-[0_2px_4px_-2px_rgba(15,23,42,0.06)]"
    >
      <!-- KPI strip -->
      <div v-if="isMdUp" class="kpi-strip">
        <div v-for="t in kpiTiles" :key="t.key" class="kpi-tile" :class="t.cls">
          <div class="kpi-tile__value">{{ t.value }}</div>
          <div class="kpi-tile__label">
            {{ t.label }}
            <span v-if="t.hint" class="kpi-tile__hint">{{ t.hint }}</span>
          </div>
        </div>
      </div>

      <!-- Toolbar -->
      <div class="trigger-toolbar">
        <input
          type="search"
          class="trigger-toolbar__search focus-visible:outline-2 focus-visible:outline-blue-500"
          :placeholder="t('misc.triggers_view.search_placeholder')"
          :value="filters.search"
          @input="setFilter('search', $event.target.value)"
        />
        <label class="trigger-toolbar__field">
          <span class="trigger-toolbar__field-label">{{ t('misc.triggers_view.range') }}</span>
          <span class="inline-block w-20">
            <Select :model-value="filters.range" :options="ranges" block :aria-label="t('misc.triggers_view.range')"
              @update:model-value="setFilter('range', $event)" />
          </span>
        </label>
        <label class="trigger-toolbar__field">
          <span class="trigger-toolbar__field-label">{{ t('misc.triggers_view.sort') }}</span>
          <span class="inline-block w-32">
            <Select :model-value="filters.sort" :options="sorts" block :aria-label="t('misc.triggers_view.sort')"
              @update:model-value="setFilter('sort', $event)" />
          </span>
        </label>
        <router-link to="/trace/triggers/raw"
                     class="trigger-toolbar__raw-link focus-visible:outline-2 focus-visible:outline-blue-500">
          {{ t('misc.triggers_view.raw_link') }}
        </router-link>
      </div>

      <!-- Status chip row -->
      <div v-if="isMdUp" class="trigger-chips">
        <button
          v-for="s in statuses" :key="s.value"
          type="button"
          class="filter-chip focus-visible:outline-2 focus-visible:outline-blue-500"
          :class="{ active: filters.status === s.value }"
          :title="s.hint"
          @click="setFilter('status', s.value === 'all' ? null : s.value)"
        >{{ s.label }}</button>
        <span class="trigger-chips__divider" aria-hidden="true">·</span>
        <!-- Separate filter from the status chips. Status is the
             rate-based classification; "noise marks" is the per-event
             user-flagged set. They can be combined freely. -->
        <button
          type="button"
          class="filter-chip focus-visible:outline-2 focus-visible:outline-blue-500"
          :class="{ active: filters.marks === '1' }"
          :title="t('misc.triggers_view.noise_marks_title')"
          @click="setFilter('marks', filters.marks === '1' ? null : '1')"
        >{{ t('misc.triggers_view.with_noise_marks') }}</button>
        <button
          v-if="filters.search || filters.severity || filters.engine || filters.status !== 'all' || filters.marks"
          type="button"
          class="filter-chip filter-chip--clear focus-visible:outline-2 focus-visible:outline-blue-500"
          @click="clearFilters"
        >{{ t('common.list_toolbar.clear_filters') }}</button>
      </div>
    </div>

    <!-- Below md the chip row scrolls away with the KPI strip. -->
    <div v-if="!isMdUp" class="trigger-chips mb-4">
      <button
        v-for="s in statuses" :key="s.value"
        type="button"
        class="filter-chip focus-visible:outline-2 focus-visible:outline-blue-500"
        :class="{ active: filters.status === s.value }"
        :title="s.hint"
        @click="setFilter('status', s.value === 'all' ? null : s.value)"
      >{{ s.label }}</button>
      <span class="trigger-chips__divider" aria-hidden="true">·</span>
      <button
        type="button"
        class="filter-chip focus-visible:outline-2 focus-visible:outline-blue-500"
        :class="{ active: filters.marks === '1' }"
        :title="t('misc.triggers_view.noise_marks_title')"
        @click="setFilter('marks', filters.marks === '1' ? null : '1')"
      >{{ t('misc.triggers_view.with_noise_marks') }}</button>
      <button
        v-if="filters.search || filters.severity || filters.engine || filters.status !== 'all' || filters.marks"
        type="button"
        class="filter-chip filter-chip--clear focus-visible:outline-2 focus-visible:outline-blue-500"
        @click="clearFilters"
      >{{ t('common.list_toolbar.clear_filters') }}</button>
    </div>

    <!-- Rule list -->
    <div v-if="rules.length" class="rule-list">
      <RuleCard
        v-for="rule in rules"
        :key="rule.rule_id"
        :rule="rule"
        :expanded="expandedId === rule.rule_id"
        :range="filters.range"
        @toggle="toggle(rule.rule_id)"
        @suppression-changed="load"
      />
    </div>

    <!-- Empty states -->
    <div v-else-if="emptyMode === 'filtered'" class="empty-state empty-state--card">
      {{ t('misc.triggers_view.empty_filtered') }}
      <button type="button" class="empty-state__link focus-visible:outline-2 focus-visible:outline-blue-500" @click="clearFilters">{{ t('common.list_toolbar.clear_filters') }}</button>
    </div>
    <div v-else-if="emptyMode === 'no-engines-or-rules'" class="empty-state empty-state--card">
      {{ t('misc.triggers_view.empty_no_engines') }}<br />
      <i18n-t keypath="misc.triggers_view.configure_in" scope="global">
        <template #link>
          <router-link to="/settings" class="empty-state__link focus-visible:outline-2 focus-visible:outline-blue-500">{{
            t('misc.triggers_view.settings_rule_engines') }}</router-link>
        </template>
        <template #cmd><code>regin doctor</code></template>
      </i18n-t>
    </div>
    <div v-else-if="emptyMode === 'window-quiet'" class="empty-state empty-state--card">
      {{ t('misc.triggers_view.empty_window_quiet', { range: filters.range }) }}<br />
      {{ t('misc.triggers_view.window_quiet_hint') }}
    </div>
    <div v-else class="empty-state empty-state--card">
      {{ t('misc.triggers_view.empty_none') }}
    </div>
  </div>
</template>

<style scoped>
.kpi-strip {
  display: grid;
  /* Two tiles per row on a phone, four once there's room — minmax(0,…) lets
     the tabular-nums value shrink instead of forcing the strip wider than the
     content pane. */
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 12px;
}
@media (min-width: 640px) {
  .kpi-strip { grid-template-columns: repeat(4, minmax(0, 1fr)); }
}
.kpi-tile {
  background: var(--color-slate-50);
  border: 1px solid var(--color-slate-200);
  border-radius: 8px;
  padding: 14px 16px;
}
.kpi-tile--active { background: var(--color-emerald-50); border-color: var(--color-emerald-200); }
.kpi-tile--noisy  { background: var(--color-amber-50); border-color: var(--color-amber-200); }
.kpi-tile--dead   { background: var(--color-slate-100); border-color: var(--color-slate-300); }
.kpi-tile__value {
  font-size: 28px;
  font-weight: 700;
  color: var(--color-slate-800);
  font-variant-numeric: tabular-nums;
  line-height: 1.1;
}
.kpi-tile--active .kpi-tile__value { color: var(--color-emerald-800); }
.kpi-tile--noisy  .kpi-tile__value { color: var(--color-amber-700); }
.kpi-tile--dead   .kpi-tile__value { color: var(--color-slate-600); }
.kpi-tile__label {
  font-size: 12px;
  color: var(--color-slate-500);
  margin-top: 2px;
}
.kpi-tile__hint {
  display: block;
  font-size: 10px;
  color: var(--color-slate-400);
  margin-top: 1px;
}


.trigger-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.trigger-toolbar__search {
  flex: 0 1 260px;
  min-width: 200px;
  padding: 6px 10px;
  border: 1px solid var(--color-slate-300);
  border-radius: 4px;
  font-size: 12px;
  background: var(--color-white);
}
.trigger-toolbar__field {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--color-slate-600);
}
.trigger-toolbar__field-label { font-size: 11px; color: var(--color-slate-400); }
.trigger-toolbar__field select {
  padding: 4px 6px;
  border: 1px solid var(--color-slate-300);
  border-radius: 4px;
  background: var(--color-white);
  font-size: 12px;
}
.trigger-toolbar__raw-link {
  margin-left: auto;
  font-size: 12px;
  color: var(--color-blue-800);
  text-decoration: none;
  /* Pad the hit area to >=36px without changing visual weight. */
  padding-block: 10px;
  margin-block: -10px;
}
.trigger-toolbar__raw-link:hover { text-decoration: underline; }

.trigger-chips {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  align-items: center;
}
.filter-chip--clear { color: var(--color-slate-400); }
.trigger-chips__divider { color: var(--color-slate-300); margin: 0 4px; }

.rule-list { display: block; }

.empty-state--card {
  background: var(--color-white);
  border: 1px dashed var(--color-slate-300);
  border-radius: 8px;
  padding: 32px 24px;
  text-align: center;
  color: var(--color-slate-500);
  font-size: 13px;
  line-height: 1.6;
}
.empty-state__link {
  background: transparent;
  border: 0;
  color: var(--color-blue-800);
  cursor: pointer;
  text-decoration: underline;
  padding: 0;
  margin-left: 4px;
  font: inherit;
}
</style>
