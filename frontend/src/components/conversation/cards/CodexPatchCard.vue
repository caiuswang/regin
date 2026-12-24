<script setup>
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import CodexPatchBody from '../../CodexPatchBody.vue'
import Icon from '../../ui/Icon.vue'
import { codexPatch } from '../../../utils/codexPatch.js'

const props = defineProps({ span: { type: Object, required: true } })
defineEmits(['activate'])
const { t } = useI18n()
const open = ref(false)
const patch = computed(() => codexPatch(props.span))
const single = computed(() => patch.value.files.length === 1 ? patch.value.files[0] : null)
</script>

<template>
  <details class="min-w-0 rounded-lg border border-transparent open:border-orange-200"
    data-testid="codex-patch-card" @toggle="open = $event.target.open">
    <summary class="flex cursor-pointer items-baseline gap-2 rounded-lg px-2.5 py-1.5 pr-8 text-xs hover:bg-slate-50 focus-visible:outline-blue-500"
      :class="{ 'rounded-b-none bg-orange-50': open }" @click="$emit('activate', span)">
      <span class="shrink-0 font-semibold text-orange-700">{{ single?.op || t('sessions.codex_patch.files') }}</span>
      <span class="min-w-0 flex-1 break-all font-mono text-fg">{{ single?.path }}<template v-if="single?.to"> → {{ single.to }}</template><template v-if="patch.files.length > 1">{{ patch.files.length }}</template></span>
      <span class="shrink-0 text-[11px]" :class="patch.failed ? 'font-semibold text-danger' : 'text-fg-subtle'">{{ patch.statusLabel }}</span>
      <Icon :name="open ? 'chevron-down' : 'chevron-right'" :size="12" class="self-center text-fg-subtle" />
    </summary>
    <CodexPatchBody v-if="open" :patch="patch" :hide-file-heading="!!single" />
  </details>
</template>
