<script setup>
import { useI18n } from 'vue-i18n'
import { useConfirm } from '../composables/useConfirm'
import { useAppliedPlScope } from '../composables/usePipelineTheme'
import Button from './ui/Button.vue'

const { t } = useI18n()
const { dialog, ok, cancel } = useConfirm()
// Mounted by the app layout, outside the shell's provide(): the confirm
// reads the applied theme directly, so one raised from a shell tab wears it.
const plScope = useAppliedPlScope()
const part = name => (plScope.value ? name : undefined)

function onOverlay(e) {
  if (e.target === e.currentTarget) cancel()
}

function onKeydown(e) {
  if (e.key === 'Escape') cancel()
}
</script>

<template>
  <Teleport to="body">
    <div
      v-if="dialog.visible"
      class="cd-overlay fixed inset-0 z-50 flex items-center justify-center cursor-pointer"
      @click="onOverlay"
      @keydown="onKeydown"
    >
      <div
        class="cd-box cursor-default"
        role="alertdialog" aria-modal="true" aria-labelledby="cd-title"
        :data-pl-part="part('dialog')"
      >
        <div :data-pl-part="part('dialog-head')">
          <h3 id="cd-title" class="cd-title" :data-pl-part="part('dialog-title')">{{ dialog.title }}</h3>
        </div>
        <p class="cd-msg" :data-pl-part="part('dialog-lead')">{{ dialog.message }}</p>
        <ul v-if="dialog.links.length" class="cd-links" data-testid="confirm-links">
          <li v-for="link in dialog.links" :key="link.to">
            <router-link :to="link.to" @click="cancel">{{ link.label }}</router-link>
          </li>
        </ul>
        <div class="cd-foot" :data-pl-part="part('dialog-foot')">
          <Button variant="secondary" :data-pl-part="part('key')" @click="cancel">{{ t('common.actions.cancel') }}</Button>
          <Button
            :variant="dialog.danger ? 'danger' : 'primary'"
            :data-pl-part="part(dialog.danger ? 'key' : 'key--primary')"
            :data-tone="(plScope && dialog.danger) ? 'danger' : undefined"
            @click="ok"
          >
            {{ dialog.title }}
          </Button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.cd-overlay, .cd-overlay:hover { background: rgba(var(--scrim-rgb), 0.45); }
.cd-box {
  width: min(24rem, calc(100vw - 2rem));
  max-height: calc(100vh - 4rem);
  overflow-y: auto;
  background: var(--color-surface);
  color: var(--color-fg);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-xl);
  box-shadow: var(--ds-shadow-lg);
  padding: 1.25rem;
}
.cd-title { font-size: 1rem; font-weight: 600; color: var(--color-fg); }
.cd-msg { margin-top: 0.25rem; font-size: 0.875rem; color: var(--color-fg-muted); white-space: pre-line; }
.cd-links { margin-top: 0.5rem; display: flex; flex-wrap: wrap; gap: 0.5rem; font-size: 0.875rem; }
.cd-links a { color: var(--color-primary); text-decoration: underline; }
.cd-foot { margin-top: 1.25rem; display: flex; justify-content: flex-end; gap: 0.5rem; }
</style>
