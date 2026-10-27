<script setup>
import { ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import Button from '../components/ui/Button.vue'
import Breadcrumb from '../components/Breadcrumb.vue'

const { t } = useI18n()
const route = useRoute()
const data = ref(null)
const loading = ref(true)
const bundles = ref([])
const busyBundle = ref('')

async function loadBundles() {
  try {
    const resp = await api.get(`/repos/${route.params.name}/bundles`)
    bundles.value = resp.bundles || []
  } catch {
    bundles.value = []
  }
}

// Trust is what lets a repo-shipped bundle actually run; until then regin
// only lists its rules. Re-fetch after toggling so a stale fingerprint
// (checker edited since approval) can't linger in the table.
async function setTrust(bundle, trusted) {
  busyBundle.value = bundle.bundle_id
  const url = `/repos/${route.params.name}/bundles/${bundle.bundle_id}/trust`
  try {
    if (trusted) await api.post(url, {})
    else await api.del(url)
    await loadBundles()
  } finally {
    busyBundle.value = ''
  }
}

function trustColor(bundle) {
  if (bundle.trusted) return 'green'
  return bundle.code_changed ? 'red' : 'gray'
}

function trustLabel(bundle) {
  if (bundle.trusted) return t('misc.repo_detail_view.trust_trusted')
  return bundle.code_changed
    ? t('misc.repo_detail_view.trust_code_changed')
    : t('misc.repo_detail_view.trust_not_trusted')
}

onMounted(async () => {
  data.value = await api.get(`/repos/${route.params.name}`)
  loading.value = false
  await loadBundles()
})
</script>

<template>
  <div v-if="loading" class="empty-state">{{ t('misc.repo_detail_view.loading') }}</div>
  <div v-else>
    <Breadcrumb :items="[
      { label: t('misc.repo_detail_view.breadcrumb_repos'), to: '/repos' },
      { label: data.repo.name, to: null },
    ]" />

    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('misc.repo_detail_view.eyebrow') }}</div>
        <h1 class="page-title">{{ data.repo.name }}</h1>
        <p class="page-subtitle"><code class="cell-code">{{ data.repo.path }}</code></p>
      </div>
      <div class="page-actions">
        <router-link :to="`/repos/${data.repo.name}/topics`"
          class="btn btn-secondary focus-visible:outline-2 focus-visible:outline-blue-500">
          {{ t('misc.repo_detail_view.topics') }}
        </router-link>
      </div>
    </header>

    <h2 class="section-heading">{{ t('misc.repo_detail_view.branches') }}</h2>
    <Card :no-padding="true" class="mb-6">
      <div class="overflow-x-auto">
      <table class="tbl">
        <thead><tr>
          <th>{{ t('misc.repo_detail_view.col_branch') }}</th>
          <th style="width: 12rem">{{ t('misc.repo_detail_view.col_tracked') }}</th>
        </tr></thead>
        <tbody>
          <tr v-for="b in data.branches" :key="b.id">
            <td class="font-medium">{{ b.name }}</td>
            <td><Badge :color="b.is_tracked ? 'green' : 'gray'"
              :label="b.is_tracked ? t('misc.repo_detail_view.yes') : t('misc.repo_detail_view.no')" /></td>
          </tr>
        </tbody>
      </table>
      </div>
    </Card>

    <h2 class="section-heading">{{ t('misc.repo_detail_view.patterns', { n: data.patterns.length }) }}</h2>
    <Card :no-padding="true" class="mb-6">
      <div class="overflow-x-auto">
      <table class="tbl">
        <thead><tr>
          <th>{{ t('misc.repo_detail_view.col_title') }}</th>
          <th style="width: 12rem">{{ t('misc.repo_detail_view.col_category') }}</th>
        </tr></thead>
        <tbody>
          <tr v-for="p in data.patterns" :key="p.slug">
            <td>
              <router-link :to="`/patterns/${p.slug}`"
                class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">
                {{ p.title }}
              </router-link>
            </td>
            <td><Badge color="purple" :label="p.category" /></td>
          </tr>
        </tbody>
      </table>
      </div>
    </Card>

    <h2 class="section-heading">{{ t('misc.repo_detail_view.rule_bundles', { n: bundles.length }) }}</h2>
    <Card :no-padding="true" class="mb-6">
      <div class="overflow-x-auto">
      <table class="tbl">
        <thead>
          <tr>
            <th>{{ t('misc.repo_detail_view.col_bundle') }}</th>
            <th style="width: 10rem">{{ t('misc.repo_detail_view.col_languages') }}</th>
            <th style="width: 9rem">{{ t('misc.repo_detail_view.col_code') }}</th>
            <th style="width: 8rem">{{ t('misc.repo_detail_view.col_status') }}</th>
            <th style="width: 8rem"></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="b in bundles" :key="b.bundle_id">
            <td>
              <div class="font-medium">{{ b.engine_id }}</div>
              <div class="cell-sub">{{ b.root }}</div>
            </td>
            <td>{{ b.languages.join(', ') }}</td>
            <td><code class="cell-code">{{ b.fingerprint }}</code></td>
            <td><Badge :color="trustColor(b)" :label="trustLabel(b)" /></td>
            <td>
              <Button size="sm" :variant="b.trusted ? 'secondary' : 'primary'"
                :disabled="busyBundle === b.bundle_id"
                @click="setTrust(b, !b.trusted)">
                {{ b.trusted ? t('misc.repo_detail_view.untrust') : t('misc.repo_detail_view.trust') }}
              </Button>
            </td>
          </tr>
          <tr v-if="!bundles.length">
            <td colspan="5" class="empty-state">
              <i18n-t keypath="misc.repo_detail_view.no_bundles" tag="span">
                <template #path><code class="cell-code">.regin/rules/&lt;id&gt;/regin-bundle.yaml</code></template>
              </i18n-t>
            </td>
          </tr>
        </tbody>
      </table>
      </div>
    </Card>

    <h2 class="section-heading">{{ t('misc.repo_detail_view.approved_wiki', { n: data.wiki.length }) }}</h2>
    <Card :no-padding="true" class="mb-6">
      <div class="overflow-x-auto">
      <table class="tbl">
        <thead><tr>
          <th>{{ t('misc.repo_detail_view.col_topic') }}</th>
          <th style="width: 12rem">{{ t('misc.repo_detail_view.col_category') }}</th>
        </tr></thead>
        <tbody>
          <tr v-for="w in data.wiki" :key="w.slug">
            <td>
              <router-link :to="`/repos/${data.repo.name}/topics?topic=${w.topic_id}`"
                class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">
                {{ w.title }}
              </router-link>
            </td>
            <td><Badge color="blue" :label="w.category" /></td>
          </tr>
          <tr v-if="!data.wiki.length && data.approved_topic_count > 0">
            <td colspan="2" class="empty-state">
              <i18n-t keypath="misc.repo_detail_view.unindexed" tag="span" :plural="data.approved_topic_count">
                <template #n>{{ data.approved_topic_count }}</template>
                <template #topics><router-link :to="`/repos/${data.repo.name}/topics`" class="table-link">{{ t('misc.repo_detail_view.topics') }}</router-link></template>
                <template #reindex><strong>{{ t('misc.repo_detail_view.reindex') }}</strong></template>
                <template #command><code>pip install sentence-transformers torch</code></template>
              </i18n-t>
            </td>
          </tr>
          <tr v-else-if="!data.wiki.length">
            <td colspan="2" class="empty-state">{{ t('misc.repo_detail_view.no_wiki') }}</td>
          </tr>
        </tbody>
      </table>
      </div>
    </Card>

  </div>
</template>
