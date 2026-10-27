<script setup>
import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter, RouterLink } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import Breadcrumb from '../components/Breadcrumb.vue'
import ChannelRow from '../components/ChannelRow.vue'
import PatternTagsEditor from '../components/PatternTagsEditor.vue'
import PatternContentEditor from '../components/PatternContentEditor.vue'
import PatternDescriptionEditor from '../components/PatternDescriptionEditor.vue'
import PatternProjectsPicker from '../components/PatternProjectsPicker.vue'
import PatternRulesPanel from '../components/PatternRulesPanel.vue'
import Button from '../components/ui/Button.vue'
import Tabs from '../components/ui/Tabs.vue'
import { useFlash } from '../composables/useFlash'
import { useConfirm } from '../composables/useConfirm'
import { useTabRoute } from '../composables/useTabRoute'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const { flash } = useFlash()
const { confirm } = useConfirm()
const data = ref(null)
const loading = ref(true)

const activeTab = useTabRoute({ default: 'content', valid: ['overview', 'content', 'rules'] })

// Project deployments
const deployments = ref([])
const repos = ref([])

// Tag editing

// Content editing

// Description editing

const notFound = ref(false)

const provider = computed(() => data.value?.provider || {})
const projectSubpath = computed(() => provider.value.project_subpath || '.claude/skills')

async function load() {
  // Wiki rows share the pattern_docs table with `source_kind='wiki'`
  // and surface in the patterns dense search, but they have no
  // pattern detail page. Slug shape is `wiki/<repo>/<topic-id>` —
  // route the user to the topics workspace where the wiki preview
  // panel already renders that page. Covers direct URL navigation,
  // stale bookmarks, and any caller that builds /patterns/<slug>
  // links without consulting source_kind.
  const slug = route.params.slug || ''
  if (slug.startsWith('wiki/')) {
    const parts = slug.split('/')
    const repoName = parts[1]
    const topicId = parts.slice(2).join('/')
    if (repoName && topicId) {
      router.replace({
        path: `/repos/${repoName}/topics`,
        query: { tab: 'wiki', topic: topicId },
      })
      return
    }
  }
  try {
    data.value = await api.get(`/patterns/${route.params.slug}`)
    await loadDeployments()
  } catch (err) {
    notFound.value = true
  } finally {
    loading.value = false
  }
}

async function loadRepos() {
  if (repos.value.length) return
  repos.value = (await api.get('/repos')).repos || []
}

async function loadDeployments() {
  if (!data.value?.skill_id) return
  const result = await api.get(`/skills/${data.value.skill_id}/deployments`)
  deployments.value = result?.deployments || []
  await loadRepos()
}

onMounted(load)



async function skillAction(action, opts = {}) {
  const result = await api.post(`/skills/${data.value.skill_id}/${action}`, opts)
  if (!result.ok) {
    if (result.confirm_force) {
      const ok = await confirm(t('guidance.pattern_detail_view.force_push'), result.msg, false)
      if (ok) { await skillAction(action, { ...opts, force: true }); return }
    } else {
      flash(result.msg || t(`guidance.pattern_detail_view.action_failed.${action}`), 'error')
    }
    return
  }
  flash(result.msg)
  await load()
}

async function forcePush() {
  const ok = await confirm(t('guidance.pattern_detail_view.force_push'), t('guidance.pattern_detail_view.force_push_confirm'), false)
  if (!ok) return
  await skillAction('push', { force: true })
}

async function undeploy() {
  const ok = await confirm(t('guidance.pattern_detail_view.undeploy'), t('guidance.pattern_detail_view.undeploy_confirm'), true)
  if (!ok) return
  await skillAction('undeploy')
}

async function deletePattern() {
  const ok = await confirm(t('guidance.pattern_detail_view.delete_pattern'), t('guidance.pattern_detail_view.delete_pattern_confirm', { title: data.value.doc?.title || route.params.slug }), true)
  if (!ok) return
  const result = await api.post(`/patterns/${route.params.slug}/delete`)
  if (!result.ok) { flash(result.msg || t('guidance.pattern_detail_view.delete_failed'), 'error'); return }
  flash(result.msg)
  router.push('/patterns')
}

const promoting = ref(false)
const skillhubStatus = ref({ available: false, url: '', reason: 'loading…' })
async function loadSkillhubStatus() {
  try {
    skillhubStatus.value = await api.get('/skillhub-status')
  } catch (_) {
    skillhubStatus.value = { available: false, url: '', reason: t('guidance.pattern_detail_view.skillhub_lookup_failed') }
  }
}
onMounted(loadSkillhubStatus)

async function promoteToSkill() {
  const version = window.prompt(t('guidance.pattern_detail_view.promote_prompt'), '1.0.0')
  if (!version) return
  if (!/^\d+\.\d+\.\d+$/.test(version)) {
    flash(t('guidance.pattern_detail_view.version_invalid'), 'error')
    return
  }
  promoting.value = true
  try {
    const result = await api.post(`/patterns/${route.params.slug}/promote`, { version })
    if (!result.ok) {
      const reason = result.error || result.msg
      if (reason && (reason.includes('already registered') || reason.includes('already present'))) {
        const overwrite = await confirm(t('guidance.pattern_detail_view.overwrite_version'),
          t('guidance.pattern_detail_view.overwrite_version_confirm', { version }), true)
        if (!overwrite) return
        const retry = await api.post(`/patterns/${route.params.slug}/promote`, { version, force: true })
        if (!retry.ok) { flash(retry.error || retry.msg || t('guidance.pattern_detail_view.promote_failed'), 'error'); return }
        flash(t('guidance.pattern_detail_view.promoted_overwritten', { slug: route.params.slug, version }))
        return
      }
      flash(reason || t('guidance.pattern_detail_view.promote_failed'), 'error')
      return
    }
    flash(t('guidance.pattern_detail_view.promoted', { slug: route.params.slug, version }))
  } finally {
    promoting.value = false
  }
}


const skillBadge = {
  in_sync: { color: 'green', labelKey: 'deployed', scope: 'global' },
  drifted: { color: 'yellow', labelKey: 'out_of_sync', scope: 'global' },
  source_only: { color: 'purple', labelKey: 'not_deployed' },
  project_only: { color: 'green', labelKey: 'deployed', scope: 'project' },
  deployed_only: { color: 'blue', labelKey: 'orphan' },
}

// Channel row inputs --------------------------------------------------

const hasRules = computed(() =>
  Boolean(data.value?.enforcing_rules?.length) ||
  Boolean(data.value?.attached_rule_bundles?.length),
)
const ruleCount = computed(() => {
  const direct = data.value?.enforcing_rules?.length || 0
  const bundles = (data.value?.attached_rule_bundles || []).reduce((s, b) => s + (b.rules?.length || 0), 0)
  return direct + bundles
})

const detailTabs = computed(() => {
  const tabs = [
    { value: 'overview', label: t('guidance.pattern_detail_view.tab.overview') },
    { value: 'content', label: t('guidance.pattern_detail_view.tab.content') },
  ]
  if (hasRules.value) tabs.push({ value: 'rules', label: t('guidance.pattern_detail_view.tab.rules', { n: ruleCount.value }) })
  return tabs
})

const globalSkillStatus = computed(() => {
  const b = skillBadge[data.value?.skill_state]
  if (!b) return null
  return {
    color: b.color,
    label: t(`guidance.pattern_detail_view.skill_state.${b.labelKey}`),
    scope: b.scope && t(`guidance.pattern_detail_view.skill_scope.${b.scope}`),
  }
})

const globalSkillPrimary = computed(() => {
  if (!data.value?.skill_id) return null
  const state = data.value.skill_state
  if (state === 'drifted') return { label: t('guidance.pattern_detail_view.force_push'), action: forcePush }
  if (state === 'deployed_only') return { label: t('guidance.pattern_detail_view.pull'), action: () => skillAction('pull') }
  return { label: t('guidance.pattern_detail_view.push'), action: () => skillAction('push') }
})

const globalSkillKebab = computed(() => {
  const state = data.value?.skill_state
  const items = []
  if (state !== 'deployed_only') items.push({ label: t('guidance.pattern_detail_view.pull_from_disk'), action: () => skillAction('pull') })
  if (state === 'drifted' || state === 'deployed_only') items.push({ label: t('guidance.pattern_detail_view.push'), action: () => skillAction('push') })
  if (state === 'in_sync') items.push({ label: t('guidance.pattern_detail_view.force_push'), action: forcePush })
  if (['in_sync', 'drifted', 'deployed_only'].includes(state)) {
    items.push({ label: t('guidance.pattern_detail_view.undeploy'), action: undeploy, danger: true })
  }
  return items
})

const skillhubPrimary = computed(() => ({
  label: promoting.value ? t('guidance.pattern_detail_view.promoting') : t('guidance.pattern_detail_view.promote'),
  action: promoteToSkill,
  disabled: promoting.value,
}))

const enabledRuleCount = computed(() =>
  (data.value?.enforcing_rules || []).filter(r => !r.disabled).length,
)
const disabledRuleCount = computed(() =>
  (data.value?.enforcing_rules || []).filter(r => r.disabled).length,
)

const ruleEnforcementStatus = computed(() => {
  const on = enabledRuleCount.value
  const off = disabledRuleCount.value
  if (!on && !off) return null
  if (!on) return { color: 'gray', label: t('guidance.pattern_detail_view.rules_status.disabled', { n: off }) }
  if (off) return { color: 'yellow', label: t('guidance.pattern_detail_view.rules_status.mixed', { on, off }) }
  return { color: 'green', label: t('guidance.pattern_detail_view.rules_status.enforced', { n: on }) }
})

// Thin wrappers shared between the rail's "Rule enforcement" ChannelRow
// (here) and PatternRulesPanel (which has its own copies). Kept here
// because the rail's ChannelRow `primary` / `kebab` props take an
// `action` callback that fires from inside ChannelRow itself.
async function disableAllRules() {
  const ok = await confirm(
    t('guidance.pattern_detail_view.disable_rules'),
    t('guidance.pattern_detail_view.disable_rules_confirm', { n: enabledRuleCount.value }),
    true,
  )
  if (!ok) return
  const result = await api.post(`/patterns/${route.params.slug}/rules/disable`)
  if (!result.ok) { flash(result.msg || t('guidance.pattern_detail_view.disable_rules_failed'), 'error'); return }
  flash(result.msg)
  await load()
}

async function enableAllRules() {
  const result = await api.post(`/patterns/${route.params.slug}/rules/enable`)
  if (!result.ok) { flash(result.msg || t('guidance.pattern_detail_view.enable_rules_failed'), 'error'); return }
  flash(result.msg)
  await load()
}

const ruleEnforcementPrimary = computed(() => {
  const on = enabledRuleCount.value
  const off = disabledRuleCount.value
  if (on > 0) return { label: t('guidance.pattern_detail_view.disable_n', { n: on }), action: disableAllRules, variant: 'danger' }
  if (off > 0) return { label: t('guidance.pattern_detail_view.reenable_n', { n: off }), action: enableAllRules, variant: 'secondary' }
  return null
})

const ruleEnforcementKebab = computed(() => {
  const on = enabledRuleCount.value
  const off = disabledRuleCount.value
  const items = []
  if (on > 0 && off > 0) items.push({ label: t('guidance.pattern_detail_view.reenable_n_disabled', { n: off }), action: enableAllRules })
  return items
})

</script>

<template>
  <div v-if="loading" class="empty-state">{{ t('guidance.pattern_detail_view.loading') }}</div>
  <div v-else-if="notFound || !data?.doc">
    <Breadcrumb :items="[{ label: t('guidance.pattern_detail_view.breadcrumb'), to: '/patterns' }, { label: route.params.slug }]" />
    <Card class="empty-state">
      <h1 class="page-title justify-center">{{ t('guidance.pattern_detail_view.not_found_title') }}</h1>
      <i18n-t keypath="guidance.pattern_detail_view.not_found_body" tag="p" class="text-sm text-slate-500 my-3" scope="global">
        <template #slug><code class="cell-code">{{ route.params.slug }}</code></template>
      </i18n-t>
      <Button :as="RouterLink" to="/patterns" variant="primary">
        {{ t('guidance.pattern_detail_view.back_to_patterns') }}
      </Button>
    </Card>
  </div>
  <div v-else>
    <Breadcrumb :items="[
      { label: t('guidance.pattern_detail_view.breadcrumb'), to: '/patterns' },
      { label: data.doc.category, to: `/patterns?category=${data.doc.category}` },
      { label: data.doc.title },
    ]" />

    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('guidance.pattern_detail_view.eyebrow', { category: data.doc.category }) }}</div>
        <h1 class="page-title">
          {{ data.doc.title }}
        </h1>
      </div>
    </header>

    <div class="pdv-grid">
      <main class="pdv-main">
        <Tabs v-model="activeTab" :tabs="detailTabs" variant="underline" class="pdv-tabs" />

        <!-- Overview -->
        <section v-show="activeTab === 'overview'" class="pdv-panel" role="tabpanel">
          <dl class="pdv-meta">
            <div class="pdv-meta-row">
              <dt>{{ t('guidance.pattern_detail_view.meta.description') }}</dt>
              <dd class="pdv-meta-dd-flow">
                <PatternDescriptionEditor
                  :slug="route.params.slug"
                  :description="data.description || ''"
                  @saved="load" />
              </dd>
            </div>

            <div class="pdv-meta-row">
              <dt>{{ t('guidance.pattern_detail_view.meta.tags') }}</dt>
              <dd>
                <PatternTagsEditor
                  :slug="route.params.slug"
                  :tags="data.tags || []"
                  :all-tags="data.all_tags || []"
                  @saved="load" />
              </dd>
            </div>

            <div v-if="data.skill_id" class="pdv-meta-row">
              <dt>{{ t('guidance.pattern_detail_view.meta.skill') }}</dt>
              <dd>
                <router-link :to="`/skills/${data.skill_id}`" class="text-blue-600 hover:underline"><code>{{ data.skill_id }}</code></router-link>
                <Badge v-if="globalSkillStatus" :color="globalSkillStatus.color" :label="globalSkillStatus.label" />
                <Badge v-if="globalSkillStatus?.scope" color="gray" :label="globalSkillStatus.scope" />
              </dd>
            </div>
          </dl>
        </section>

        <!-- Content -->
        <section v-show="activeTab === 'content'" class="pdv-panel" role="tabpanel">
          <PatternContentEditor
            :slug="route.params.slug"
            :body-md="data.body_md || ''"
            @saved="load" />
        </section>

        <!-- Rules -->
        <section v-show="activeTab === 'rules' && hasRules" class="pdv-panel" role="tabpanel">
          <PatternRulesPanel
            :slug="route.params.slug"
            :enforcing-rules="data.enforcing_rules || []"
            :attached-bundles="data.attached_rule_bundles || []"
            :enabled-rule-count="enabledRuleCount"
            :disabled-rule-count="disabledRuleCount"
            @saved="load" />
        </section>

      </main>

      <aside class="pdv-rail" :aria-label="t('guidance.pattern_detail_view.deployment')">
        <div class="pdv-rail-head">
          <h2 class="pdv-rail-title">{{ t('guidance.pattern_detail_view.deployment') }}</h2>
          <p class="pdv-rail-sub">{{ t('guidance.pattern_detail_view.deployment_sub') }}</p>
        </div>

        <ChannelRow
          v-if="data.skill_id"
          :name="t('guidance.pattern_detail_view.global_skill')"
          :status="globalSkillStatus"
          :primary="globalSkillPrimary"
          :kebab="globalSkillKebab" />

        <PatternProjectsPicker
          v-if="data.skill_id"
          :skill-id="data.skill_id"
          :repos="repos"
          :deployments="deployments"
          :project-subpath="projectSubpath"
          @saved="loadDeployments" />

        <ChannelRow
          v-if="skillhubStatus.available"
          name="regin-skillhub"
          :status="{ color: 'purple', label: t('guidance.pattern_detail_view.skillhub_available') }"
          :primary="skillhubPrimary" />
        <p v-else-if="skillhubStatus.reason && skillhubStatus.reason !== 'loading…'"
          class="pdv-skillhub-offline"
          :title="t('guidance.pattern_detail_view.skillhub_unreachable', { reason: skillhubStatus.reason })">
          {{ t('guidance.pattern_detail_view.skillhub_offline') }}
        </p>

        <ChannelRow
          v-if="data.enforcing_rules?.length"
          :name="t('guidance.pattern_detail_view.rule_enforcement')"
          :status="ruleEnforcementStatus"
          :primary="ruleEnforcementPrimary"
          :kebab="ruleEnforcementKebab">
          <p class="pdv-empty-hint">
            {{ t('guidance.pattern_detail_view.rules_hint') }}
            <button type="button" class="pdv-inline-edit focus-visible:outline-2 focus-visible:outline-blue-500" @click="activeTab = 'rules'">{{ t('guidance.pattern_detail_view.view_list') }}</button>
          </p>
        </ChannelRow>

        <div class="pdv-danger-zone">
          <div class="pdv-danger-head">{{ t('guidance.pattern_detail_view.danger_zone') }}</div>
          <button type="button" class="pdv-danger-link focus-visible:outline-2 focus-visible:outline-blue-500"
            @click="deletePattern">{{ t('guidance.pattern_detail_view.delete_pattern') }}</button>
          <p class="pdv-danger-hint">{{ t('guidance.pattern_detail_view.danger_hint') }}</p>
        </div>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.pdv-grid {
  display: grid;
  /* minmax(0, 1fr) — a bare `1fr` is `minmax(auto, 1fr)`, whose auto floor is
     the column's min-content; a wide markdown child (long token, code block)
     then blows the track past the viewport and the whole page scrolls
     sideways on a phone. The 0 floor lets the column shrink and the content
     wrap/scroll within it instead. */
  grid-template-columns: minmax(0, 1fr);
  gap: 1.5rem;
}
@media (min-width: 1024px) {
  .pdv-grid {
    grid-template-columns: minmax(0, 1fr) 380px;
    align-items: flex-start;
  }
}

.pdv-main {
  background: var(--color-white);
  border: 1px solid var(--color-gray-200);
  border-radius: 0.75rem;
  overflow: hidden;
  min-width: 0;
}

.pdv-tabs {
  padding: 0.5rem 0.75rem 0 0.75rem;
  background: var(--color-zinc-50);
  overflow-x: auto;
}

.pdv-panel {
  padding: 1.25rem 1.5rem 1.5rem 1.5rem;
}

.pdv-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  margin-bottom: 0.75rem;
}
.pdv-section-title {
  font-size: 1rem;
  font-weight: 600;
  color: var(--color-slate-900);
  margin: 0;
}

/* Overview metadata --------------------------------------------------- */
.pdv-meta {
  display: grid;
  gap: 1rem;
  margin: 0;
}
.pdv-meta-row {
  display: grid;
  grid-template-columns: 80px 1fr;
  gap: 1rem;
  align-items: baseline;
}
.pdv-meta-row dt {
  font-size: 0.75rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--color-slate-400);
}
.pdv-meta-row dd {
  margin: 0;
  font-size: 0.875rem;
  color: var(--color-slate-900);
  display: flex;
  flex-wrap: wrap;
  gap: 0.375rem;
  align-items: center;
}
.pdv-meta-row dd.pdv-meta-dd-flow {
  display: block;
}

/* Right rail ---------------------------------------------------------- */
.pdv-rail {
  background: var(--color-zinc-50);
  border: 1px solid var(--color-gray-200);
  border-radius: 0.75rem;
  padding: 1rem;
  display: flex;
  flex-direction: column;
  gap: 0.625rem;
}
.pdv-rail-head { margin-bottom: 0.25rem; }
.pdv-rail-title {
  font-size: 0.9375rem;
  font-weight: 600;
  color: var(--color-slate-900);
  margin: 0;
}
.pdv-rail-sub {
  font-size: 0.75rem;
  color: var(--color-slate-500);
  margin: 0.125rem 0 0 0;
}

.pdv-skillhub-offline {
  font-size: 0.75rem;
  color: var(--color-slate-400);
  margin: 0.25rem 0 0 0.25rem;
  font-style: italic;
}

/* Attached rule bundle header copy */
.pdv-bundle-desc {
  font-size: 0.8125rem;
  color: var(--color-slate-600);
  margin: 0 0 0.5rem 0;
  line-height: 1.55;
}
.pdv-bundle-invocation {
  margin: 0 0 0.875rem 0;
  font-size: 0.75rem;
  color: var(--color-slate-500);
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
}
.pdv-bundle-invocation-label {
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--color-slate-400);
  font-size: 0.6875rem;
  flex-shrink: 0;
}
.pdv-bundle-invocation code {
  font-size: 0.75rem;
  padding: 0.125rem 0.4375rem;
  background: var(--color-slate-100);
  border-radius: 0.25rem;
  color: var(--color-slate-800);
  word-break: break-all;
}
.pdv-bundle-rules-head {
  font-size: 0.6875rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--color-slate-400);
  margin: 0.5rem 0 0.5rem 0;
  display: flex;
  align-items: center;
  gap: 0.375rem;
}
.pdv-bundle-rules-count {
  display: inline-block;
  padding: 0 0.375rem;
  font-size: 0.6875rem;
  background: var(--color-slate-200);
  color: var(--color-slate-600);
  border-radius: 999px;
  letter-spacing: 0;
}
.pdv-bundle-rule-list {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
  margin: 0;
  padding: 0;
}
.pdv-bundle-rule-list .pdv-rule-card {
  background: var(--color-white);
  border: 1px solid var(--color-gray-200);
  border-radius: 0.5rem;
  padding: 0.75rem 1rem;
  gap: 0.375rem;
  transition: border-color 120ms, background 120ms, box-shadow 120ms;
}
.pdv-bundle-rule-list .pdv-rule-card:last-child {
  border-bottom: 1px solid var(--color-gray-200);
}
.pdv-bundle-rule-list .pdv-rule-card:hover {
  background: var(--color-slate-50);
  border-color: var(--color-slate-300);
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.pdv-bundle-rule-list .pdv-rule-head {
  gap: 0.5rem;
}
.pdv-bundle-rule-list .pdv-rule-head code {
  font-size: 0.8125rem;
  font-weight: 600;
  color: var(--color-slate-900);
  background: transparent;
  padding: 0;
}
.pdv-bundle-rule-list .pdv-rule-desc {
  color: var(--color-slate-500);
  font-size: 0.8125rem;
}

/* Per-rule cards inside the Rules tab */
.pdv-rule-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.pdv-rule-card {
  display: flex;
  flex-direction: column;
  gap: 0.375rem;
  padding: 0.625rem 0;
  border-bottom: 1px solid var(--color-slate-100);
}
.pdv-rule-card:last-child { border-bottom: 0; }
.pdv-rule-card-disabled { opacity: 0.55; }
.pdv-rule-head {
  display: flex;
  align-items: center;
  gap: 0.375rem;
  flex-wrap: wrap;
}
.pdv-rule-head code {
  font-size: 0.8125rem;
}
.pdv-rule-spacer { flex: 1; }
.pdv-rule-desc {
  font-size: 0.8125rem;
  color: var(--color-slate-600);
  margin: 0;
  line-height: 1.5;
}
.pdv-rule-toggle {
  font-size: 0.75rem;
  padding: 0.125rem 0.5rem;
  background: transparent;
  border: 1px solid var(--color-slate-300);
  border-radius: 0.25rem;
  color: var(--color-slate-600);
  cursor: pointer;
  white-space: nowrap;
}
.pdv-rule-toggle:hover { background: var(--color-slate-100); color: var(--color-slate-900); }
.pdv-rule-toggle-danger {
  color: var(--color-red-700);
  border-color: var(--color-red-200);
}
.pdv-rule-toggle-danger:hover { background: var(--color-red-50); color: var(--color-red-800); }

/* Danger zone */
.pdv-danger-zone {
  margin-top: 0.5rem;
  padding-top: 0.75rem;
  border-top: 1px dashed var(--color-gray-200);
}
.pdv-danger-head {
  font-size: 0.6875rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--color-slate-400);
  margin-bottom: 0.375rem;
}
.pdv-danger-link {
  background: transparent;
  border: 0;
  color: var(--color-red-700);
  cursor: pointer;
  padding: 0;
  font-size: 0.8125rem;
  font-weight: 500;
}
.pdv-danger-link:hover { text-decoration: underline; }
.pdv-danger-hint {
  font-size: 0.6875rem;
  color: var(--color-slate-400);
  margin: 0.25rem 0 0 0;
}
</style>
