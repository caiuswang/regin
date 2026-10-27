<script setup>
/**
 * AuditPanel — graph-wide validation issues from /audit + bulk-fix.
 *
 * Each code group shows a header with the count + a checkbox when the
 * code is auto-fixable (dead refs, orphan edge targets). Everything else
 * renders a disabled checkbox and a tag saying why bulk-fix can't take
 * it: "manual" for a code needing a human decision (duplicate_alias),
 * "not checked out" for a ref that is not a defect at all, "unverified"
 * for one the branch-tip check could not run on. Those last two are the
 * server's `informational_codes` — reported separately from the error and
 * warning tallies, since neither is something this panel can resolve.
 *
 * The "Fix selected" button posts to `/audit/fix` and refreshes.
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Checkbox from '../ui/Checkbox.vue'

const props = defineProps({
  repoName: { type: String, required: true },
})

const { t } = useI18n()

const issues = ref([])
const byCode = ref({})
const autoFixableCodes = ref([])
const informationalCodes = ref([])
const errorCount = ref(0)
const warningCount = ref(0)
const infoCount = ref(0)
const loading = ref(false)
const fixing = ref(false)
const error = ref('')
const lastFixSummary = ref(null)  // { fixed_counts, snapshot_ids, skipped_codes }

const selectedCodes = ref(new Set())
// A single boundary regression can emit dozens of issues per code; showing them
// all turns the panel into an unreadable wall, so each group opens truncated.
const PREVIEW_LIMIT = 10
const expandedCodes = ref(new Set())

function visibleIssues(code) {
  const list = byCode.value[code] || []
  return expandedCodes.value.has(code) ? list : list.slice(0, PREVIEW_LIMIT)
}

function hiddenCount(code) {
  return Math.max(0, (byCode.value[code] || []).length - PREVIEW_LIMIT)
}

function toggleExpanded(code) {
  const next = new Set(expandedCodes.value)
  if (next.has(code)) next.delete(code)
  else next.add(code)
  expandedCodes.value = next
}

async function refresh() {
  loading.value = true
  error.value = ''
  try {
    const res = await api.get(`/repos/${props.repoName}/topics/audit`)
    if (res?.ok) {
      issues.value = res.issues || []
      byCode.value = res.by_code || {}
      autoFixableCodes.value = res.auto_fixable_codes || []
      informationalCodes.value = res.informational_codes || []
      errorCount.value = res.error_count || 0
      warningCount.value = res.warning_count || 0
      infoCount.value = res.info_count || 0
      // Discard selections for codes that no longer have issues.
      const presentCodes = new Set(Object.keys(byCode.value))
      selectedCodes.value = new Set(
        [...selectedCodes.value].filter((c) => presentCodes.has(c))
      )
    } else {
      error.value = res?.error || t('guidance.audit_panel.load_failed')
    }
  } catch (err) {
    error.value = err?.message || String(err)
  } finally {
    loading.value = false
  }
}

const sortedCodes = computed(() => Object.keys(byCode.value).sort())

const autoFixableSet = computed(() => new Set(autoFixableCodes.value))
// Server-sent rather than hardcoded here so a group's colour and the header's
// tally can't disagree about which codes are informational.
const informationalSet = computed(() => new Set(informationalCodes.value))
const selectableCount = computed(() => sortedCodes.value.filter(isAutoFixable).length)
const selectedCount = computed(() => selectedCodes.value.size)

const tally = computed(() => {
  const parts = {
    errors: t('guidance.audit_panel.errors', { n: errorCount.value }, errorCount.value),
    warnings: t('guidance.audit_panel.warnings', { n: warningCount.value }, warningCount.value),
  }
  if (!infoCount.value) return t('guidance.audit_panel.tally', parts)
  return t('guidance.audit_panel.tally_info', { ...parts, info: t('guidance.audit_panel.informational_n', { n: infoCount.value }) })
})

const fixedDeadRefs = computed(() => lastFixSummary.value?.fixed_counts?.['graph.dead_ref'] || 0)
const fixedOrphanEdges = computed(() => lastFixSummary.value?.fixed_counts?.['graph.orphan_edge_target'] || 0)
const fixedSnapshots = computed(() => lastFixSummary.value?.snapshot_ids?.length || 0)

function isAutoFixable(code) {
  return autoFixableSet.value.has(code)
}

function isInformational(code) {
  return informationalSet.value.has(code)
}

// Absent from this working tree but alive in git — on the tip of a branch that
// has not merged here, or in HEAD's own tree behind a sparse checkout. Not a
// defect and not something to "resolve": the branch case clears when that
// branch merges, the HEAD case when the checkout materialises the path, and
// the one thing you must not do is strip the anchor. A path deleted *after*
// its branch merged is no longer one of these — the backend retires merged
// tips, so it reports the dead ref it now is (CAI-37).
const BRANCH_OWNED_CODE = 'graph.ref_on_other_branch'

// Absent here and git could not say whether any branch carries it — no repo,
// unborn HEAD, git off PATH, or a ref spelled as something git refuses as a
// pathspec. Same non-deletable treatment as the branch-owned case, but it must
// read differently: telling the user the file "lives on another branch" when
// the question was never answered is why the strip button appeared to do
// nothing in a checkout with no branches to scan.
const UNPROVABLE_CODE = 'graph.ref_unverifiable'

function codeHint(code) {
  if (isAutoFixable(code)) return t('guidance.audit_panel.hint.auto_fixable')
  if (code === BRANCH_OWNED_CODE) {
    return t('guidance.audit_panel.hint.branch_owned')
  }
  if (code === UNPROVABLE_CODE) {
    return t('guidance.audit_panel.hint.unprovable')
  }
  // A code the server calls informational but this panel has no wording for:
  // still not something to go and fix, so don't send the reader off to do it.
  if (isInformational(code)) return t('guidance.audit_panel.hint.informational')
  return t('guidance.audit_panel.hint.manual')
}

function codeTag(code) {
  if (code === BRANCH_OWNED_CODE) return t('guidance.audit_panel.tag.not_checked_out')
  if (code === UNPROVABLE_CODE) return t('guidance.audit_panel.tag.unverified')
  if (isInformational(code)) return t('guidance.audit_panel.tag.informational')
  return t('guidance.audit_panel.tag.manual')
}

function severityForCode(code) {
  // These arrive as errors — audit_graph gates *authoring*, where a ref this
  // checkout cannot show makes a proposal unreviewable. Read as a whole-graph
  // report they are not defects (nothing to fix, no checkbox), so colouring
  // them red is a permanent unfixable error group that contradicts its own tag.
  if (isInformational(code)) return 'info'
  const list = byCode.value[code] || []
  if (list.some((i) => i.severity === 'error')) return 'error'
  if (list.some((i) => i.severity === 'warning')) return 'warning'
  return 'info'
}

function severityClasses(severity) {
  if (severity === 'error') return 'border-red-200 bg-red-50 text-red-900'
  if (severity === 'warning') return 'border-amber-200 bg-amber-50 text-amber-900'
  return 'border-slate-200 bg-slate-50 text-slate-700'
}

function toggleCode(code) {
  if (!isAutoFixable(code)) return
  const next = new Set(selectedCodes.value)
  if (next.has(code)) next.delete(code)
  else next.add(code)
  selectedCodes.value = next
}

function selectAllFixable() {
  selectedCodes.value = new Set(
    sortedCodes.value.filter(isAutoFixable)
  )
}

function clearSelection() {
  selectedCodes.value = new Set()
}

async function fixSelected() {
  if (!selectedCount.value || fixing.value) return
  fixing.value = true
  error.value = ''
  lastFixSummary.value = null
  try {
    const res = await api.post(
      `/repos/${props.repoName}/topics/audit/fix`,
      { issue_codes: [...selectedCodes.value] },
    )
    if (res?.ok) {
      lastFixSummary.value = res
      await refresh()
    } else {
      error.value = res?.error || t('guidance.audit_panel.fix_failed')
    }
  } catch (err) {
    error.value = err?.message || String(err)
  } finally {
    fixing.value = false
  }
}

onMounted(refresh)
</script>

<template>
  <section class="space-y-3" data-testid="audit-panel">
    <header class="flex items-center justify-between gap-3">
      <div>
        <h3 class="text-base font-semibold text-slate-900">{{ t('guidance.audit_panel.title') }}</h3>
        <p class="text-xs text-slate-500">
          {{ t('guidance.audit_panel.subtitle') }}
          <span v-if="!loading && (errorCount || warningCount || infoCount)">
            {{ tally }}
          </span>
          <span v-else-if="!loading">{{ t('guidance.audit_panel.clean') }}</span>
        </p>
      </div>
      <div class="btn-row flex gap-2">
        <Button
          variant="secondary"
          :disabled="loading || fixing"
          @click="refresh"
        >
          {{ loading ? t('common.status.refreshing') : t('common.actions.refresh') }}
        </Button>
        <Button
          v-if="selectableCount > 0"
          variant="primary"
          :disabled="!selectedCount || fixing || loading"
          data-testid="audit-fix-selected"
          @click="fixSelected"
        >
          {{ fixing ? t('guidance.audit_panel.fixing') : t('guidance.audit_panel.fix_selected', { n: selectedCount }) }}
        </Button>
      </div>
    </header>

    <p v-if="error" class="text-sm text-red-700">{{ error }}</p>

    <div v-if="lastFixSummary" class="text-xs text-green-800 bg-green-50 border border-green-200 rounded px-3 py-2">
      {{ t('guidance.audit_panel.fixed') }}
      <span v-if="fixedDeadRefs > 0">
        {{ t('guidance.audit_panel.dead_refs', { n: fixedDeadRefs }, fixedDeadRefs) }}
      </span>
      <span v-if="fixedOrphanEdges > 0">
        {{ ' ' }}{{ t('guidance.audit_panel.orphan_edges', { n: fixedOrphanEdges }, fixedOrphanEdges) }}
      </span>
      {{ t('guidance.audit_panel.across_snapshots', { n: fixedSnapshots }, fixedSnapshots) }}
      <span v-if="lastFixSummary.skipped_codes?.length">
        {{ t('guidance.audit_panel.skipped_manual', { codes: lastFixSummary.skipped_codes.join(', ') }) }}
      </span>
    </div>

    <p v-if="!loading && !issues.length && !error" class="text-sm text-slate-500 italic">
      {{ t('guidance.audit_panel.no_issues') }}
    </p>

    <div v-if="selectableCount > 0" class="flex items-center gap-3 text-xs">
      <Button
        variant="link"
        size="sm"
        @click="selectAllFixable"
      >
        {{ t('guidance.audit_panel.select_all') }}
      </Button>
      <Button
        v-if="selectedCount > 0"
        variant="link"
        size="sm"
        @click="clearSelection"
      >
        {{ t('guidance.audit_panel.clear_n', { n: selectedCount }) }}
      </Button>
    </div>

    <div
      v-for="code in sortedCodes"
      :key="code"
      :class="['border rounded p-3 space-y-1', severityClasses(severityForCode(code))]"
      data-testid="audit-group"
    >
      <div class="flex items-center justify-between">
        <Checkbox
          :disabled="!isAutoFixable(code)"
          :model-value="selectedCodes.has(code)"
          :title="codeHint(code)"
          @update:model-value="toggleCode(code)"
        >
          <code class="text-xs font-semibold">{{ code }}</code>
          <span v-if="!isAutoFixable(code)" class="text-[10px] uppercase tracking-wide text-slate-500 ml-1">{{ codeTag(code) }}</span>
        </Checkbox>
        <span class="text-xs">{{ t('guidance.audit_panel.issue_count', { n: byCode[code].length }, byCode[code].length) }}</span>
      </div>
      <ul class="text-xs space-y-0.5">
        <li v-for="(issue, i) in visibleIssues(code)" :key="i" class="break-words">
          <span>{{ issue.message }}</span>
          <span v-if="issue.topic_ids?.length" class="text-slate-600">
            {{ t('guidance.audit_panel.topics_list', { list: issue.topic_ids.join(', ') }) }}
          </span>
          <span v-if="issue.paths?.length" class="text-slate-600">
            {{ t('guidance.audit_panel.paths_list', { list: issue.paths.join(', ') }) }}
          </span>
        </li>
      </ul>
      <Button
        v-if="hiddenCount(code) > 0 || expandedCodes.has(code)"
        variant="link"
        size="sm"
        :data-testid="`audit-toggle-${code}`"
        @click="toggleExpanded(code)"
      >
        {{ expandedCodes.has(code) ? t('guidance.audit_panel.show_fewer') : t('guidance.audit_panel.show_all', { n: byCode[code].length }) }}
      </Button>
    </div>
  </section>
</template>
