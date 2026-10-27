<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import SuppressButton from './SuppressButton.vue'
import { shortTraceId } from '../../utils/traceFormatters.js'

const props = defineProps({
  ruleId: { type: String, required: true },
  range: { type: String, default: '7d' },
  fallbackSeverity: { type: String, default: null },
  fallbackSource: { type: String, default: null },
})
const emit = defineEmits(['suppression-changed'])
const { t } = useI18n()

const loading = ref(false)
const error = ref(null)
const detail = ref(null)

// Editor+ may mark events as noise. Viewers see suppressed metadata but
// can't change it. Same gate the backend enforces.
const currentUser = api.getStoredUser ? api.getStoredUser() : null
const canSuppress = computed(() => {
  const role = currentUser?.role
  return role === 'admin' || role === 'editor'
})

async function load() {
  loading.value = true
  error.value = null
  try {
    detail.value = await api.get(`/triggers/rules/${encodeURIComponent(props.ruleId)}?range=${encodeURIComponent(props.range)}`)
  } catch (e) {
    error.value = e?.message || t('misc.rule_drawer.load_failed')
  } finally {
    loading.value = false
  }
}

async function onSuppressionChanged() {
  await load()
  emit('suppression-changed')
}

onMounted(load)
watch(() => [props.ruleId, props.range], load)

// Event-row deep link. `view=conversation` overrides the session-view
// localStorage default so users investigating a flagged trigger always
// land in the conversation, regardless of which tab they last used.
function sessionLink(ev) {
  if (!ev.session_id) return null
  const params = new URLSearchParams()
  if (ev.span_id) params.set('span', ev.span_id)
  if (ev.checked_at) params.set('t', ev.checked_at)
  params.set('view', 'conversation')
  return `/trace/sessions/${encodeURIComponent(ev.session_id)}?${params.toString()}`
}

// Top-sessions row link — same conversation-first behavior, no span anchor.
function topSessionLink(sid) {
  return `/trace/sessions/${encodeURIComponent(sid)}?view=conversation`
}
</script>

<template>
  <section class="rule-drawer" :aria-label="t('misc.rule_drawer.aria')">
    <div v-if="loading" class="rule-drawer__loading">{{ t('misc.rule_drawer.loading') }}</div>
    <div v-else-if="error" class="rule-drawer__error">⚠ {{ error }}</div>
    <template v-else-if="detail">
      <!-- Full guide text -->
      <h3 class="rule-drawer__heading">{{ t('misc.rule_drawer.guide_heading') }}</h3>
      <pre v-if="detail.guide" class="rule-drawer__guide">{{ detail.guide }}</pre>
      <p v-else class="rule-drawer__empty">{{ t('misc.rule_drawer.no_guide') }}</p>

      <!-- Two-column tables: files | sessions -->
      <div class="rule-drawer__grid">
        <div>
          <h3 class="rule-drawer__heading">{{ t('misc.rule_drawer.top_files') }}</h3>
          <div v-if="detail.files.length" class="overflow-x-auto">
          <table class="tbl rule-drawer__table">
            <thead>
              <tr><th>{{ t('misc.rule_drawer.col.file') }}</th><th class="text-right">{{ t('misc.rule_drawer.col.checks') }}</th><th class="text-right">{{ t('misc.rule_drawer.col.fires') }}</th><th>{{ t('misc.rule_drawer.col.last') }}</th></tr>
            </thead>
            <tbody>
              <tr v-for="f in detail.files.slice(0, 10)" :key="f.file_path">
                <td><code class="cell-code block truncate" :title="f.file_path">{{ f.file_path }}</code></td>
                <td class="text-right font-mono text-xs">{{ f.checks }}</td>
                <td class="text-right">
                  <span v-if="f.fires > 0" class="badge badge-red">{{ f.fires }}</span>
                  <span v-else class="text-slate-400 font-mono text-xs">0</span>
                </td>
                <td class="text-slate-400 text-xs">{{ f.last_seen }}</td>
              </tr>
            </tbody>
          </table>
          </div>
          <p v-else class="rule-drawer__empty">{{ t('misc.rule_drawer.no_file_activity') }}</p>
        </div>

        <div>
          <h3 class="rule-drawer__heading">{{ t('misc.rule_drawer.top_sessions') }}</h3>
          <div v-if="detail.sessions.length" class="overflow-x-auto">
          <table class="tbl rule-drawer__table">
            <thead>
              <tr><th>{{ t('misc.rule_drawer.col.session') }}</th><th class="text-right">{{ t('misc.rule_drawer.col.checks') }}</th><th class="text-right">{{ t('misc.rule_drawer.col.fires') }}</th><th>{{ t('misc.rule_drawer.col.last') }}</th></tr>
            </thead>
            <tbody>
              <tr v-for="s in detail.sessions.slice(0, 10)" :key="s.session_id || 'unknown'">
                <td>
                  <router-link v-if="s.session_id" :to="topSessionLink(s.session_id)"
                               class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">
                    <code class="cell-code">{{ shortTraceId(s.session_id) }}…</code>
                  </router-link>
                  <span v-else class="text-slate-400 text-xs">{{ t('misc.rule_drawer.unknown') }}</span>
                </td>
                <td class="text-right font-mono text-xs">{{ s.checks }}</td>
                <td class="text-right">
                  <span v-if="s.fires > 0" class="badge badge-red">{{ s.fires }}</span>
                  <span v-else class="text-slate-400 font-mono text-xs">0</span>
                </td>
                <td class="text-slate-400 text-xs">{{ s.last_seen }}</td>
              </tr>
            </tbody>
          </table>
          </div>
          <p v-else class="rule-drawer__empty">{{ t('misc.rule_drawer.no_session_activity') }}</p>
        </div>
      </div>

      <!-- Recent matched events. The full check log (matches + misses)
           lives in /trace/triggers/raw with ?rule=<id> — this list
           narrows to the rows where the rule actually fired plus any
           the user has flagged as noise, so triage can happen in place. -->
      <h3 class="rule-drawer__heading">
        {{ t('misc.rule_drawer.recent_matched') }}
        <span class="rule-drawer__heading-hint">{{ t('misc.rule_drawer.click_hint') }}</span>
      </h3>
      <div v-if="detail.events.length" class="overflow-x-auto">
      <table class="tbl rule-drawer__table">
        <thead>
          <tr>
            <th>{{ t('misc.rule_drawer.col.when') }}</th>
            <th>{{ t('misc.rule_drawer.col.file') }}</th>
            <th>{{ t('misc.rule_drawer.col.session') }}</th>
            <th class="text-right">{{ t('misc.rule_drawer.col.matches') }}</th>
            <th :aria-label="t('misc.rule_drawer.mark_noise_aria')"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="ev in detail.events" :key="ev.id"
              :class="{ 'rule-drawer__event--suppressed': ev.suppressed }">
            <td class="text-slate-400 text-xs whitespace-nowrap">{{ ev.checked_at }}</td>
            <td><code class="cell-code block truncate" :title="ev.file_path">{{ ev.file_path }}</code></td>
            <td>
              <router-link v-if="sessionLink(ev)" :to="sessionLink(ev)"
                           class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">
                <code class="cell-code">{{ shortTraceId(ev.session_id) }}…</code>
              </router-link>
              <span v-else class="text-slate-300 text-xs">-</span>
            </td>
            <td class="text-right">
              <span v-if="ev.suppressed" class="badge badge-gray" :title="ev.suppression?.reason || t('misc.rule_drawer.no_reason')">
                {{ t('misc.rule_drawer.noise_by', { user: ev.suppression?.suppressed_by_username || t('misc.rule_drawer.unknown') }) }}
              </span>
              <span v-else-if="ev.triggered" class="badge badge-red">{{ ev.match_count }}</span>
              <span v-else class="text-slate-400 font-mono text-xs">0</span>
            </td>
            <td class="text-right">
              <SuppressButton
                v-if="canSuppress"
                :trigger-id="ev.id"
                :suppressed="ev.suppressed"
                :enabled="!!ev.triggered"
                @changed="onSuppressionChanged"
              />
            </td>
          </tr>
        </tbody>
      </table>
      </div>
      <p v-else class="rule-drawer__empty">{{ t('misc.rule_drawer.no_events') }}</p>

      <!-- Actions -->
      <div class="rule-drawer__actions">
        <router-link :to="`/rules/${encodeURIComponent(ruleId)}`" class="btn btn-primary text-xs">
          {{ t('misc.rule_drawer.edit_rule') }}
        </router-link>
        <router-link :to="`/trace/triggers/raw?rule=${encodeURIComponent(ruleId)}`" class="btn btn-secondary text-xs">
          {{ t('misc.rule_drawer.view_raw') }}
        </router-link>
      </div>
    </template>
  </section>
</template>

<style scoped>
.rule-drawer {
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px solid var(--color-slate-200);
}
.rule-drawer__heading {
  font-size: 12px;
  font-weight: 600;
  color: var(--color-blue-800);
  margin: 0 0 8px 0;
  text-transform: none;
}
.rule-drawer__heading-hint {
  font-weight: 400;
  font-size: 11px;
  color: var(--color-slate-400);
  margin-left: 8px;
}
.rule-drawer__guide {
  background: var(--color-slate-800);
  color: var(--color-emerald-200);
  border-radius: 4px;
  padding: 12px 14px;
  font-size: 12px;
  margin: 0 0 16px 0;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  white-space: pre-wrap;
  word-break: break-word;
}
/* minmax(0,…) tracks: plain 1fr floors at the tables' min-content width,
   which grows the inner overflow-x-auto wrappers past the viewport instead
   of letting them scroll. */
.rule-drawer__grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 24px;
  margin-bottom: 16px;
}
@media (min-width: 768px) {
  .rule-drawer__grid { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
}
.rule-drawer__table { margin-bottom: 4px; }
.rule-drawer__empty {
  font-size: 12px;
  color: var(--color-slate-400);
  font-style: italic;
  margin: 4px 0 16px 0;
}
.rule-drawer__loading,
.rule-drawer__error {
  font-size: 12px;
  color: var(--color-slate-500);
  padding: 8px 0;
}
.rule-drawer__error { color: var(--color-red-700); }
.rule-drawer__actions {
  display: flex;
  gap: 8px;
  margin-top: 12px;
}

.rule-drawer__event--suppressed > td {
  color: var(--color-slate-400);
  text-decoration: line-through;
  text-decoration-color: var(--color-slate-300);
}
.rule-drawer__event--suppressed > td:last-child {
  /* Keep the action button readable — only the data columns strike. */
  text-decoration: none;
}

.rule-drawer__suppress-btn {
  background: transparent;
  border: 1px solid transparent;
  border-radius: 4px;
  padding: 2px 6px;
  cursor: pointer;
  font-size: 13px;
  line-height: 1;
}
.rule-drawer__suppress-btn:hover:not(:disabled) {
  background: var(--color-slate-100);
  border-color: var(--color-slate-300);
}
.rule-drawer__suppress-btn:disabled {
  opacity: 0.4;
  cursor: wait;
}
</style>
