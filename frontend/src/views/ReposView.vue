<script setup>
import { ref, onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import Button from '../components/ui/Button.vue'
import AddProjectDialog from '../components/projects/AddProjectDialog.vue'
import { useFlash } from '../composables/useFlash'
import { useConfirm } from '../composables/useConfirm'

const { t } = useI18n()
const { flash } = useFlash()
const { confirm } = useConfirm()

const repos = ref([])
const loading = ref(true)

const showAdd = ref(false)

async function refresh() {
  const data = await api.get('/repos')
  repos.value = data.repos || []
}

onMounted(async () => {
  await refresh()
  loading.value = false
})

async function onAdded(added) {
  flash(added.kind === 'workspace'
    ? t('misc.repos_view.flash_workspace_created', { name: added.workspace.name })
    : t('misc.repos_view.flash_added', { name: added.project?.name || added.cwd }))
  await refresh()
}

async function removeRepo(repo) {
  const ok = await confirm(
    t('misc.repos_view.confirm_title'),
    t('misc.repos_view.confirm_body', { name: repo.name }),
    true,
  )
  if (!ok) return
  const result = await api.del(`/repos/${encodeURIComponent(repo.name)}`)
  if (!result.ok) {
    flash(result.msg || t('misc.repos_view.remove_failed'), 'error')
    return
  }
  flash(result.msg || t('misc.repos_view.removed'))
  await refresh()
}
</script>

<template>
  <div v-if="loading" class="empty-state">{{ t('misc.repos_view.loading') }}</div>
  <div v-else>
    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('misc.repos_view.eyebrow') }}</div>
        <h1 class="page-title">{{ t('misc.repos_view.title') }}</h1>
        <p class="page-subtitle">
          {{ t('misc.repos_view.registered', { n: repos.length }, repos.length) }}
          {{ t('misc.repos_view.subtitle') }}
        </p>
      </div>
      <div class="page-actions">
        <Button
          variant="primary"
          data-testid="repos-add"
          @click="showAdd = true"
        >
          {{ t('misc.repos_view.add_project') }}
        </Button>
      </div>
    </header>

    <Card :no-padding="true">
      <div class="overflow-x-auto">
      <table class="tbl">
        <thead>
          <tr>
            <th>{{ t('misc.repos_view.col_repo') }}</th>
            <th>{{ t('misc.repos_view.col_path') }}</th>
            <th>{{ t('misc.repos_view.col_branch') }}</th>
            <th class="text-right">{{ t('misc.repos_view.col_patterns') }}</th>
            <th class="sticky right-0 bg-slate-50"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!repos.length">
            <td colspan="5" class="text-center text-slate-400 text-sm py-8">
              <i18n-t keypath="misc.repos_view.empty" tag="span">
                <template #action><span class="font-medium">{{ t('misc.repos_view.add_project') }}</span></template>
              </i18n-t>
            </td>
          </tr>
          <tr v-for="r in repos" :key="r.name">
            <td>
              <router-link
                :to="`/repos/${r.name}`"
                class="table-link block py-2.5 -my-2.5 focus-visible:outline-2 focus-visible:outline-blue-500"
              >
                {{ r.name }}
              </router-link>
            </td>
            <td><code class="cell-code whitespace-nowrap">{{ r.path }}</code></td>
            <td class="font-mono text-xs">{{ r.branch_name || '-' }}</td>
            <td class="text-right font-mono text-xs">{{ r.pattern_count }}</td>
            <td class="text-right sticky right-0 bg-white">
              <Button
                variant="danger"
                size="sm"
                @click="removeRepo(r)"
              >
                {{ t('common.actions.remove') }}
              </Button>
            </td>
          </tr>
        </tbody>
      </table>
      </div>
    </Card>

    <AddProjectDialog v-model:open="showAdd" @added="onAdded" />
  </div>
</template>

<style scoped>
</style>
