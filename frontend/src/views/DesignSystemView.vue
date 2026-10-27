<script setup>
// Living showcase + manual-QA surface for the unified design system.
// Each primitive added in the rollout gets a section here so we can eyeball
// every variant/size/state in one place, in both light and dark themes.
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../components/ui/Button.vue'
import Input from '../components/ui/Input.vue'
import Textarea from '../components/ui/Textarea.vue'
import Select from '../components/ui/Select.vue'
import Checkbox from '../components/ui/Checkbox.vue'
import RadioGroup from '../components/ui/RadioGroup.vue'
import ToggleSwitch from '../components/ToggleSwitch.vue'
import Dialog from '../components/ui/Dialog.vue'
import Tooltip from '../components/ui/Tooltip.vue'
import Popover from '../components/ui/Popover.vue'
import DropdownMenu from '../components/ui/DropdownMenu.vue'
import Tabs from '../components/ui/Tabs.vue'
import Badge from '../components/Badge.vue'
import { severityColor } from '../composables/useBadgeColor'

const { t } = useI18n()

const loadingDemo = ref(false)
function fakeWork() {
  loadingDemo.value = true
  setTimeout(() => (loadingDemo.value = false), 1500)
}

const VARIANTS = ['primary', 'secondary', 'danger', 'ghost', 'link']
const SIZES = ['sm', 'md', 'lg']

// Form-control demo state
const text = ref('hello')
const area = ref('multi-line\ntext')
const pick = ref('beta')
const checked = ref(true)
const choice = ref('overwrite')
const toggled = ref(true)
const SELECT_OPTS = computed(() => ['alpha', 'beta', 'gamma'].map((value) => ({
  value, label: t(`misc.design_system_view.select_opt.${value}`),
})))
const RADIO_OPTS = computed(() => ['skip', 'overwrite', 'rename'].map((value) => ({
  value, label: t(`misc.design_system_view.radio_opt.${value}`),
})))

// Overlay demo state
const dialogOpen = ref(false)
const popoverOpen = ref(false)
const lastMenuKey = ref(null)
const lastMenuAction = computed(() => (lastMenuKey.value ? t(lastMenuKey.value) : '—'))
const MENU_ITEMS = computed(() => [
  { label: t('common.actions.edit'), onSelect: () => (lastMenuKey.value = 'common.actions.edit') },
  { label: t('misc.design_system_view.duplicate'), onSelect: () => (lastMenuKey.value = 'misc.design_system_view.duplicate') },
  { separator: true },
  { label: t('common.actions.delete'), danger: true, onSelect: () => (lastMenuKey.value = 'common.actions.delete') },
])

// Tabs + badge demo state
const seg = ref('schema')
const underline = ref('templates')
const tabsOf = (values) => values.map((value) => ({ value, label: t(`misc.design_system_view.tab.${value}`) }))
const SEG_TABS = computed(() => tabsOf(['schema', 'diff', 'findings']))
const UL_TABS = computed(() => tabsOf(['templates', 'grader']))
const BADGES = [
  ['green', 'ratified'], ['yellow', 'pending'], ['red', 'rejected'],
  ['blue', 'proposed'], ['purple', 'built_in'], ['gray', 'draft'],
]
</script>

<template>
  <div class="ds-page">
    <header class="ds-head">
      <h1 class="text-xl font-semibold text-fg">{{ t('misc.design_system_view.title') }}</h1>
      <p class="text-sm text-fg-subtle">
        {{ t('misc.design_system_view.intro') }}
      </p>
    </header>

    <section class="ds-section">
      <h2 class="ds-h2">{{ t('misc.design_system_view.h_button_variants') }}</h2>
      <div class="ds-row">
        <Button v-for="v in VARIANTS" :key="v" :variant="v">{{ v }}</Button>
      </div>
    </section>

    <section class="ds-section">
      <h2 class="ds-h2">{{ t('misc.design_system_view.h_button_sizes') }}</h2>
      <div class="ds-row">
        <Button v-for="s in SIZES" :key="s" variant="primary" :size="s">{{ t('misc.design_system_view.size', { s }) }}</Button>
        <Button size="icon" variant="secondary" :aria-label="t('misc.design_system_view.settings_aria')">⚙</Button>
      </div>
    </section>

    <section class="ds-section">
      <h2 class="ds-h2">{{ t('misc.design_system_view.h_button_states') }}</h2>
      <div class="ds-row">
        <Button variant="primary" disabled>{{ t('misc.design_system_view.disabled') }}</Button>
        <Button variant="secondary" disabled>{{ t('misc.design_system_view.disabled') }}</Button>
        <Button variant="primary" :loading="loadingDemo" @click="fakeWork">
          {{ loadingDemo ? t('misc.design_system_view.working') : t('misc.design_system_view.click_to_load') }}
        </Button>
        <Button as="a" href="#" variant="link">{{ t('misc.design_system_view.rendered_as', { tag: '<a>' }) }}</Button>
      </div>
    </section>

    <section class="ds-section">
      <h2 class="ds-h2">{{ t('misc.design_system_view.h_form_controls') }}</h2>
      <div class="ds-grid">
        <label class="ds-field">
          <span class="ds-field-label">{{ t('misc.design_system_view.input') }}</span>
          <Input v-model="text" :placeholder="t('misc.design_system_view.type_placeholder')" />
        </label>
        <label class="ds-field">
          <span class="ds-field-label">{{ t('misc.design_system_view.select_block') }}</span>
          <Select v-model="pick" :options="SELECT_OPTS" :placeholder="t('misc.design_system_view.pick_one')" block />
        </label>
        <label class="ds-field">
          <span class="ds-field-label">{{ t('misc.design_system_view.input_disabled') }}</span>
          <Input :model-value="t('misc.design_system_view.locked_value')" disabled />
        </label>
        <label class="ds-field">
          <span class="ds-field-label">{{ t('misc.design_system_view.input_error') }}</span>
          <Input :model-value="t('misc.design_system_view.bad_value')" error />
        </label>
      </div>
      <label class="ds-field ds-field-wide">
        <span class="ds-field-label">{{ t('misc.design_system_view.textarea') }}</span>
        <Textarea v-model="area" :rows="3" />
      </label>
      <div class="ds-row ds-controls-row">
        <Checkbox v-model="checked" :label="t('misc.design_system_view.checkbox')" />
        <ToggleSwitch v-model="toggled" :on-label="t('misc.design_system_view.on')" :off-label="t('misc.design_system_view.off')" />
        <RadioGroup v-model="choice" :options="RADIO_OPTS" inline />
      </div>
      <i18n-t keypath="misc.design_system_view.select_note" tag="p" class="ds-note" scope="global">
        <template #select><code>&lt;Select&gt;</code></template>
        <template #block><code>block</code></template>
      </i18n-t>
      <div class="ds-row ds-controls-row">
        <Select v-model="pick" :options="SELECT_OPTS" :placeholder="t('misc.design_system_view.default_content_width')" />
        <span class="ds-block-demo"><Select v-model="pick" :options="SELECT_OPTS" :placeholder="t('misc.design_system_view.block_fills')" block /></span>
      </div>
    </section>

    <section class="ds-section">
      <h2 class="ds-h2">{{ t('misc.design_system_view.h_overlays') }}</h2>
      <div class="ds-row">
        <Button variant="primary" @click="dialogOpen = true">{{ t('misc.design_system_view.open_dialog') }}</Button>
        <Dialog
          v-model:open="dialogOpen"
          :title="t('misc.design_system_view.dialog_title')"
          :description="t('misc.design_system_view.dialog_desc')"
        >
          <p>{{ t('misc.design_system_view.dialog_body') }}</p>
          <template #footer>
            <Button variant="secondary" @click="dialogOpen = false">{{ t('common.actions.cancel') }}</Button>
            <Button variant="primary" @click="dialogOpen = false">{{ t('misc.design_system_view.confirm') }}</Button>
          </template>
        </Dialog>

        <Tooltip :content="t('misc.design_system_view.tooltip_content')">
          <Button variant="secondary">{{ t('misc.design_system_view.hover_tooltip') }}</Button>
        </Tooltip>

        <Popover v-model:open="popoverOpen">
          <template #trigger>
            <Button variant="secondary">{{ t('misc.design_system_view.open_popover') }}</Button>
          </template>
          <div class="ds-pop-body">
            <p class="text-sm text-fg">{{ t('misc.design_system_view.popover_content') }}</p>
            <Button size="sm" variant="primary" @click="popoverOpen = false">{{ t('misc.design_system_view.got_it') }}</Button>
          </div>
        </Popover>

        <DropdownMenu :items="MENU_ITEMS">
          <template #trigger>
            <Button variant="ghost" size="icon" :aria-label="t('misc.design_system_view.more_actions_aria')">⋯</Button>
          </template>
        </DropdownMenu>
        <span class="text-xs text-fg-subtle">{{ t('misc.design_system_view.menu_picked', { action: lastMenuAction }) }}</span>
      </div>
    </section>

    <section class="ds-section">
      <h2 class="ds-h2">{{ t('misc.design_system_view.h_tabs') }}</h2>
      <div class="ds-tabs-demo">
        <Tabs v-model="seg" :tabs="SEG_TABS" variant="segmented" />
        <span class="text-xs text-fg-subtle">{{ t('misc.design_system_view.active', { value: seg }) }}</span>
      </div>
      <div class="ds-tabs-demo">
        <Tabs v-model="underline" :tabs="UL_TABS" variant="underline" />
        <span class="text-xs text-fg-subtle">{{ t('misc.design_system_view.active', { value: underline }) }}</span>
      </div>
    </section>

    <section class="ds-section">
      <h2 class="ds-h2">{{ t('misc.design_system_view.h_badge') }}</h2>
      <div class="ds-row">
        <Badge v-for="[color, key] in BADGES" :key="key" :color="color">{{ t(`misc.design_system_view.badge.${key}`) }}</Badge>
        <Badge v-for="sev in ['error', 'warn']" :key="sev" :color="severityColor(sev)">{{ `severityColor('${sev}')` }}</Badge>
      </div>
    </section>
  </div>
</template>

<style scoped>
.ds-page { padding: 1.5rem; max-width: 64rem; }
.ds-head { margin-bottom: 1.5rem; }
.ds-section {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-xl);
  padding: 1.25rem;
  margin-bottom: 1rem;
}
.ds-h2 {
  font-size: 0.75rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--color-fg-subtle);
  margin-bottom: 0.875rem;
}
.ds-row { display: flex; flex-wrap: wrap; gap: 0.75rem; align-items: center; }
.ds-controls-row { gap: 1.5rem; margin-top: 1rem; }
.ds-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(14rem, 1fr));
  gap: 1rem;
}
.ds-field { display: flex; flex-direction: column; gap: 0.375rem; }
.ds-field-wide { margin-top: 1rem; }
.ds-field-label {
  font-size: 0.75rem;
  font-weight: 500;
  color: var(--color-fg-muted);
}
.ds-note {
  font-size: 0.8125rem;
  line-height: 1.5;
  color: var(--color-fg-muted);
  margin: 1rem 0 0;
  max-width: 44rem;
}
.ds-note code {
  font-size: 0.75rem;
  padding: 0.05rem 0.3rem;
  border-radius: var(--radius-sm);
  background: var(--color-background);
  border: 1px solid var(--color-border);
}
.ds-block-demo { flex: 1; min-width: 0; }
.ds-pop-body { display: flex; flex-direction: column; gap: 0.5rem; }
.ds-tabs-demo { display: flex; align-items: center; gap: 1rem; margin-bottom: 1rem; }
.ds-tabs-demo:last-child { margin-bottom: 0; }
</style>
