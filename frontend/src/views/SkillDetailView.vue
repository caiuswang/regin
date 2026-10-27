<script setup>
import { ref, onMounted, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import Breadcrumb from '../components/Breadcrumb.vue'
import MarkdownContent from '../components/MarkdownContent.vue'
import Button from '../components/ui/Button.vue'
import Icon from '../components/ui/Icon.vue'
import PatternContentEditor from '../components/PatternContentEditor.vue'
import PatternDescriptionEditor from '../components/PatternDescriptionEditor.vue'
import PatternTagsEditor from '../components/PatternTagsEditor.vue'
import { useFlash } from '../composables/useFlash'
import { useConfirm } from '../composables/useConfirm'
import { useProviderPaths } from '../composables/useProviderPaths'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()
const { flash } = useFlash()
const { confirm } = useConfirm()
const data = ref(null)
const loading = ref(true)
const notFound = ref(false)
const deployments = ref([])
const repos = ref([])
const repoQuery = ref('')
const repoPickerOpen = ref(false)
const selectedRepos = ref([])
const pushing = ref(false)

const stateBadge = {
  in_sync: { color: 'green', scope: 'global' },
  drifted: { color: 'yellow', scope: 'global' },
  deployed_only: { color: 'blue' },
  source_only: { color: 'purple' },
  project_only: { color: 'green', scope: 'project' },
}

function stateLabel(state) {
  return stateBadge[state] ? t(`guidance.skills_view.state.${state}`) : state
}

const { globalDir, projectSubpath, providerName, providerBadge } = useProviderPaths(data)
const isPatternSkill = computed(() => data.value?.entry?.type === 'pattern')
const deployedPath = computed(() => data.value?.deployed || `${globalDir.value}/${data.value?.skill_id || ''}`)

async function load() {
  try {
    const result = await api.get(`/skills/${route.params.id}`)
    if (result.redirect) {
      // Pattern skills are managed inline from the skill page. Load the
      // pattern detail alongside the skill metadata.
      const slug = result.redirect.replace(/^\/patterns\//, '')
      const pattern = await api.get(`/patterns/${slug}`)
      data.value = {
        skill_id: route.params.id,
        entry: { type: 'pattern', procedure_id: slug },
        state: pattern.skill_state,
        source_rel: pattern.doc?.file_path || '',
        deployed: '',
        body_md: pattern.body_md,
        description: pattern.description,
        tags: pattern.tags,
        all_tags: pattern.all_tags,
        doc: pattern.doc,
        provider: pattern.provider,
        concealed_texts: pattern.concealed_texts || [],
        _pattern: pattern,
      }
    } else {
      data.value = result
    }
    loading.value = false
    await loadDeployments()
  } catch {
    notFound.value = true
    loading.value = false
  }
}

async function loadDeployments() {
  if (!data.value) return
  const result = await api.get(`/skills/${data.value.skill_id}/deployments`)
  deployments.value = result?.deployments || []
  if (!repos.value.length) {
    repos.value = (await api.get('/repos')).repos || []
  }
}

const availableRepos = computed(() => {
  const deployedIds = new Set(
    deployments.value.filter(d => d.scope === 'project').map(d => d.project_id),
  )
  const selectedIds = new Set(selectedRepos.value.map(r => r.id))
  return repos.value.filter(r => !deployedIds.has(r.id) && !selectedIds.has(r.id))
})

const filteredRepos = computed(() => {
  const q = repoQuery.value.trim().toLowerCase()
  if (!q) return availableRepos.value.slice(0, 12)
  return availableRepos.value
    .filter(r => r.name.toLowerCase().includes(q))
    .slice(0, 12)
})

const projectDeployments = computed(() =>
  deployments.value.filter(d => d.scope === 'project'),
)
const globalDeployment = computed(() =>
  deployments.value.find(d => d.scope === 'global'),
)

function pickRepo(r) {
  if (!selectedRepos.value.find(x => x.id === r.id)) {
    selectedRepos.value.push(r)
  }
  repoQuery.value = ''
}

function removeSelected(r) {
  selectedRepos.value = selectedRepos.value.filter(x => x.id !== r.id)
}

function clearAllSelected() {
  selectedRepos.value = []
  repoQuery.value = ''
}

onMounted(load)

async function pull() {
  const result = await api.post(`/skills/${data.value.skill_id}/pull`)
  if (!result.ok) { flash(result.msg || t('guidance.skill_detail_view.failed_to_pull'), 'error'); return }
  flash(result.msg)
  await load()
}
async function push(opts = {}) {
  const result = await api.post(`/skills/${data.value.skill_id}/push`, opts)
  if (!result.ok) {
    if (result.confirm_force) {
      const ok = await confirm(t('guidance.skill_detail_view.force_push'), result.msg, false)
      if (ok) { await push({ force: true }); return }
    } else {
      flash(result.msg || t('guidance.skill_detail_view.failed_to_push'), 'error')
    }
    return
  }
  flash(result.msg)
  await load()
}
async function forcePush() {
  const ok = await confirm(t('guidance.skill_detail_view.force_push'), t('guidance.skill_detail_view.force_push_confirm'), false)
  if (!ok) return
  const result = await api.post(`/skills/${data.value.skill_id}/push`, { force: true })
  if (!result.ok) { flash(result.msg || t('guidance.skill_detail_view.failed_to_push'), 'error'); return }
  flash(result.msg)
  await load()
}
async function regenerate() {
  const result = await api.post(`/skills/${data.value.skill_id}/regenerate`)
  if (!result.ok) { flash(result.msg || t('guidance.skill_detail_view.failed_to_regenerate'), 'error'); return }
  flash(result.msg)
  await load()
}
async function undeploy() {
  const ok = await confirm(t('guidance.skill_detail_view.undeploy'), t('guidance.skill_detail_view.undeploy_confirm', { dir: `${globalDir}`, skill: data.value.skill_id }), true)
  if (!ok) return
  const result = await api.post(`/skills/${data.value.skill_id}/undeploy`)
  if (!result.ok) { flash(result.msg || t('guidance.skill_detail_view.failed_to_undeploy'), 'error'); return }
  flash(result.msg)
  await load()
}
async function deleteSkill() {
  if (!isPatternSkill.value) {
    flash(t('guidance.skill_detail_view.only_pattern_deletable'), 'error')
    return
  }
  const slug = data.value.entry.procedure_id
  const ok = await confirm(
    t('guidance.skill_detail_view.delete_skill'),
    t('guidance.skill_detail_view.delete_confirm', { title: data.value.doc?.title || slug }),
    true,
  )
  if (!ok) return
  const result = await api.post(`/patterns/${slug}/delete`)
  if (!result.ok) { flash(result.msg || t('guidance.skill_detail_view.failed_to_delete'), 'error'); return }
  flash(result.msg || t('guidance.skill_detail_view.deleted', { slug }))
  router.push('/skills')
}
async function pushToProject(opts = {}) {
  if (!selectedRepos.value.length) {
    flash(t('guidance.skill_detail_view.select_project'), 'error')
    return
  }
  pushing.value = true
  const targets = [...selectedRepos.value]
  const results = await Promise.all(
    targets.map(r =>
      api.post(`/skills/${data.value.skill_id}/push-to-project`, {
        project_id: r.id,
        ...opts,
      }).then(res => ({ repo: r, res })),
    ),
  )
  pushing.value = false

  const succeeded = results.filter(({ res }) => res.ok)
  const failed = results.filter(({ res }) => !res.ok && !res.confirm_force)
  const needsForce = results.filter(({ res }) => res.confirm_force)

  if (needsForce.length) {
    const names = needsForce.map(({ repo }) => repo.name).join(', ')
    const ok = await confirm(t('guidance.skill_detail_view.force_push_projects'), t('guidance.skill_detail_view.drift_confirm', { names }), false)
    if (ok) {
      selectedRepos.value = needsForce.map(({ repo }) => repo)
      await pushToProject({ force: true })
      return
    }
  }

  if (succeeded.length) {
    const names = succeeded.map(({ repo }) => repo.name).join(', ')
    flash(t('guidance.skill_detail_view.pushed_to', { n: succeeded.length, names }, succeeded.length))
  }
  if (failed.length) {
    const list = failed.map(({ repo, res }) => `${repo.name} (${res.msg})`).join('; ')
    flash(t('guidance.skill_detail_view.push_failed', { list }), 'error')
  }
  clearAllSelected()
  await loadDeployments()
}

async function removeProjectDeployment(projectId, projectName) {
  const ok = await confirm(
    t('guidance.skill_detail_view.remove_deployment'),
    t('guidance.skill_detail_view.remove_deployment_confirm', {
      skill: data.value.skill_id, project: projectName, subpath: `${projectSubpath}`,
    }),
    true,
  )
  if (!ok) return
  const result = await api.del(`/skills/${data.value.skill_id}/project-deployment/${projectId}`)
  if (!result.ok) { flash(result.msg || t('guidance.skill_detail_view.failed_to_remove'), 'error'); return }
  flash(result.msg)
  await loadDeployments()
}
</script>

<template>
  <div v-if="loading" class="empty-state">{{ t('guidance.skill_detail_view.loading') }}</div>
  <div v-else-if="notFound">
    <Breadcrumb :items="[
      { label: t('guidance.skill_detail_view.breadcrumb_skills'), to: '/skills' },
      { label: route.params.id },
    ]" />
    <div class="empty-state">
      <i18n-t keypath="guidance.skill_detail_view.not_managed" tag="p" class="text-gray-500 text-sm" scope="global">
        <template #id><code class="cell-code">{{ route.params.id }}</code></template>
        <template #provider>{{ providerName }}</template>
      </i18n-t>
      <router-link to="/skills" class="text-link text-sm mt-3 inline-flex items-center gap-1"><Icon name="chevron-left" :size="14" />{{ t('guidance.skill_detail_view.back_to_skills') }}</router-link>
    </div>
  </div>
  <div v-else>
    <Breadcrumb :items="[
      { label: t('guidance.skill_detail_view.breadcrumb_skills'), to: '/skills' },
      { label: data.skill_id },
    ]" />

    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('guidance.skill_detail_view.eyebrow') }}</div>
        <h1 class="page-title">
          <code class="cell-code text-base">{{ data.skill_id }}</code>
          <Badge color="gray" :label="data.entry.type" />
          <Badge :color="stateBadge[data.state]?.color || 'gray'" :label="stateLabel(data.state)" />
          <Badge v-if="stateBadge[data.state]?.scope" color="gray" :label="t(`guidance.skills_view.scope.${stateBadge[data.state].scope}`)" />
        </h1>
      </div>
    </header>

    <Card>
      <h2 class="card-header">{{ t('guidance.skill_detail_view.paths') }}</h2>
      <dl class="meta-list">
        <dt>{{ t('guidance.skill_detail_view.source') }}</dt>
        <dd><code class="cell-code">{{ data.source_rel }}</code></dd>
        <dt>{{ t('guidance.skill_detail_view.deployed') }}</dt>
        <dd><code class="cell-code">{{ deployedPath }}</code></dd>
        <template v-if="data.entry.type === 'pattern'">
          <dt>{{ t('guidance.skill_detail_view.guide') }}</dt>
          <dd>
            <router-link :to="`/patterns/${data.entry.procedure_id}`"
              class="text-link focus-visible:outline-2 focus-visible:outline-blue-500">
              <code class="cell-code">{{ data.entry.procedure_id }}</code>
            </router-link>
          </dd>
        </template>
      </dl>
    </Card>

    <Card>
      <h2 class="card-header">{{ providerName }}</h2>
      <div class="btn-row">
        <template v-if="data.entry.type !== 'auto'">
          <Button variant="secondary" @click="pull"><i18n-t keypath="guidance.skill_detail_view.pull" tag="span" class="inline-flex items-center gap-1" scope="global"><template #arrow><Icon name="arrow-up-right" :size="13" /></template></i18n-t></Button>
          <Button variant="secondary" @click="push"><i18n-t keypath="guidance.skill_detail_view.push" tag="span" class="inline-flex items-center gap-1" scope="global"><template #arrow><Icon name="arrow-up-right" :size="13" /></template></i18n-t></Button>
          <Button v-if="data.state === 'drifted'" variant="primary" @click="forcePush">{{ t('guidance.skill_detail_view.force_push') }}</Button>
        </template>
        <Button v-else variant="primary" @click="regenerate">{{ t('guidance.skill_detail_view.regenerate') }}</Button>
        <Button v-if="['in_sync','drifted','deployed_only'].includes(data.state)" variant="danger" @click="undeploy">{{ t('guidance.skill_detail_view.undeploy') }}</Button>
        <Button v-if="isPatternSkill" variant="danger" @click="deleteSkill">{{ t('guidance.skill_detail_view.delete_skill') }}</Button>
      </div>
    </Card>

    <Card v-if="data.entry.type === 'pattern'">
      <h2 class="card-header flex items-center gap-2">
        <span>{{ t('guidance.skill_detail_view.deployments') }}</span>
        <Badge color="blue" :label="globalDeployment ? t('guidance.skill_detail_view.one_global') : t('guidance.skill_detail_view.one_global_not_recorded')" />
        <Badge color="green" :label="t('guidance.skill_detail_view.n_projects', { n: projectDeployments.length }, projectDeployments.length)" />
      </h2>
      <i18n-t keypath="guidance.skill_detail_view.scope_legend" tag="p" class="text-xs text-gray-500 mb-4" scope="global">
        <template #global><strong>{{ t('guidance.skill_detail_view.global_word') }}</strong></template>
        <template #global_dir><code>{{ globalDir }}/</code></template>
        <template #project><strong>{{ t('guidance.skill_detail_view.project_word') }}</strong></template>
        <template #project_dir><code>&lt;repo&gt;/{{ projectSubpath }}/</code></template>
      </i18n-t>

      <!-- Global row -->
      <div v-if="globalDeployment"
        class="flex items-center gap-3 px-3 py-2 bg-blue-50/50 border border-blue-100 rounded-md text-sm mb-3">
        <Badge color="blue" :label="t('guidance.skills_view.scope.global')" />
        <Badge color="gray" :label="providerBadge(globalDeployment.provider)" />
        <code class="text-xs text-gray-600 flex-1 truncate">{{ globalDeployment.deployed_path }}</code>
        <span class="text-xs text-gray-400 tabular-nums">{{ globalDeployment.deployed_at }}</span>
      </div>

      <!-- Project rows -->
      <ul v-if="projectDeployments.length" class="space-y-2 mb-4">
        <li v-for="d in projectDeployments" :key="`${d.id}:${d.provider || 'active'}`"
          class="group flex items-center gap-3 px-3 py-2 bg-green-50/40 border border-green-100 hover:bg-green-50 rounded-md text-sm transition-colors">
          <Badge color="green" :label="t('guidance.skills_view.scope.project')" />
          <Badge color="gray" :label="providerBadge(d.provider)" />
          <span class="font-medium text-green-800">{{ d.project_name }}</span>
          <code class="text-xs text-gray-500 flex-1 truncate" :title="d.deployed_path">{{ d.deployed_path }}</code>
          <span class="text-xs text-gray-400 tabular-nums">{{ d.deployed_at }}</span>
          <Button
            variant="ghost"
            size="icon"
            class="text-gray-400 hover:text-red-600 opacity-60 group-hover:opacity-100 transition-opacity"
            :title="t('guidance.skill_detail_view.remove_from', { project: d.project_name })"
            :aria-label="t('guidance.skill_detail_view.remove_skill_from', { skill: data.skill_id, project: d.project_name })"
            @click="removeProjectDeployment(d.project_id, d.project_name)">
            <Icon name="x" :size="16" />
          </Button>
        </li>
      </ul>

      <!-- Push to project picker (multi-select) -->
      <div class="relative">
        <div class="flex items-start gap-2">
          <div class="relative flex-1 min-w-0">
            <div class="w-full border border-gray-300 rounded-md bg-white focus-within:ring-2 focus-within:ring-blue-500 focus-within:border-blue-500 px-2 py-1.5 flex items-center flex-wrap gap-1.5 min-h-[42px]">
              <span v-for="r in selectedRepos" :key="r.id"
                class="inline-flex items-center gap-1 bg-blue-100 text-blue-800 text-xs font-medium px-2 py-0.5 rounded">
                <code>{{ r.name }}</code>
                <button type="button" @click="removeSelected(r)"
                  class="text-blue-600 hover:text-blue-900 focus-visible:outline-2 focus-visible:outline-blue-500"
                  :aria-label="t('guidance.skill_detail_view.remove_repo', { name: r.name })"
                  :title="t('guidance.skill_detail_view.remove_repo', { name: r.name })">
                  <Icon name="x" :size="12" />
                </button>
              </span>
              <input
                type="text"
                v-model="repoQuery"
                @focus="repoPickerOpen = true"
                @input="repoPickerOpen = true"
                @keydown.esc="repoPickerOpen = false"
                @keydown.enter.prevent="filteredRepos[0] && pickRepo(filteredRepos[0])"
                @keydown.backspace="!repoQuery && selectedRepos.length && removeSelected(selectedRepos[selectedRepos.length - 1])"
                :placeholder="selectedRepos.length ? '' : t('guidance.skill_detail_view.filter_repos_placeholder')"
                class="flex-1 min-w-[140px] text-sm border-0 outline-none focus-visible:outline-none focus:ring-0 bg-transparent p-0"
                :aria-label="t('guidance.skill_detail_view.filter_repos_aria')">
            </div>
          </div>
          <Button variant="primary" class="whitespace-nowrap"
            :disabled="!selectedRepos.length || pushing" @click="pushToProject()">
            {{ pushing ? t('guidance.skill_detail_view.pushing') : selectedRepos.length > 1 ? t('guidance.skill_detail_view.push_to_n_projects', { n: selectedRepos.length }) : t('guidance.skill_detail_view.push_to_project') }}
          </Button>
        </div>

        <aside v-if="repoPickerOpen && filteredRepos.length"
          @mousedown.prevent
          class="absolute left-0 top-full mt-1 bg-white border border-gray-200 rounded-md shadow-lg z-10 max-h-64 overflow-auto"
          role="listbox"
          :aria-label="t('guidance.skill_detail_view.repo_suggestions_aria')"
          style="width: calc(100% - 200px)">
          <button v-for="r in filteredRepos" :key="r.id"
            type="button"
            @click="pickRepo(r)"
            class="w-full text-left px-3 py-2 text-sm hover:bg-blue-50 flex items-baseline gap-2 border-b border-gray-50 last:border-0 focus-visible:outline-2 focus-visible:outline-blue-500">
            <code class="text-blue-700 font-medium">{{ r.name }}</code>
            <span class="text-xs text-gray-400 truncate">{{ r.path }}</span>
          </button>
        </aside>
        <div v-else-if="repoPickerOpen && repoQuery && !filteredRepos.length"
          class="absolute left-0 top-full mt-1 bg-white border border-gray-200 rounded-md shadow-lg z-10 px-3 py-2 text-sm text-gray-400"
          style="width: calc(100% - 200px)">
          {{ t('guidance.skill_detail_view.no_repos_match', { query: repoQuery }) }}
        </div>
      </div>
      <aside v-if="repoPickerOpen" class="fixed inset-0 z-0"
        aria-hidden="true"
        @click="repoPickerOpen = false"
        @keydown.esc="repoPickerOpen = false"></aside>
    </Card>

    <Card v-if="data.files?.length">
      <h2 class="card-header">{{ t('guidance.skill_detail_view.files', { n: data.files.length }) }}</h2>
      <ul class="list-none text-sm space-y-1">
        <li v-for="f in data.files" :key="f"><code class="text-xs">{{ f }}</code></li>
      </ul>
    </Card>

    <Card v-if="isPatternSkill && data.doc">
      <h2 class="card-header">{{ t('guidance.skill_detail_view.description') }}</h2>
      <PatternDescriptionEditor
        :slug="data.entry.procedure_id"
        :description="data.description"
        @saved="load" />
    </Card>

    <Card v-if="isPatternSkill">
      <h2 class="card-header">{{ t('guidance.skill_detail_view.tags') }}</h2>
      <PatternTagsEditor
        :slug="data.entry.procedure_id"
        :tags="data.tags"
        :all-tags="data.all_tags"
        @saved="load" />
    </Card>

    <Card v-if="data.body_md">
      <h2 class="card-header">{{ t('guidance.skill_detail_view.skill_md_preview') }}</h2>
      <template v-if="isPatternSkill">
        <PatternContentEditor
          :slug="data.entry.procedure_id"
          :body-md="data.body_md"
          :concealed-texts="data.concealed_texts"
          @saved="load" />
      </template>
      <MarkdownContent v-else :markdown="data.body_md" />
    </Card>
  </div>
</template>
