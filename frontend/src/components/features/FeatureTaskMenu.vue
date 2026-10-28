<script setup>
// A workbench task row's ⋯ menu. Only what the row can do now is drawn (I1):
// the live session only while a run has announced one, Launch only when the
// server offers `arm` for the row. Everything else here is either navigation
// or the row's membership in this feature, which any state may change.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import Button from '../ui/Button.vue'
import DropdownMenu from '../ui/DropdownMenu.vue'
import Icon from '../ui/Icon.vue'
import { liveTrace, offersArm } from '../../composables/useFeatureTaskVerbs.js'

const props = defineProps({
  task: { type: Object, required: true },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['verb'])
const { t } = useI18n()
const router = useRouter()

const label = key => t(`misc.feature_task_verbs.menu.${key}`)

const items = computed(() => {
  const task = props.task
  const trace = liveTrace(task)
  const go = to => () => router.push(to)
  const verb = name => () => emit('verb', name)
  return [
    { key: 'open', onSelect: go(`/tasks/${task.id}`) },
    trace && { key: 'live', onSelect: go(`/trace/sessions/${trace}`) },
    offersArm(task) && { key: 'arm', onSelect: verb('arm'), write: true },
    { key: 'deps', onSelect: verb('deps'), write: true },
    { separator: true },
    { key: 'move', onSelect: verb('move'), write: true },
    { key: 'detach', onSelect: verb('detach'), write: true, danger: true },
  ].filter(Boolean).map(item => (item.separator ? item : {
    label: label(item.key),
    danger: item.danger,
    disabled: item.write && props.busy,
    testid: `ft-verb-${item.key}`,
    onSelect: item.onSelect,
  }))
})
</script>

<template>
  <DropdownMenu :items="items" :head="`#${task.id}`">
    <template #trigger>
      <Button
        variant="ghost" size="sm" class="ftm-trigger" data-pl-part="key"
        :aria-label="t('misc.feature_task_verbs.menu_aria', { id: task.id })"
        :data-testid="`feature-task-menu-${task.id}`"
      >
        <Icon name="more-horizontal" :size="14" />
      </Button>
    </template>
  </DropdownMenu>
</template>

<style scoped>
/* Row height: the ledger rows hold a 40px line, and a default small button
   would set it. A phone's 44px target is restored below. */
.ftm-trigger { height: 1.5rem; min-width: 1.75rem; padding: 0 0.25rem; }
@media (max-width: 767px) {
    .ftm-trigger { min-width: 2.75rem; min-height: 2.75rem; }
}
</style>
