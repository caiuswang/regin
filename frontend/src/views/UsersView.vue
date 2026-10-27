<script setup>
import { ref, computed, onMounted } from 'vue'
import api from '../api.js'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import Button from '../components/ui/Button.vue'
import Select from '../components/ui/Select.vue'
import Input from '../components/ui/Input.vue'
import { useFlash } from '../composables/useFlash.js'
import { useConfirm } from '../composables/useConfirm.js'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const { flash } = useFlash()
const { confirm } = useConfirm()
const currentUser = ref(api.getStoredUser())
const users = ref([])
const loading = ref(true)
const isAdmin = computed(() => currentUser.value?.role === 'admin')

const displayName = ref('')
const email = ref('')

const oldPassword = ref('')
const newPassword = ref('')
const confirmPassword = ref('')

const ROLE_OPTIONS = ['admin', 'editor', 'viewer']
const newUser = ref({ username: '', display_name: '', email: '', password: '', role: 'editor' })
const creating = ref(false)

onMounted(async () => {
  const meData = await api.get('/auth/me')
  if (meData.user) currentUser.value = meData.user

  const profile = await loadProfile()
  displayName.value = profile?.display_name || ''
  email.value = profile?.email || ''

  if (isAdmin.value) {
    users.value = await api.get('/users')
  }
  loading.value = false
})

async function loadProfile() {
  const all = await api.get('/users').catch(() => [])
  return all.find(u => u.id === currentUser.value?.id)
}

async function saveProfile() {
  const result = await api.post('/auth/profile', {
    display_name: displayName.value,
    email: email.value,
  })
  if (result.ok) {
    flash(t('shell.users.flash.profile_updated'))
    const stored = api.getStoredUser()
    if (stored) {
      stored.display_name = displayName.value
      localStorage.setItem('regin_auth_user', JSON.stringify(stored))
      currentUser.value = stored
    }
  } else {
    flash(result.msg || t('shell.users.flash.failed'), 'error')
  }
}

async function changePassword() {
  if (newPassword.value !== confirmPassword.value) {
    flash(t('shell.users.flash.passwords_mismatch'), 'error')
    return
  }
  if (newPassword.value.length < 4) {
    flash(t('shell.users.flash.password_too_short'), 'error')
    return
  }
  const result = await api.post('/auth/change-password', {
    old_password: oldPassword.value,
    new_password: newPassword.value,
  })
  if (result.ok) {
    flash(t('shell.users.flash.password_changed'))
    oldPassword.value = ''
    newPassword.value = ''
    confirmPassword.value = ''
  } else {
    flash(result.msg || result.error || t('shell.users.flash.failed'), 'error')
  }
}

async function setRole(userId, role) {
  const result = await api.post(`/users/${userId}/role`, { role })
  if (result.ok) {
    flash(result.msg)
    users.value = await api.get('/users')
  } else {
    flash(result.msg || result.error || t('shell.users.flash.failed'), 'error')
  }
}

async function deleteUser(userId, username) {
  const ok = await confirm(t('shell.users.confirm_delete.title'), t('shell.users.confirm_delete.message', { username }), true)
  if (!ok) return
  const result = await api.post(`/users/${userId}/delete`)
  if (result.ok) {
    flash(result.msg)
    users.value = await api.get('/users')
  } else {
    flash(result.msg || result.error || t('shell.users.flash.failed'), 'error')
  }
}

async function createUser() {
  if (!newUser.value.username || newUser.value.password.length < 4) {
    flash(t('shell.users.flash.create_requirements'), 'error')
    return
  }
  creating.value = true
  const result = await api.register(
    newUser.value.username,
    newUser.value.display_name || newUser.value.username,
    newUser.value.password,
    newUser.value.email || undefined,
    newUser.value.role,
  )
  creating.value = false
  if (result.ok) {
    flash(result.msg || t('shell.users.flash.user_created'))
    newUser.value = { username: '', display_name: '', email: '', password: '', role: 'editor' }
    users.value = await api.get('/users')
  } else {
    flash(result.msg || t('shell.users.flash.create_failed'), 'error')
  }
}

const roleBadgeColor = (role) => {
  if (role === 'admin') return 'red'
  if (role === 'editor') return 'blue'
  return 'gray'
}
</script>

<template>
  <div v-if="loading" class="empty-state">{{ t('shell.users.loading') }}</div>
  <div v-else>
    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('shell.users.eyebrow') }}</div>
        <h1 class="page-title">{{ t('shell.users.title') }}</h1>
        <p class="page-subtitle">{{ t('shell.users.subtitle') }}</p>
      </div>
    </header>

    <!-- Profile -->
    <Card>
      <h2 class="card-header">{{ t('shell.users.profile.heading') }}</h2>
      <div class="grid grid-cols-1 sm:grid-cols-2 gap-4 max-w-lg">
        <div>
          <label class="field-label">{{ t('shell.users.fields.username') }}</label>
          <Input :model-value="currentUser?.username" :aria-label="t('shell.users.fields.username')" disabled class="is-readonly font-mono" />
        </div>
        <div>
          <label class="field-label">{{ t('shell.users.fields.role') }}</label>
          <Input :model-value="currentUser?.role" :aria-label="t('shell.users.fields.role')" disabled class="is-readonly" />
        </div>
        <div>
          <label class="field-label">{{ t('shell.users.fields.display_name') }}</label>
          <Input v-model="displayName" type="text" :aria-label="t('shell.users.fields.display_name')" />
        </div>
        <div>
          <label class="field-label">{{ t('shell.users.fields.email') }}</label>
          <Input v-model="email" type="email" :aria-label="t('shell.users.fields.email')" />
        </div>
      </div>
      <Button variant="primary" class="mt-4" @click="saveProfile">
        {{ t('shell.users.profile.save') }}
      </Button>
    </Card>

    <!-- Change Password -->
    <Card>
      <h2 class="card-header">{{ t('shell.users.password.heading') }}</h2>
      <div class="max-w-sm space-y-3">
        <div>
          <label class="field-label">{{ t('shell.users.fields.current_password') }}</label>
          <Input v-model="oldPassword" type="password" :aria-label="t('shell.users.fields.current_password')" />
        </div>
        <div>
          <label class="field-label">{{ t('shell.users.fields.new_password') }}</label>
          <Input v-model="newPassword" type="password" :aria-label="t('shell.users.fields.new_password')" />
        </div>
        <div>
          <label class="field-label">{{ t('shell.users.fields.confirm_password') }}</label>
          <Input v-model="confirmPassword" type="password" :aria-label="t('shell.users.fields.confirm_password')" />
        </div>
      </div>
      <Button variant="primary" class="mt-4" @click="changePassword">
        {{ t('shell.users.password.submit') }}
      </Button>
    </Card>

    <!-- User Management (admin only) -->
    <template v-if="isAdmin">
      <h2 class="section-heading">{{ t('shell.users.create.heading') }}</h2>
      <Card>
        <p class="text-sm text-slate-500 mb-4">
          {{ t('shell.users.create.hint') }}
        </p>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-4 max-w-lg">
          <div>
            <label class="field-label">{{ t('shell.users.fields.username') }}</label>
            <Input v-model="newUser.username" type="text" :aria-label="t('shell.users.create.aria.username')" />
          </div>
          <div>
            <label class="field-label">{{ t('shell.users.fields.display_name') }}</label>
            <Input v-model="newUser.display_name" type="text" :placeholder="newUser.username"
              :aria-label="t('shell.users.create.aria.display_name')" />
          </div>
          <div>
            <label class="field-label">{{ t('shell.users.fields.email') }} <span class="text-slate-400 font-normal">{{ t('shell.users.fields.optional') }}</span></label>
            <Input v-model="newUser.email" type="email" :aria-label="t('shell.users.create.aria.email')" />
          </div>
          <div>
            <label class="field-label">{{ t('shell.users.fields.password') }}</label>
            <Input v-model="newUser.password" type="password" :aria-label="t('shell.users.create.aria.password')" />
          </div>
          <div>
            <label class="field-label">{{ t('shell.users.fields.role') }}</label>
            <Select v-model="newUser.role" :options="ROLE_OPTIONS" block :aria-label="t('shell.users.create.aria.role')" />
          </div>
        </div>
        <Button variant="primary" class="mt-4" :disabled="creating" @click="createUser">
          {{ t('shell.users.create.submit') }}
        </Button>
      </Card>

      <h2 class="section-heading">{{ t('shell.users.team.heading') }}</h2>
      <Card :no-padding="true">
        <div class="overflow-x-auto">
        <table class="tbl users-tbl">
          <thead>
            <tr>
              <th>{{ t('shell.users.fields.username') }}</th>
              <th>{{ t('shell.users.fields.display_name') }}</th>
              <th>{{ t('shell.users.fields.email') }}</th>
              <th>{{ t('shell.users.fields.role') }}</th>
              <th>{{ t('shell.users.team.last_login') }}</th>
              <th>{{ t('shell.users.team.actions') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="u in users" :key="u.id">
              <td class="font-medium">{{ u.username }}</td>
              <td>{{ u.display_name }}</td>
              <td class="text-slate-500">{{ u.email || '-' }}</td>
              <td><Badge :color="roleBadgeColor(u.role)" :label="u.role" /></td>
              <td class="text-xs text-slate-500 font-mono">{{ u.last_login || t('shell.users.team.never') }}</td>
              <td>
                <div v-if="u.id !== currentUser?.id" class="flex gap-2 items-center">
                  <span class="role-select-wrap">
                    <Select :model-value="u.role" :options="ROLE_OPTIONS" block
                      :aria-label="t('shell.users.team.role_for', { username: u.username })"
                      @change="setRole(u.id, $event.target.value); $event.target.value = u.role" />
                  </span>
                  <Button variant="danger" size="sm" @click="deleteUser(u.id, u.username)">
                    {{ t('common.actions.delete') }}
                  </Button>
                </div>
                <span v-else class="text-xs text-slate-400">{{ t('shell.users.team.you') }}</span>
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
.role-select-wrap {
    display: inline-block;
    width: 7rem;
    font-size: 0.75rem;
}
/* Keep the identity column visible while the rest of the row scrolls,
   so role changes / deletes always show who they apply to. */
.users-tbl th:first-child,
.users-tbl td:first-child {
    position: sticky;
    left: 0;
    z-index: 1;
    background: var(--color-white);
    box-shadow: inset -1px 0 0 var(--color-slate-100);
}
.users-tbl thead th:first-child { background: var(--color-slate-50); }
.users-tbl tbody tr:hover td:first-child { background: var(--color-slate-50); }
</style>
