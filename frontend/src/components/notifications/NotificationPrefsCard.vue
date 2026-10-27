<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Card from '../Card.vue'
import Button from '../ui/Button.vue'
import Input from '../ui/Input.vue'
import ToggleSwitch from '../ToggleSwitch.vue'
import { INBOX_TYPES, NOTIFICATION_TIERS } from '../../constants/inboxTypes'
import { useNotificationPrefs } from '../../composables/useNotificationPrefs'
import { useOsNotifications } from '../../composables/useOsNotifications'

// Browser-local, deliberately: OS permission is granted to an origin in one
// browser, and how loudly this machine should interrupt is a property of where
// you are sitting — not of the account. It is therefore NOT part of the
// server-side agent_messages block above, which configures the push channels.
const { prefs, set, LIMITS } = useNotificationPrefs()
const os = useOsNotifications()

const { t } = useI18n()

const tiers = computed(() => [1, 2, 3].map(tier => ({
  tier,
  ...NOTIFICATION_TIERS[tier],
  types: INBOX_TYPES.filter(x => x.tier === tier).map(x => t(x.labelKey)).join(' · '),
})))

const osLabel = computed(() => {
  if (!os.supported) return t('misc.notification_prefs_card.os_label.unsupported')
  if (os.permission.value === 'denied') return t('misc.notification_prefs_card.os_label.denied')
  if (os.permission.value === 'granted') {
    return prefs.osEnabled ? t('misc.notification_prefs_card.os_label.on') : t('misc.notification_prefs_card.os_label.off')
  }
  return t('misc.notification_prefs_card.os_label.enable')
})

const osStatus = computed(() => {
  if (!os.supported) return t('misc.notification_prefs_card.os_status.unsupported')
  if (os.permission.value === 'denied') return t('misc.notification_prefs_card.os_status.denied')
  if (os.permission.value !== 'granted') return t('misc.notification_prefs_card.os_status.ask')
  return t('misc.notification_prefs_card.os_status.granted')
})
</script>

<template>
  <Card class="mt-4">
    <h3 class="np-title">{{ t('misc.notification_prefs_card.title') }}</h3>
    <p class="np-desc">
      {{ t('misc.notification_prefs_card.desc') }}
    </p>

    <table class="np-table">
      <tbody>
        <tr v-for="group in tiers" :key="group.tier">
          <th scope="row">{{ t('misc.notification_prefs_card.tier', { n: group.tier, label: t(group.labelKey) }) }}</th>
          <td>
            <div class="np-types">{{ group.types }}</div>
            <div class="np-blurb">{{ t(group.blurbKey) }}</div>
          </td>
        </tr>

        <tr>
          <th scope="row">{{ t('misc.notification_prefs_card.show_toasts') }}</th>
          <td>
            <ToggleSwitch
              :model-value="prefs.toastsEnabled"
              @update:model-value="set('toastsEnabled', $event)"
            />
            <div class="np-blurb">
              {{ t('misc.notification_prefs_card.show_toasts_blurb') }}
            </div>
          </td>
        </tr>

        <tr>
          <th scope="row">{{ t('misc.notification_prefs_card.auto_popout') }}</th>
          <td>
            <ToggleSwitch
              :model-value="prefs.autoPopout"
              @update:model-value="set('autoPopout', $event)"
            />
            <div class="np-blurb">
              {{ t('misc.notification_prefs_card.auto_popout_blurb') }}
            </div>
          </td>
        </tr>

        <tr>
          <th scope="row">{{ t('misc.notification_prefs_card.max_toasts') }}</th>
          <td>
            <Input
              class="np-input"
              type="number"
              :model-value="prefs.maxToasts"
              @update:model-value="set('maxToasts', $event)"
            />
            <div class="np-blurb">
              {{ t('misc.notification_prefs_card.max_toasts_blurb', { min: LIMITS.maxToasts[0], max: LIMITS.maxToasts[1] }) }}
            </div>
          </td>
        </tr>

        <tr>
          <th scope="row">{{ t('misc.notification_prefs_card.duration') }}</th>
          <td>
            <Input
              class="np-input"
              type="number"
              :model-value="prefs.toastDurationSec"
              @update:model-value="set('toastDurationSec', $event)"
            />
            <div class="np-blurb">
              {{ t('misc.notification_prefs_card.duration_blurb', { min: LIMITS.toastDurationSec[0], max: LIMITS.toastDurationSec[1] }) }}
            </div>
          </td>
        </tr>

        <tr>
          <th scope="row">{{ t('misc.notification_prefs_card.os') }}</th>
          <td>
            <Button
              size="sm"
              :variant="os.ready() ? 'primary' : 'secondary'"
              :disabled="!os.supported || os.permission.value === 'denied'"
              @click="os.requestPermission"
            >{{ osLabel }}</Button>
            <div class="np-blurb">{{ osStatus }}</div>
          </td>
        </tr>
      </tbody>
    </table>
  </Card>
</template>

<style scoped>
.np-title { font-size: 0.9rem; font-weight: 650; color: var(--color-fg); }

.np-desc {
  margin: 0.25rem 0 0.75rem;
  font-size: 0.8rem;
  color: var(--color-fg-muted);
  line-height: 1.55;
}

.np-table { width: 100%; border-collapse: collapse; }

.np-table th,
.np-table td {
  text-align: left;
  vertical-align: top;
  padding: 0.6rem 0.5rem;
  border-top: 1px solid var(--color-border-subtle);
}

.np-table th {
  width: 12rem;
  font-size: 0.8rem;
  font-weight: 550;
  color: var(--color-fg);
}

.np-types { font-size: 0.8rem; color: var(--color-fg); }

.np-blurb {
  margin-top: 0.25rem;
  font-size: 0.72rem;
  color: var(--color-fg-muted);
  line-height: 1.5;
}

.np-input { width: 6rem; }
</style>
