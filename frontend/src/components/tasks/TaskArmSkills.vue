<script setup>
// The skills a run opens with, as an ordered pick: the first is the prompt's
// slash command — the CLI expands only one — and the rest are named after it
// for the agent to load. The menu is what the run's directory resolves, so a
// picked name that directory lacks is kept, but said out loud. One menu adds,
// the list below it orders and removes.
import { computed, ref } from 'vue'
import Button from '../ui/Button.vue'
import Input from '../ui/Input.vue'
import Select from '../ui/Select.vue'
import { useI18n } from 'vue-i18n'

const props = defineProps({
  skills: { type: Array, required: true },
  args: { type: String, default: '' },
  catalog: { type: Array, default: () => [] },
  missing: { type: Function, required: true },
  cwd: { type: String, default: '' },
  codex: { type: Boolean, default: false },
  loaded: { type: Boolean, default: true },
})
const emit = defineEmits(['update:skills', 'update:args'])
const choice = defineModel('choice', { type: Object, default: null })
const { t } = useI18n()

const BY_NAME = '__by_name__'
const byName = ref(false)
// Reka keeps its own copy of an unset value and emits only when that copy
// changes, so re-picking the last pick would be silent; a fresh Select per pick
// starts with nothing chosen.
const menuKey = ref(0)
const typed = ref('')

const sourceOf = computed(() => new Map(props.catalog.map(s => [s.name, s.source])))

const menu = computed(() => {
  if (props.codex) {
    return props.catalog.map(s => ({ value: s.name, count: s.source,
      label: s.description ? `$${s.name} · ${s.description}` : `$${s.name}` }))
  }
  const offered = props.catalog
    .filter(s => !props.skills.includes(s.name))
    .map(s => ({ value: s.name, label: s.name, count: s.source }))
  return [
    ...offered,
    ...(offered.length ? [{ separator: true }] : []),
    { value: BY_NAME, label: t('pipeline.task_arm_skills.by_name') },
  ]
})

const missingNames = computed(() => props.skills.filter(name => props.missing(name)))
const where = computed(() => props.cwd || t('pipeline.task_arm_sheet.server_cwd'))

function add(name) {
  if (name && !props.skills.includes(name)) emit('update:skills', [...props.skills, name])
}

function pick(value) {
  menuKey.value++
  if (props.codex) {
    const selected = props.catalog.find(skill => skill.name === value)
    if (!props.loaded || !selected) return
    choice.value = { name: selected.name, id: selected.id }
    emit('update:skills', [selected.name])
    return
  }
  if (value === BY_NAME) {
    byName.value = true
    return
  }
  add(value)
}

function remove(name) {
  if (choice.value?.name === name) choice.value = null
  emit('update:skills', props.skills.filter(n => n !== name))
}

function addTyped() {
  const name = typed.value.trim().replace(/^\/+/, '')
  typed.value = ''
  if (!name) return
  add(name)
  byName.value = false
}
</script>

<template>
  <div class="arm-skills" data-testid="task-arm-skills">
    <label class="live-launch-lbl" for="task-arm-skill" data-pl-part="field-label">
      {{ t('pipeline.task_arm_skills.label') }} <i18n-t v-if="!codex" keypath="pipeline.task_arm_skills.label_note" tag="span" class="arm-skills-note" data-pl-part="field-hint" scope="global">
        <template #command><code>/&lt;skill&gt;</code></template>
      </i18n-t>
    </label>
    <Select
      id="task-arm-skill"
      :key="menuKey"
      :model-value="null"
      block
      :options="menu"
      :placeholder="skills.length && !codex ? t('pipeline.task_arm_skills.add_another') : t('pipeline.task_arm_skills.pick')"
      :disabled="codex && (!loaded || !menu.length)"
      data-pl-part="input"
      data-pl-field="skill-menu"
      data-testid="task-arm-skill"
      @update:model-value="pick"
    />
    <p v-if="loaded && !catalog.length" class="arm-skills-note" data-testid="task-arm-skills-none">
      {{ t('pipeline.task_arm_skills.none_found', { where }) }}
    </p>

    <div v-if="byName && !codex" class="arm-skills-add">
      <Input
        v-model="typed"
        data-pl-part="input"
        data-testid="task-arm-skill-add"
        :placeholder="t('pipeline.task_arm_skills.name_placeholder')"
        :aria-label="t('pipeline.task_arm_skills.name_aria')"
        @keydown.enter.prevent="addTyped"
      />
      <Button variant="ghost" size="sm" data-pl-part="key" data-testid="task-arm-skill-add-btn" @click="addTyped">{{ t('common.actions.add') }}</Button>
    </div>

    <ol v-if="skills.length" class="arm-skills-picked" :aria-label="t('pipeline.task_arm_skills.picked_aria')" data-pl-part="skill-list">
      <li v-for="(name, i) in skills" :key="name" data-pl-part="skill" :data-testid="`task-arm-skill-picked-${name}`">
        <span class="arm-skills-order" data-pl-part="skill-order">{{ i === 0 ? t('pipeline.task_arm_skills.opens') : `+${i}` }}</span>
        <span class="arm-skills-name">{{ name }}</span>
        <span v-if="sourceOf.get(name)" class="arm-skills-src">{{ sourceOf.get(name) }}</span>
        <span v-if="missing(name)" class="arm-skills-miss">{{ t('pipeline.task_arm_skills.not_in_repo') }}</span>
        <Button
          variant="ghost"
          size="sm"
          class="arm-skills-remove"
          :data-testid="`task-arm-skill-remove-${name}`"
          :aria-label="t('pipeline.task_arm_skills.remove_aria', { name })"
          @click="remove(name)"
        >×</Button>
      </li>
    </ol>

    <Input
      v-if="skills.length"
      :model-value="args"
      data-pl-part="input"
      data-pl-field="skill-args"
      data-testid="task-arm-skill-args"
      :placeholder="t('pipeline.task_arm_skills.args_placeholder')"
      :aria-label="t('pipeline.task_arm_skills.args_aria')"
      @update:model-value="v => emit('update:args', v)"
    />
    <p v-if="missingNames.length" class="live-launch-warn" role="status" data-testid="task-arm-skill-missing">
      {{ t('pipeline.task_arm_skills.missing', { names: missingNames.join(', '), where }, missingNames.length) }}
    </p>
  </div>
</template>

<style scoped>
.arm-skills {
    display: flex;
    flex-direction: column;
    gap: 6px;
    min-width: 0;
}

.arm-skills-note {
    font-size: 0.8125rem;
    color: var(--color-fg-muted);
}

.arm-skills-picked {
    display: flex;
    flex-direction: column;
    gap: 4px;
    margin: 0;
    padding: 0;
    list-style: none;
}

.arm-skills-picked li {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    padding: 4px 4px 4px 10px;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
}

.arm-skills-name {
    font-family: var(--font-mono);
    font-size: 0.8125rem;
    min-width: 0;
    overflow-wrap: anywhere;
}

.arm-skills-order,
.arm-skills-src {
    flex: none;
    font-size: 0.75rem;
    color: var(--color-fg-muted);
}

.arm-skills-order {
    min-width: 3.25em;
    font-weight: 600;
}

.arm-skills-miss {
    font-size: 0.75rem;
    color: var(--color-warning-strong);
}

.arm-skills-remove {
    flex: none;
    margin-left: auto;
}

.arm-skills-add {
    display: flex;
    gap: 6px;
    align-items: center;
}
</style>
