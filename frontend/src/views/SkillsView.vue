<script setup>
import { ref, onMounted, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import Button from '../components/ui/Button.vue'
import Icon from '../components/ui/Icon.vue'
import PatternCreateForm from '../components/PatternCreateForm.vue'
import PatternFolderImportModal from '../components/PatternFolderImportModal.vue'
import SkillCoverageBadges from '../components/SkillCoverageBadges.vue'
import { useSkillImport } from '../composables/useSkillImport'
import { useProviderPaths } from '../composables/useProviderPaths'

const { t } = useI18n()
const data = ref(null)
const loading = ref(true)
const showCreate = ref(false)
const folderVisible = ref(false)
const allTags = ref([])

const {
  importInput,
  onImportPick,
} = useSkillImport()

async function load() {
  loading.value = true
  const [skills, tags] = await Promise.all([
    api.get('/skills?include_deployments=1'),
    api.get('/tags').catch(() => []),
  ])
  data.value = skills
  allTags.value = tags || []
  loading.value = false
}

onMounted(load)

const { provider, enabledProviders, globalDir, projectSubpath, providerName, providerBadge } =
  useProviderPaths(data)
const deploymentsBySkill = computed(() => data.value?.deployments_by_skill || {})
const deploymentsByProject = computed(() => data.value?.deployments_by_project || [])
const projectDeployments = computed(() => (data.value?.deployments || []).filter(d => d.scope === 'project'))
const coverageProviders = computed(() => data.value?.coverage_providers || [])
const globalCounts = computed(() => data.value?.global_counts || {})
const coverageById = computed(() =>
  Object.fromEntries((data.value?.skills || []).map(r => [r.id, r.coverage])))
const externalSkills = computed(() => (data.value?.skills || []).filter(r => r.origin === 'external'))

function projectCount(skillId) {
  return (deploymentsBySkill.value[skillId] || []).filter(d => d.scope === 'project').length
}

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

function typeDescription(typeName) {
  if (typeName === 'auto') return t('guidance.skills_view.type_auto')
  return t('guidance.skills_view.type_pattern', { path: 'patterns/<id>/SKILL.md' })
}
</script>

<template>
  <div v-if="loading" class="empty-state">{{ t('guidance.skills_view.loading') }}</div>
  <div v-else>
    <!-- The identity and the tab strip belong to the Library shell; this view
         owns only its own counts and actions, which stand in the shell's
         header so every page's actions sit where the eye already looks. -->
    <Teleport defer to="#library-actions">
      <Badge
        v-for="p in coverageProviders"
        :key="`global-${p.id}`"
        color="blue"
        :label="t('guidance.skills_view.n_global_for', { name: p.name, n: globalCounts[p.id] || 0 })"
      />
      <Badge color="green" :label="t('guidance.skills_view.n_project_deploys', { n: projectDeployments.length }, projectDeployments.length)" />
      <Badge v-if="data.drift_count" color="yellow" :label="t('guidance.skills_view.n_drifted', { n: data.drift_count })" />
      <Badge v-else color="gray" :label="t('guidance.skills_view.all_in_sync')" />
      <span class="text-xs text-slate-400">{{ t('guidance.skills_view.enabled') }}</span>
      <Badge
        v-for="p in enabledProviders"
        :key="p.id"
        :color="p.id === provider.id ? 'blue' : 'gray'"
        :label="p.name"
      />
      <Button
        variant="secondary"
        :aria-label="t('guidance.skills_view.batch_import_aria')"
        @click="folderVisible = true"
      >
        <Icon name="folder-plus" :size="14" />
        <span>{{ t('guidance.skills_view.import') }}</span>
      </Button>
      <Button
        variant="primary"
        @click="showCreate = true"
      >
        <Icon name="plus" :size="14" />
        <span>{{ t('guidance.skills_view.new_skill') }}</span>
      </Button>
      <input ref="importInput" type="file" webkitdirectory multiple :aria-label="t('guidance.skills_view.import_folder_aria')" class="hidden" @change="onImportPick">
    </Teleport>

    <PatternFolderImportModal v-model:visible="folderVisible" @imported="load" />
    <PatternCreateForm v-if="showCreate" :tags="allTags" redirect-to="skills" @close="showCreate = false" />

    <i18n-t keypath="guidance.skills_view.global_heading" tag="h2" class="section-heading" scope="global">
      <template #dir><code class="cell-code">{{ globalDir }}/</code></template>
    </i18n-t>

    <template v-for="typeName in ['auto', 'pattern']" :key="typeName">
      <Card v-if="data.by_type[typeName]?.length" :no-padding="true" class="mb-5">
        <div class="card-group-header">
          <h3 class="card-group-title">
            <code>{{ typeName }}</code>
            <span class="text-xs text-slate-400 font-normal ml-1">{{ t('guidance.skills_view.skill_count', { n: data.by_type[typeName].length }, data.by_type[typeName].length) }}</span>
          </h3>
          <p class="card-group-meta">{{ typeDescription(typeName) }}</p>
        </div>
        <div class="overflow-x-auto">
        <table class="tbl skills-tbl skills-tbl-global">
          <thead>
            <tr><th>{{ t('guidance.skills_view.col_skill') }}</th><th>{{ providerName }}</th><th>{{ t('guidance.skills_view.col_scope') }}</th><th>{{ t('guidance.skills_view.col_coverage') }}</th><th>{{ t('guidance.skills_view.col_source') }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in data.by_type[typeName]" :key="r.id">
              <td>
                <router-link :to="r.href"
                  class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">
                  <code>{{ r.id }}</code>
                </router-link>
                <Badge v-if="projectCount(r.id) > 0"
                  color="green"
                  :label="t('guidance.skills_view.also_in_projects', { n: projectCount(r.id) }, projectCount(r.id))"
                  class="ml-2" />
              </td>
              <td>
                <Badge :color="stateBadge[r.state]?.color || 'gray'" :label="stateLabel(r.state)" />
              </td>
              <td>
                <Badge v-if="stateBadge[r.state]?.scope" color="gray" :label="t(`guidance.skills_view.scope.${stateBadge[r.state].scope}`)" />
                <span v-else class="text-slate-400 text-[12px]">—</span>
              </td>
              <td><SkillCoverageBadges :coverage="coverageById[r.id]" :providers="coverageProviders" /></td>
              <td class="text-slate-500 truncate" :title="r.source"><code class="cell-code">{{ r.source }}</code></td>
            </tr>
          </tbody>
        </table>
        </div>
      </Card>
    </template>

    <Card v-if="externalSkills.length" :no-padding="true" class="mb-5">
      <div class="card-group-header">
        <h3 class="card-group-title">
          <code>external</code>
          <span class="text-xs text-slate-400 font-normal ml-1">{{ t('guidance.skills_view.skill_count', { n: externalSkills.length }, externalSkills.length) }}</span>
        </h3>
        <p class="card-group-meta">{{ t('guidance.skills_view.type_external') }}</p>
      </div>
      <div class="overflow-x-auto">
      <table class="tbl skills-tbl skills-tbl-external">
        <thead>
          <tr><th>{{ t('guidance.skills_view.col_skill') }}</th><th>{{ t('guidance.skills_view.col_coverage') }}</th></tr>
        </thead>
        <tbody>
          <tr v-for="r in externalSkills" :key="r.id">
            <td><code>{{ r.id }}</code></td>
            <td><SkillCoverageBadges :coverage="r.coverage" :providers="coverageProviders" /></td>
          </tr>
        </tbody>
      </table>
      </div>
    </Card>

    <i18n-t keypath="guidance.skills_view.per_project_heading" tag="h2" class="section-heading" scope="global">
      <template #dir><code class="cell-code">&lt;repo&gt;/{{ projectSubpath }}/</code></template>
    </i18n-t>

    <Card v-if="deploymentsByProject.length === 0" class="empty-state">
      <i18n-t keypath="guidance.skills_view.no_project_deployments" scope="global">
        <template #action><strong>{{ t('guidance.skills_view.push_to_project') }}</strong></template>
      </i18n-t>
    </Card>

    <Card v-for="proj in deploymentsByProject" :key="proj.project_id" :no-padding="true" class="mb-5">
      <div class="card-group-header">
        <h3 class="card-group-title">
          <code>{{ proj.project_name }}</code>
          <span class="text-xs text-slate-400 font-normal ml-1">{{ t('guidance.skills_view.skill_count', { n: proj.items.length }, proj.items.length) }}</span>
        </h3>
        <p class="card-group-meta truncate" :title="proj.project_path">
          <code>{{ proj.project_path }}/{{ projectSubpath }}/</code>
        </p>
      </div>
      <div class="overflow-x-auto">
      <table class="tbl skills-tbl skills-tbl-project">
        <thead>
          <tr><th>{{ t('guidance.skills_view.col_skill') }}</th><th>{{ t('guidance.skills_view.col_provider') }}</th><th>{{ t('guidance.skills_view.col_deployed_at') }}</th><th>{{ t('guidance.skills_view.col_path') }}</th></tr>
        </thead>
        <tbody>
          <tr v-for="d in proj.items" :key="`${d.id}:${d.target}`">
            <td>
              <router-link :to="`/skills/${d.pattern_slug}`"
                class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">
                <code>{{ d.pattern_slug }}</code>
              </router-link>
            </td>
            <td>
              <Badge color="gray" :label="providerBadge(d.target)" />
            </td>
            <td class="text-xs text-slate-500 tabular-nums">{{ d.deployed_at }}</td>
            <td class="text-slate-500 truncate" :title="d.deployed_path"><code class="cell-code">{{ d.deployed_path }}</code></td>
          </tr>
        </tbody>
      </table>
      </div>
    </Card>
  </div>
</template>

<style scoped>
.skills-tbl { width: 100%; }
/* Counter the global `code { overflow-wrap: anywhere }`: skill ids must keep
   their natural width so auto layout can't crush the column to one char. */
.skills-tbl td:first-child code {
  overflow-wrap: normal;
  white-space: nowrap;
}
@media (min-width: 768px) {
  .skills-tbl { table-layout: fixed; }
  .skills-tbl-global th:nth-child(1) { width: 24%; }
  .skills-tbl-global th:nth-child(2) { width: 12%; }
  .skills-tbl-global th:nth-child(3) { width: 9%; }
  .skills-tbl-global th:nth-child(4) { width: 27%; }
  .skills-tbl-global th:nth-child(5) { width: 28%; }
  .skills-tbl-external th:nth-child(1) { width: 30%; }
  .skills-tbl-external th:nth-child(2) { width: 70%; }
  .skills-tbl-project th:nth-child(1) { width: 30%; }
  .skills-tbl-project th:nth-child(2) { width: 18%; }
  .skills-tbl-project th:nth-child(3) { width: 22%; }
  .skills-tbl-project th:nth-child(4) { width: 30%; }
}
</style>
