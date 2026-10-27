<script setup>
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'

const route = useRoute()
const { t } = useI18n()
</script>

<template>
  <div class="space-y-5">
    <div class="page-header">
      <div>
        <div class="page-eyebrow">404</div>
        <h1 class="page-title">{{ t('shell.not_found.title') }}</h1>
        <i18n-t keypath="shell.not_found.no_match" tag="p" class="page-subtitle" scope="global">
          <template #path><code class="text-[13px]">{{ route.fullPath }}</code></template>
        </i18n-t>
      </div>
    </div>
    <router-link to="/" class="text-link">{{ t('shell.not_found.back') }}</router-link>
  </div>
</template>
