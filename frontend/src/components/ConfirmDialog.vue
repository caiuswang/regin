<script setup>
import { useI18n } from 'vue-i18n'
import { useConfirm } from '../composables/useConfirm'
import Button from './ui/Button.vue'

const { t } = useI18n()
const { dialog, ok, cancel } = useConfirm()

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
      class="fixed inset-0 bg-black/40 hover:bg-black/40 z-50 flex items-center justify-center cursor-pointer"
      @click="onOverlay"
      @keydown="onKeydown"
    >
      <div class="bg-white rounded-lg shadow-xl max-w-sm w-full mx-4 overflow-hidden cursor-default">
        <div class="px-5 pt-5 pb-3">
          <h3 class="text-base font-semibold text-gray-900 mb-1">{{ dialog.title }}</h3>
          <p class="text-sm text-gray-500 whitespace-pre-line">{{ dialog.message }}</p>
          <ul v-if="dialog.links.length" class="mt-2 flex flex-wrap gap-2 text-sm" data-testid="confirm-links">
            <li v-for="link in dialog.links" :key="link.to">
              <router-link :to="link.to" class="text-blue-600 underline" @click="cancel">{{ link.label }}</router-link>
            </li>
          </ul>
        </div>
        <div class="flex justify-end gap-2 px-5 pb-4">
          <Button variant="secondary" @click="cancel">{{ t('common.actions.cancel') }}</Button>
          <Button
            :variant="dialog.danger ? 'danger' : 'primary'"
            @click="ok"
          >
            {{ dialog.title }}
          </Button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
