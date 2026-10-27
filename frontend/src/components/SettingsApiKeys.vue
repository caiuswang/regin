<script setup>
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../api.js'
import Badge from './Badge.vue'
import Card from './Card.vue'
import Button from './ui/Button.vue'
import Icon from './ui/Icon.vue'
import Input from './ui/Input.vue'
import { KEY_SCOPES, useApiKeys } from '../composables/useApiKeys.js'
import { useCopy } from '../composables/useCopy.js'

const { t } = useI18n()
const { keys, loading, saving, formError, minted, load, mint, revoke, dismissMinted } = useApiKeys()
const { copyText, isCopied } = useCopy()

const currentUser = ref(api.getStoredUser())
const isAdmin = computed(() => currentUser.value?.role === 'admin')
const newKeyName = ref('')

async function submit() {
  if (await mint(newKeyName.value)) newKeyName.value = ''
}

onMounted(load)
</script>

<template>
  <div class="space-y-5">
    <div class="sv-section-header">
      <h2 class="sv-section-title">{{ t('shell.settings_api_keys.title') }}</h2>
      <i18n-t keypath="shell.settings_api_keys.desc" tag="p" class="sv-section-desc" scope="global">
        <template #endpoint><code>POST /api/tasks/capture</code></template>
      </i18n-t>
    </div>

    <div v-if="!isAdmin" class="empty-state" data-testid="keys-forbidden">
      {{ t('shell.settings_api_keys.forbidden') }}
    </div>

    <template v-else>
      <Card v-if="minted" data-testid="minted-key">
        <h2 class="card-header">{{ t('shell.settings_api_keys.minted_title', { name: minted.name }) }}</h2>
        <p class="minted-warning" role="alert">
          {{ t('shell.settings_api_keys.minted_warning') }}
        </p>
        <div class="minted-row">
          <code class="minted-value">{{ minted.key }}</code>
          <Button variant="secondary" size="sm" :aria-label="t('shell.settings_api_keys.copy_aria')"
                  data-testid="copy-key" @click="copyText(minted.key)">
            <Icon :name="isCopied(minted.key) ? 'check' : 'copy'" :size="13" />
            {{ isCopied(minted.key) ? t('shell.settings_api_keys.copied') : t('common.actions.copy') }}
          </Button>
          <Button variant="ghost" size="sm" @click="dismissMinted">{{ t('shell.settings_api_keys.done') }}</Button>
        </div>
      </Card>

      <Card>
        <h2 class="card-header">{{ t('shell.settings_api_keys.mint_title') }}</h2>
        <div class="max-w-sm">
          <label class="field-label" for="key-name">{{ t('shell.settings_api_keys.name_label') }}</label>
          <Input
            id="key-name"
            v-model="newKeyName"
            type="text"
            :error="!!formError"
            :placeholder="t('shell.settings_api_keys.name_placeholder')"
            :aria-label="t('shell.settings_api_keys.name_aria')"
            @keyup.enter="submit"
          />
        </div>
        <p class="text-xs text-slate-500 mt-2">{{ t('shell.settings_api_keys.scopes_line', { scopes: KEY_SCOPES.join(', ') }) }}</p>
        <p v-if="formError" class="minted-error" role="alert" data-testid="key-form-error">{{ formError }}</p>
        <Button variant="primary" class="mt-4" :disabled="saving || !newKeyName.trim()"
                data-testid="mint-key" @click="submit">
          {{ t('shell.settings_api_keys.mint_button') }}
        </Button>
      </Card>

      <div v-if="loading" class="empty-state">{{ t('shell.settings_api_keys.loading') }}</div>
      <div v-else-if="!keys.length" class="empty-state" data-testid="keys-empty">
        {{ t('shell.settings_api_keys.empty') }}
      </div>
      <Card v-else :no-padding="true">
        <div class="overflow-x-auto">
          <table class="tbl" data-testid="keys-table">
            <thead>
              <tr>
                <th>{{ t('shell.settings_api_keys.col.name') }}</th>
                <th>{{ t('shell.settings_api_keys.col.prefix') }}</th>
                <th>{{ t('shell.settings_api_keys.col.scopes') }}</th>
                <th>{{ t('shell.settings_api_keys.col.created') }}</th>
                <th>{{ t('shell.settings_api_keys.col.last_used') }}</th>
                <th>{{ t('shell.settings_api_keys.col.actions') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="key in keys" :key="key.id">
                <td class="font-medium">{{ key.name }}</td>
                <td class="font-mono text-xs">{{ key.key_prefix }}…</td>
                <td>
                  <Badge v-for="scope in key.scopes" :key="scope" color="blue" :label="scope" />
                </td>
                <td class="text-xs text-slate-500 font-mono">{{ key.created_at }}</td>
                <td class="text-xs text-slate-500 font-mono">{{ key.last_used_at || t('shell.settings_api_keys.never') }}</td>
                <td>
                  <Badge v-if="key.revoked" color="gray" :label="t('shell.settings_api_keys.revoked')" />
                  <Button v-else variant="danger" size="sm" :aria-label="t('shell.settings_api_keys.revoke_aria', { name: key.name })"
                          @click="revoke(key)">
                    {{ t('shell.settings_api_keys.revoke') }}
                  </Button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </Card>
    </template>
  </div>
</template>

<style scoped>
.minted-warning {
    font-size: 0.8125rem;
    color: var(--color-danger);
    margin-bottom: 0.75rem;
}
.minted-error {
    margin-top: 0.75rem;
    font-size: 0.8125rem;
    color: var(--color-danger);
}
.minted-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
}
.minted-value {
    flex: 1;
    min-width: 0;
    padding: 0.5rem 0.75rem;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface-2);
    font-size: 0.8125rem;
    color: var(--color-fg);
    overflow-wrap: anywhere;
}
</style>
