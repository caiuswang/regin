<script setup>
import { useI18n } from 'vue-i18n'
import { LOCALE_NAMES, SUPPORTED_LOCALES, setLocale } from '../i18n'
import { useFlash } from '../composables/useFlash'
import Button from './ui/Button.vue'

defineProps({
  // The collapsed rail has no room for "简体中文"; it shows a short tag and
  // keeps the full name as the accessible name.
  compact: { type: Boolean, default: false },
})

const { t, locale } = useI18n()
const { flash } = useFlash()

const SHORT = { en: 'EN', 'zh-CN': '中' }

async function choose(next) {
  if (next === locale.value) return
  try {
    await setLocale(next)
  } catch {
    flash(t('common.errors.locale_load_failed'), 'error')
  }
}
</script>

<template>
  <div
    class="locale-switcher"
    :class="{ 'is-compact': compact }"
    role="group"
    :aria-label="t('common.locale.label')"
    data-testid="locale-switcher"
  >
    <Button
      v-for="loc in SUPPORTED_LOCALES"
      :key="loc"
      variant="ghost"
      size="sm"
      class="locale-option focus-visible:outline-2 focus-visible:outline-blue-500"
      :class="{ 'is-active': loc === locale }"
      :lang="loc"
      :aria-pressed="loc === locale"
      :aria-label="LOCALE_NAMES[loc]"
      :title="LOCALE_NAMES[loc]"
      @click="choose(loc)"
    >{{ compact ? SHORT[loc] : LOCALE_NAMES[loc] }}</Button>
  </div>
</template>

<style scoped>
.locale-switcher {
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  border: 1px solid var(--color-slate-200);
  border-radius: 0.5rem;
  background: var(--color-slate-50);
}

.locale-switcher.is-compact { flex-direction: column; }

.locale-option {
  border: 0;
  background: transparent;
  color: var(--color-slate-600);
  font-size: 0.75rem;
  line-height: 1;
  height: auto;
  padding: 0.375rem 0.5rem;
  border-radius: 0.375rem;
  cursor: pointer;
  white-space: nowrap;
}

.locale-option:hover { color: var(--color-slate-900); }

.locale-option.is-active {
  background: var(--color-surface);
  color: var(--color-slate-900);
  font-weight: 600;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}
</style>
