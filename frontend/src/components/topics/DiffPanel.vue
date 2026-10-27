<script setup>
/**
 * DiffPanel — the keystone of Phase C.
 *
 * Replaces the asymmetric Accept / Replace / Merge buttons with one
 * Apply workflow:
 *   1. Show the user a *previewable* diff of what would happen.
 *   2. Let them toggle resolution checkboxes for the three filter
 *      flags (prune_orphan_edges, drop_dead_refs, dedupe_aliases).
 *   3. Apply when the post-resolution diff has no introduced_errors.
 *
 * Always recompute the diff server-side — the panel sends
 * (strategy, target, options) to /diff, never the diff itself. That
 * keeps the prospective_graph fresh even if other accepts landed
 * between the user opening the panel and clicking Apply.
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import { defaultApplyOptions, initialApplyStrategy, proposalTopicPath } from '../../utils/proposalApply'
import Button from '../ui/Button.vue'
import Checkbox from '../ui/Checkbox.vue'
import Select from '../ui/Select.vue'
import WikiContentDiff from './WikiContentDiff.vue'
import WordDiffInline from './WordDiffInline.vue'

const props = defineProps({
  repoName: { type: String, required: true },
  proposalId: { type: String, required: true },
  topic: { type: Object, required: true },         // proposed topic dict
  approvedTopicIds: { type: Array, default: () => [] },
})

const emit = defineEmits(['applied', 'cancelled'])
const { t } = useI18n()

// ── State ──────────────────────────────────────────────────────────

const strategy = ref('create')
const targetTopicId = ref('')
const options = ref(defaultApplyOptions())

const diff = ref(null)
const droppedItems = ref(null)
const rawIntroducedErrors = ref([])
const wikiBefore = ref('')
const wikiAfter = ref('')
const loadingDiff = ref(false)
const applying = ref(false)
const error = ref('')

// Default the strategy on first /diff response.
const validStrategies = computed(() => {
  if (!diff.value) return ['create', 'replace', 'merge']
  const byTopic = diff.value.valid_strategies_by_topic || {}
  return byTopic[diff.value.proposed_topic_id] || []
})

const canApply = computed(() => {
  if (!diff.value || applying.value || loadingDiff.value) return false
  if (strategy.value === 'merge' && !targetTopicId.value) return false
  return diff.value.is_applyable
})

const mergeTargets = computed(() =>
  (props.approvedTopicIds || []).filter(id => id !== props.topic.id)
)
const mergeDisabled = computed(() => mergeTargets.value.length === 0)

function isStrategyDisabled(s) {
  if (s === 'merge' && mergeDisabled.value) return true
  return !validStrategies.value.includes(s) && !!diff.value
}

const introducedErrors = computed(() => diff.value?.introduced_errors || [])
const graphWarnings = computed(() => diff.value?.graph_warnings || [])
const topicDeltas = computed(() => diff.value?.topic_deltas || [])

// ── Diff fetch ─────────────────────────────────────────────────────

// Request body shared by /diff and /apply — same (strategy, target,
// options) contract; the server recomputes the diff from it either way.
function applyRequestBody() {
  return {
    strategy: strategy.value,
    target_topic_id: strategy.value === 'merge' ? targetTopicId.value || null : null,
    options: options.value,
  }
}

function ingestDiffResult(res) {
  diff.value = res.diff
  droppedItems.value = res.dropped_items
  rawIntroducedErrors.value = res.raw_introduced_errors || []
  wikiBefore.value = res.wiki_before || ''
  wikiAfter.value = res.wiki_after || ''
  // If the strategy we just sent isn't valid for this topic (e.g. parent
  // passed stale approvedTopicIds and we auto-picked 'replace' for a topic
  // no longer in the approved graph), switch to the first backend-validated
  // option; the watcher re-fires fetchDiff with the corrected strategy.
  const validForTopic = (diff.value.valid_strategies_by_topic || {})[diff.value.proposed_topic_id] || []
  if (validForTopic.length && !validForTopic.includes(strategy.value)) {
    strategy.value = validForTopic[0]
  }
}

async function fetchDiff() {
  loadingDiff.value = true
  error.value = ''
  try {
    const url = proposalTopicPath(props.repoName, props.proposalId, props.topic.id, 'diff')
    const res = await api.post(url, applyRequestBody())
    if (res?.ok) ingestDiffResult(res)
    else error.value = res?.error || t('guidance.diff_panel.err_compute_diff')
  } catch (err) {
    error.value = err?.message || String(err)
  } finally {
    loadingDiff.value = false
  }
}

// Watch all inputs that affect the diff — debounce-free is fine for
// human-driven changes (radio + checkbox), no typing involved.
watch(
  [strategy, targetTopicId, () => ({ ...options.value })],
  () => { fetchDiff() },
  { deep: false },
)

onMounted(() => {
  // Pick the most natural starting strategy: if the topic id collides
  // with an approved one, default to replace; otherwise create.
  strategy.value = initialApplyStrategy(props.topic.id, props.approvedTopicIds)
  fetchDiff()
})

watch(mergeDisabled, (disabled) => {
  if (disabled && strategy.value === 'merge') {
    strategy.value = initialApplyStrategy(props.topic.id, props.approvedTopicIds)
  }
})

// ── Apply ──────────────────────────────────────────────────────────

async function apply() {
  applying.value = true
  error.value = ''
  try {
    const url = proposalTopicPath(props.repoName, props.proposalId, props.topic.id, 'apply')
    const res = await api.post(url, applyRequestBody())
    if (res?.ok) {
      emit('applied', { snapshotId: res.snapshot_id, alreadyApplied: !!res.already_applied })
      return
    }
    // 400 path: server returned the resolved diff so the UI can render
    // unresolved errors inline. Replace our diff state with the fresh
    // server-computed one — that's the source of truth.
    if (res?.diff) {
      diff.value = res.diff
      droppedItems.value = res.dropped_items
    }
    error.value = res?.error === 'unresolvable_errors'
      ? t('guidance.diff_panel.err_resolve_remaining')
      : (res?.error || t('guidance.diff_panel.err_apply_failed'))
  } catch (err) {
    error.value = err?.message || String(err)
  } finally {
    applying.value = false
  }
}

// ── Display helpers ───────────────────────────────────────────────

function severityColor(severity) {
  if (severity === 'error') return 'red'
  if (severity === 'warning') return 'amber'
  return 'slate'
}

const KIND_BADGE = {
  create: 'bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-200',
  replace: 'bg-blue-50 text-blue-700 ring-1 ring-inset ring-blue-200',
  merge: 'bg-violet-50 text-violet-700 ring-1 ring-inset ring-violet-200',
  update: 'bg-blue-50 text-blue-700 ring-1 ring-inset ring-blue-200',
}

function kindBadgeClass(kind) {
  return KIND_BADGE[kind] || 'bg-slate-100 text-slate-700 ring-1 ring-inset ring-slate-200'
}

function deltaIsEmpty(d) {
  return !d.alias_adds.length && !d.alias_removes.length
    && !d.ref_adds.length && !d.ref_removes.length
    && !d.edge_adds.length && !d.edge_removes.length
    && !d.scalar_changes.length
}
</script>

<template>
  <div class="diffpanel" data-testid="diff-panel">
    <!-- Header -->
    <header class="diffpanel__header">
      <div class="min-w-0">
        <div class="text-[0.6875rem] font-semibold uppercase tracking-[0.08em] text-slate-400">
          {{ t('guidance.diff_panel.apply_proposal') }}
        </div>
        <h4 class="mt-0.5 text-base font-semibold text-slate-900 truncate">
          <code class="diffpanel__topic-id">{{ topic.id }}</code>
        </h4>
      </div>
      <Button
        variant="ghost"
        size="icon"
        class="diffpanel__close"
        :aria-label="t('common.actions.cancel')"
        :disabled="applying"
        @click="$emit('cancelled')"
      >
        <svg viewBox="0 0 20 20" fill="currentColor" class="w-4 h-4" aria-hidden="true">
          <path d="M6.28 5.22a.75.75 0 0 0-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 1 0 1.06 1.06L10 11.06l3.72 3.72a.75.75 0 1 0 1.06-1.06L11.06 10l3.72-3.72a.75.75 0 0 0-1.06-1.06L10 8.94 6.28 5.22Z"/>
        </svg>
      </Button>
    </header>

    <div class="diffpanel__body">
      <!-- Strategy: segmented control -->
      <section class="diffpanel__section">
        <div class="diffpanel__section-label">{{ t('guidance.diff_panel.strategy_heading') }}</div>
        <div class="diffpanel__segmented" role="radiogroup" :aria-label="t('guidance.diff_panel.strategy_aria')">
          <button
            v-for="s in ['create', 'replace', 'merge']"
            :key="s"
            type="button"
            role="radio"
            :aria-checked="strategy === s"
            :disabled="isStrategyDisabled(s)"
            class="diffpanel__segment focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
            :class="{ 'diffpanel__segment--active': strategy === s }"
            :title="s === 'merge' && mergeDisabled ? t('guidance.diff_panel.merge_disabled_title') : ''"
            @click="strategy = s"
          >
            <span class="diffpanel__segment-label">{{ t(`guidance.diff_panel.strategy.${s}.label`) }}</span>
            <span class="diffpanel__segment-desc">{{ t(`guidance.diff_panel.strategy.${s}.desc`) }}</span>
          </button>
        </div>

        <div v-if="strategy === 'merge'" class="diffpanel__merge-target">
          <template v-if="mergeTargets.length">
            <label class="diffpanel__merge-label">{{ t('guidance.diff_panel.merge_into') }}</label>
            <Select
              v-model="targetTopicId"
              :options="mergeTargets"
              :placeholder="t('guidance.diff_panel.pick_topic')"
              class="topics-input text-xs"
              :aria-label="t('guidance.diff_panel.merge_into')"
              data-testid="diff-merge-target"
            />
          </template>
          <div v-else class="diffpanel__merge-empty">
            <svg viewBox="0 0 20 20" fill="currentColor" class="w-4 h-4 flex-shrink-0" aria-hidden="true">
              <path fill-rule="evenodd" d="M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Zm-7-4a1 1 0 1 1-2 0 1 1 0 0 1 2 0ZM9 9a.75.75 0 0 0 0 1.5h.253a.25.25 0 0 1 .244.304l-.459 2.066A1.75 1.75 0 0 0 10.747 15H11a.75.75 0 0 0 0-1.5h-.253a.25.25 0 0 1-.244-.304l.459-2.066A1.75 1.75 0 0 0 9.253 9H9Z" clip-rule="evenodd"/>
            </svg>
            <i18n-t keypath="guidance.diff_panel.no_merge_targets" tag="span" scope="global">
              <template #create><strong>{{ t('guidance.diff_panel.strategy.create.label') }}</strong></template>
              <template #replace><strong>{{ t('guidance.diff_panel.strategy.replace.label') }}</strong></template>
            </i18n-t>
          </div>
        </div>
      </section>

      <!-- Resolution options -->
      <section class="diffpanel__section">
        <div class="diffpanel__section-label">{{ t('guidance.diff_panel.resolution') }}</div>
        <ul class="diffpanel__options">
          <li>
            <Checkbox v-model="options.prune_orphan_edges" class="diffpanel__option">
              <span>
                <span class="diffpanel__option-title">{{ t('guidance.diff_panel.opt_prune_title') }}</span>
                <span class="diffpanel__option-hint">{{ t('guidance.diff_panel.opt_prune_hint') }}</span>
              </span>
            </Checkbox>
          </li>
          <li>
            <Checkbox v-model="options.drop_dead_refs" class="diffpanel__option">
              <span>
                <span class="diffpanel__option-title">{{ t('guidance.diff_panel.opt_dead_refs') }}</span>
              </span>
            </Checkbox>
          </li>
          <li>
            <Checkbox v-model="options.dedupe_aliases" class="diffpanel__option">
              <span>
                <span class="diffpanel__option-title">{{ t('guidance.diff_panel.opt_dedupe') }}</span>
              </span>
            </Checkbox>
          </li>
        </ul>
      </section>

      <!-- Loading -->
      <div v-if="loadingDiff" class="diffpanel__hint">
        <span class="diffpanel__spinner" aria-hidden="true"></span>
        {{ t('guidance.diff_panel.recomputing') }}
      </div>

      <!-- Introduced errors (block apply) -->
      <section
        v-if="introducedErrors.length"
        class="diffpanel__callout diffpanel__callout--error"
        data-testid="diff-introduced-errors"
      >
        <div class="diffpanel__callout-head">
          <svg viewBox="0 0 20 20" fill="currentColor" class="w-4 h-4" aria-hidden="true">
            <path fill-rule="evenodd" d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm-.75-12a.75.75 0 0 1 1.5 0v4.5a.75.75 0 0 1-1.5 0V6Zm.75 8.25a.9.9 0 1 0 0-1.8.9.9 0 0 0 0 1.8Z" clip-rule="evenodd"/>
          </svg>
          <span>{{ t('guidance.diff_panel.introduced_errors', { count: introducedErrors.length }) }}</span>
        </div>
        <ul class="diffpanel__issue-list">
          <li v-for="(issue, i) in introducedErrors" :key="i">
            <code class="diffpanel__code">{{ issue.code }}</code>
            <span>{{ issue.message }}</span>
          </li>
        </ul>
      </section>

      <!-- Topic deltas -->
      <section v-if="topicDeltas.length" class="diffpanel__section">
        <div class="diffpanel__section-label">{{ t('guidance.diff_panel.changes') }}</div>
        <div class="space-y-2">
          <article v-for="delta in topicDeltas" :key="delta.topic_id" class="diffpanel__delta">
            <header class="diffpanel__delta-head">
              <span class="diffpanel__kind-badge" :class="kindBadgeClass(delta.kind)">{{ delta.kind }}</span>
              <code class="diffpanel__topic-id diffpanel__topic-id--sm">{{ delta.topic_id }}</code>
            </header>

            <p v-if="deltaIsEmpty(delta)" class="diffpanel__empty">{{ t('guidance.diff_panel.no_changes') }}</p>

            <div v-else class="diffpanel__delta-body">
              <!-- Scalar field changes -->
              <dl v-if="delta.scalar_changes.length" class="diffpanel__fields">
                <div v-for="(s, i) in delta.scalar_changes" :key="'sc-' + i" class="diffpanel__field">
                  <dt>{{ s.field }}</dt>
                  <dd>
                    <span v-if="!s.before && !s.after" class="diffpanel__field-empty">—</span>
                    <WordDiffInline v-else :before="s.before || ''" :after="s.after || ''" />
                  </dd>
                </div>
              </dl>

              <!-- Aliases -->
              <div v-if="delta.alias_adds.length || delta.alias_removes.length" class="diffpanel__group">
                <div class="diffpanel__group-label">{{ t('guidance.diff_panel.aliases') }}</div>
                <ul>
                  <li v-for="(a, i) in delta.alias_adds" :key="'aa-' + i" class="diffpanel__add">
                    <span class="diffpanel__sign diffpanel__sign--add">+</span>
                    <span>{{ a }}</span>
                  </li>
                  <li v-for="(a, i) in delta.alias_removes" :key="'ar-' + i" class="diffpanel__remove">
                    <span class="diffpanel__sign diffpanel__sign--remove">−</span>
                    <span>{{ a }}</span>
                  </li>
                </ul>
              </div>

              <!-- Refs -->
              <div v-if="delta.ref_adds.length || delta.ref_removes.length" class="diffpanel__group">
                <div class="diffpanel__group-label">{{ t('guidance.diff_panel.references') }}</div>
                <ul>
                  <li v-for="(r, i) in delta.ref_adds" :key="'rfa-' + i" class="diffpanel__add">
                    <span class="diffpanel__sign diffpanel__sign--add">+</span>
                    <code class="diffpanel__path">{{ r.path }}</code>
                    <span class="diffpanel__role">{{ r.role }}</span>
                    <span v-if="r.tier && r.tier !== 'primary'" class="diffpanel__role">{{ r.tier }}</span>
                  </li>
                  <li v-for="(r, i) in delta.ref_removes" :key="'rfr-' + i" class="diffpanel__remove">
                    <span class="diffpanel__sign diffpanel__sign--remove">−</span>
                    <code class="diffpanel__path">{{ r.path }}</code>
                    <span class="diffpanel__role">{{ r.role }}</span>
                    <span v-if="r.tier && r.tier !== 'primary'" class="diffpanel__role">{{ r.tier }}</span>
                  </li>
                </ul>
              </div>

              <!-- Edges -->
              <div v-if="delta.edge_adds.length || delta.edge_removes.length" class="diffpanel__group">
                <div class="diffpanel__group-label">{{ t('guidance.diff_panel.edges') }}</div>
                <ul>
                  <li v-for="(e, i) in delta.edge_adds" :key="'ea-' + i" class="diffpanel__add">
                    <span class="diffpanel__sign diffpanel__sign--add">+</span>
                    <span>→ <code class="diffpanel__path">{{ e.target }}</code></span>
                    <span class="diffpanel__role">{{ e.type }}</span>
                  </li>
                  <li v-for="(e, i) in delta.edge_removes" :key="'er-' + i" class="diffpanel__remove">
                    <span class="diffpanel__sign diffpanel__sign--remove">−</span>
                    <span>→ <code class="diffpanel__path">{{ e.target }}</code></span>
                    <span class="diffpanel__role">{{ e.type }}</span>
                  </li>
                </ul>
              </div>
            </div>
          </article>
        </div>
      </section>

      <!-- Wiki content diff -->
      <section v-if="!loadingDiff && diff" class="diffpanel__section" data-testid="diff-wiki-content">
        <div class="diffpanel__section-label">{{ t('guidance.diff_panel.wiki_content') }}</div>
        <WikiContentDiff
          :before="wikiBefore"
          :after="wikiAfter"
          :before-label="t('guidance.diff_panel.label_approved')"
          :after-label="t('guidance.diff_panel.label_proposed')"
        />
      </section>

      <!-- Dropped items (silently filtered) -->
      <section
        v-if="droppedItems && (droppedItems.orphan_edges.length || droppedItems.dead_refs.length || droppedItems.duplicate_aliases.length)"
        class="diffpanel__callout diffpanel__callout--muted"
        data-testid="diff-dropped-items"
      >
        <div class="diffpanel__callout-head">{{ t('guidance.diff_panel.silently_filtered') }}</div>
        <ul class="diffpanel__issue-list diffpanel__issue-list--muted">
          <li v-for="(item, i) in droppedItems.orphan_edges" :key="'oe-' + i">
            {{ t('guidance.diff_panel.orphan_edge') }} <code class="diffpanel__code">{{ item.topic_id }}</code> → <code class="diffpanel__code">{{ item.target }}</code> <span class="diffpanel__role">{{ item.type }}</span>
          </li>
          <li v-for="(item, i) in droppedItems.dead_refs" :key="'dr-' + i">
            {{ t('guidance.diff_panel.dead_ref') }} <code class="diffpanel__code">{{ item.topic_id }}</code> → <code class="diffpanel__code">{{ item.path }}</code> <span class="diffpanel__role">{{ item.role }}</span>
          </li>
          <li v-for="(item, i) in droppedItems.duplicate_aliases" :key="'da-' + i">
            {{ t('guidance.diff_panel.duplicate_alias') }} <code class="diffpanel__code">{{ item.topic_id }}</code> → "{{ item.alias }}"
          </li>
        </ul>
      </section>

      <!-- Pre-existing rot (advisory) -->
      <section v-if="graphWarnings.length" class="diffpanel__callout diffpanel__callout--warn">
        <div class="diffpanel__callout-head">
          <svg viewBox="0 0 20 20" fill="currentColor" class="w-4 h-4" aria-hidden="true">
            <path fill-rule="evenodd" d="M8.485 2.495c.673-1.167 2.357-1.167 3.03 0l6.28 10.875c.673 1.167-.17 2.625-1.516 2.625H3.72c-1.347 0-2.189-1.458-1.515-2.625L8.485 2.495ZM10 6a.75.75 0 0 1 .75.75v3.5a.75.75 0 1 1-1.5 0v-3.5A.75.75 0 0 1 10 6Zm0 9a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" clip-rule="evenodd"/>
          </svg>
          <span>{{ t('guidance.diff_panel.graph_rot', { count: graphWarnings.length }) }}</span>
        </div>
        <p class="text-[0.75rem] text-amber-700 mb-1.5">
          {{ t('guidance.diff_panel.graph_rot_note') }}
        </p>
        <ul class="diffpanel__issue-list">
          <li v-for="(w, i) in graphWarnings" :key="i">
            <code class="diffpanel__code">{{ w.code }}</code>
            <span>{{ w.message }}</span>
          </li>
        </ul>
      </section>
    </div>

    <!-- Footer / actions -->
    <footer class="diffpanel__footer">
      <div v-if="error" class="diffpanel__error" data-testid="diff-error">{{ error }}</div>
      <div class="diffpanel__footer-actions">
        <Button
          variant="secondary"
          :disabled="applying"
          @click="$emit('cancelled')"
        >
          {{ t('common.actions.cancel') }}
        </Button>
        <Button
          variant="primary"
          :disabled="!canApply"
          data-testid="diff-apply"
          @click="apply"
        >
          {{ applying ? t('guidance.diff_panel.applying') : t('common.actions.apply') }}
        </Button>
      </div>
    </footer>
  </div>
</template>

<style scoped>
/* ── Shell ──────────────────────────────────────────────────────── */
.diffpanel {
  background: var(--color-white);
  border: 1px solid var(--color-slate-200);
  border-radius: 0.75rem;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04), 0 8px 24px -12px rgba(15, 23, 42, 0.08);
  overflow: hidden;
  font-size: 0.8125rem;
  color: var(--color-slate-900);
}

.diffpanel code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.75rem;
}

/* ── Header ─────────────────────────────────────────────────────── */
.diffpanel__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.75rem;
  padding: 0.875rem 1rem;
  border-bottom: 1px solid var(--color-slate-100);
  background: linear-gradient(180deg, var(--color-gray-50) 0%, var(--color-white) 100%);
}

.diffpanel__topic-id {
  display: inline-block;
  padding: 0.125rem 0.5rem;
  background: var(--color-slate-100);
  border-radius: 0.375rem;
  color: var(--color-slate-800);
  font-weight: 500;
  font-size: 0.8125rem;
}
.diffpanel__topic-id--sm {
  padding: 0.0625rem 0.375rem;
  font-size: 0.75rem;
}

.diffpanel__close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1.75rem;
  height: 1.75rem;
  border-radius: 0.5rem;
  color: var(--color-slate-500);
  background: transparent;
  border: 1px solid transparent;
  cursor: pointer;
  flex-shrink: 0;
  transition: background-color 150ms, color 150ms, border-color 150ms;
}
.diffpanel__close:hover { background: var(--color-slate-100); color: var(--color-slate-900); }
.diffpanel__close:disabled { opacity: 0.5; cursor: not-allowed; }
.diffpanel__close:focus-visible {
  outline: none;
  border-color: var(--color-blue-500);
  box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.25);
}

/* ── Body ───────────────────────────────────────────────────────── */
.diffpanel__body {
  padding: 1rem;
  display: flex;
  flex-direction: column;
  gap: 1.125rem;
}

.diffpanel__section { display: flex; flex-direction: column; gap: 0.5rem; }
.diffpanel__section-label {
  font-size: 0.6875rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--color-slate-500);
}

/* ── Segmented strategy control ─────────────────────────────────── */
.diffpanel__segmented {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0.375rem;
  padding: 0.25rem;
  background: var(--color-slate-100);
  border-radius: 0.625rem;
}

.diffpanel__segment {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0.125rem;
  padding: 0.5rem 0.75rem;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 0.5rem;
  cursor: pointer;
  text-align: left;
  color: var(--color-slate-600);
  transition: background-color 150ms, color 150ms, box-shadow 150ms, border-color 150ms;
}
.diffpanel__segment:hover:not(:disabled):not(.diffpanel__segment--active) {
  background: rgba(255, 255, 255, 0.6);
  color: var(--color-slate-900);
}
.diffpanel__segment--active {
  background: var(--color-white);
  color: var(--color-slate-900);
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08), 0 1px 0 rgba(255, 255, 255, 0.5) inset;
  border-color: var(--color-slate-200);
}
.diffpanel__segment:disabled { opacity: 0.4; cursor: not-allowed; }
.diffpanel__segment:focus-visible {
  outline: none;
  border-color: var(--color-blue-500);
  box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.25);
}

.diffpanel__segment-label { font-size: 0.8125rem; font-weight: 600; line-height: 1.1; }
.diffpanel__segment-desc { font-size: 0.6875rem; color: var(--color-slate-400); line-height: 1.2; }
.diffpanel__segment--active .diffpanel__segment-desc { color: var(--color-slate-500); }

/* ── Resolution options ─────────────────────────────────────────── */
.diffpanel__options { list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 0.25rem; }
.diffpanel__option {
  display: flex;
  align-items: flex-start;
  gap: 0.625rem;
  padding: 0.5rem 0.625rem;
  border-radius: 0.5rem;
  cursor: pointer;
  transition: background-color 150ms;
}
.diffpanel__option:hover { background: var(--color-slate-50); }
.diffpanel__option input[type="checkbox"] {
  margin-top: 0.125rem;
  accent-color: var(--color-blue-600);
  width: 0.875rem;
  height: 0.875rem;
  flex-shrink: 0;
}
.diffpanel__option input[type="checkbox"]:focus-visible {
  outline: 2px solid var(--color-blue-500);
  outline-offset: 2px;
}
.diffpanel__option > span:last-child { display: flex; flex-direction: column; gap: 0.125rem; }
.diffpanel__option-title { font-size: 0.8125rem; color: var(--color-slate-900); line-height: 1.3; }
.diffpanel__option-hint { font-size: 0.6875rem; color: var(--color-slate-400); }

/* ── Hint / spinner ─────────────────────────────────────────────── */
.diffpanel__hint {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.75rem;
  color: var(--color-slate-500);
}
.diffpanel__spinner {
  width: 0.75rem;
  height: 0.75rem;
  border: 2px solid var(--color-slate-300);
  border-top-color: var(--color-blue-600);
  border-radius: 999px;
  animation: diffpanel-spin 700ms linear infinite;
}
@keyframes diffpanel-spin { to { transform: rotate(360deg); } }

/* ── Callouts ───────────────────────────────────────────────────── */
.diffpanel__callout {
  border-radius: 0.625rem;
  padding: 0.625rem 0.75rem;
  border: 1px solid;
  display: flex;
  flex-direction: column;
  gap: 0.375rem;
}
.diffpanel__callout--error { background: var(--color-red-50); border-color: var(--color-red-200); color: var(--color-red-800); }
.diffpanel__callout--warn  { background: var(--color-amber-50); border-color: var(--color-amber-200); color: var(--color-amber-800); }
.diffpanel__callout--muted { background: var(--color-slate-50); border-color: var(--color-slate-200); color: var(--color-slate-600); }

.diffpanel__callout-head {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  font-size: 0.75rem;
  font-weight: 600;
}

.diffpanel__issue-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 0.25rem; font-size: 0.75rem; }
.diffpanel__issue-list li { display: flex; align-items: flex-start; gap: 0.375rem; flex-wrap: wrap; }
.diffpanel__issue-list--muted li { color: var(--color-slate-600); }

.diffpanel__code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.6875rem;
  padding: 0.0625rem 0.3125rem;
  background: rgba(15, 23, 42, 0.06);
  border-radius: 0.25rem;
  color: inherit;
}

/* ── Delta cards ────────────────────────────────────────────────── */
.diffpanel__delta {
  border: 1px solid var(--color-slate-200);
  border-radius: 0.625rem;
  background: var(--color-white);
  overflow: hidden;
}
.diffpanel__delta-head {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.5rem 0.75rem;
  background: var(--color-slate-50);
  border-bottom: 1px solid var(--color-slate-200);
}
.diffpanel__kind-badge {
  font-size: 0.6875rem;
  font-weight: 600;
  text-transform: lowercase;
  padding: 0.125rem 0.5rem;
  border-radius: 999px;
}
.diffpanel__delta-body {
  padding: 0.625rem 0.75rem;
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.diffpanel__empty {
  padding: 0.75rem;
  font-size: 0.75rem;
  color: var(--color-slate-400);
  font-style: italic;
}

/* ── Scalar field diff ──────────────────────────────────────────── */
.diffpanel__fields { display: flex; flex-direction: column; gap: 0.375rem; margin: 0; }
.diffpanel__field {
  display: grid;
  grid-template-columns: 5.5rem 1fr;
  align-items: baseline;
  gap: 0.625rem;
  font-size: 0.75rem;
}
.diffpanel__field dt {
  font-weight: 500;
  color: var(--color-slate-500);
  text-transform: capitalize;
}
.diffpanel__field dd {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 0.375rem;
  flex-wrap: wrap;
  color: var(--color-slate-900);
}
.diffpanel__field-empty { color: var(--color-slate-300); }
.diffpanel__field dd { max-width: 100%; }

/* ── Merge target empty / picker ────────────────────────────────── */
.diffpanel__merge-target {
  margin-top: 0.625rem;
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
}
.diffpanel__merge-label {
  font-size: 0.75rem;
  font-weight: 500;
  color: var(--color-slate-600);
}
.diffpanel__merge-target .topics-input {
  flex: 1;
  max-width: 18rem;
}
.diffpanel__merge-empty {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.5rem 0.75rem;
  font-size: 0.75rem;
  color: var(--color-amber-800);
  background: var(--color-amber-50);
  border: 1px solid var(--color-amber-200);
  border-radius: 0.5rem;
  width: 100%;
}

/* ── Add / remove groups ────────────────────────────────────────── */
.diffpanel__group { display: flex; flex-direction: column; gap: 0.25rem; }
.diffpanel__group-label {
  font-size: 0.6875rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--color-slate-400);
}
.diffpanel__group ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 0.125rem; }
.diffpanel__group li {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.75rem;
  padding: 0.1875rem 0;
}
.diffpanel__sign {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1rem;
  height: 1rem;
  border-radius: 0.25rem;
  font-weight: 700;
  font-size: 0.75rem;
  line-height: 1;
  flex-shrink: 0;
}
.diffpanel__sign--add    { background: var(--color-green-100); color: var(--color-green-700); }
.diffpanel__sign--remove { background: var(--color-red-100); color: var(--color-red-700); }
.diffpanel__add    { color: var(--color-green-800); }
.diffpanel__remove { color: var(--color-red-800); }

.diffpanel__path {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.6875rem;
  color: inherit;
  background: transparent;
}
.diffpanel__role {
  font-size: 0.6875rem;
  color: var(--color-slate-400);
  padding: 0.0625rem 0.3125rem;
  background: var(--color-slate-100);
  border-radius: 0.25rem;
}

/* ── Footer ─────────────────────────────────────────────────────── */
.diffpanel__footer {
  border-top: 1px solid var(--color-slate-100);
  padding: 0.75rem 1rem;
  background: var(--color-gray-50);
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.diffpanel__error {
  font-size: 0.75rem;
  color: var(--color-red-700);
  background: var(--color-red-50);
  border: 1px solid var(--color-red-200);
  padding: 0.375rem 0.625rem;
  border-radius: 0.5rem;
}
.diffpanel__footer-actions {
  display: flex;
  justify-content: flex-end;
  gap: 0.5rem;
}
.diffpanel__footer-actions .btn:focus-visible {
  outline: none;
  box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.4);
}
</style>
