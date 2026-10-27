<script setup>
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Badge from './Badge.vue'
import Button from './ui/Button.vue'

const props = defineProps({
  title: { type: String, required: true },
  subtitle: { type: String, default: '' },
  // Rendered as plain text; markup goes through the `description` slot.
  description: { type: String, default: '' },
  installed: { type: Boolean, default: null },
  loading: { type: Boolean, default: false },
  // Installed, but at least one routed command differs from what install
  // would write today (or an expected event is unrouted). Without this the
  // card cannot tell a healthy install from one that needs rewriting.
  stale: { type: Boolean, default: false },
  routedEvents: { type: Array, default: () => [] },
  commands: { type: Object, default: () => ({}) },
  expectedCommands: { type: Object, default: () => ({}) },
  staleEvents: { type: Array, default: () => [] },
  missingEvents: { type: Array, default: () => [] },
  // Events routed to a *different* regin checkout. Ownership is scoped to
  // this one, so those read as "not installed" — and Install would add a
  // second entry beside them, leaving both to fire.
  foreignEvents: { type: Array, default: () => [] },
  foreignRoots: { type: Array, default: () => [] },
})

const emit = defineEmits(['toggle', 'refresh', 'adopt'])
const { t } = useI18n()

const showWiring = ref(false)

const foreign = computed(() => props.foreignEvents.length > 0)

const foreignWhere = computed(() => props.foreignRoots.join(', ') || t('misc.hook_card.another_checkout'))

// A moved checkout makes every event foreign, and the untruncated list pushes
// the explanation out of the card.
const foreignPreview = computed(() => {
  const head = props.foreignEvents.slice(0, 3).join(', ')
  const extra = props.foreignEvents.length - 3
  return extra > 0 ? t('misc.hook_card.foreign_more', { head, extra }) : head
})

const state = computed(() => {
  if (foreign.value) return { color: 'yellow', label: t('misc.hook_card.state_other_checkout') }
  if (!props.installed) return { color: 'gray', label: t('misc.hook_card.state_not_installed') }
  return props.stale
    ? { color: 'yellow', label: t('misc.hook_card.state_needs_repair') }
    : { color: 'green', label: t('misc.hook_card.state_installed') }
})

const eventRows = computed(() => {
  const events = new Set([...props.routedEvents, ...Object.keys(props.expectedCommands)])
  return [...events].sort().map(event => ({
    event,
    current: (props.commands[event] || []).join('\n'),
    expected: props.expectedCommands[event] || '',
    stale: props.staleEvents.includes(event),
    missing: props.missingEvents.includes(event),
  }))
})
</script>

<template>
  <div class="card">
    <div class="flex items-start justify-between gap-3">
      <div class="min-w-0">
        <div class="font-medium text-gray-900">
          {{ title }}
          <span v-if="subtitle" class="text-gray-400 font-normal">&mdash; {{ subtitle }}</span>
        </div>
        <div class="text-xs text-gray-400 mt-0.5"><slot name="description">{{ description }}</slot></div>
        <div class="text-xs mt-1 flex items-center gap-2 flex-wrap">
          <span v-if="installed === null || loading" class="text-gray-400">{{ t('misc.hook_card.checking') }}</span>
          <Badge v-else :color="state.color" :label="state.label" />
          <span v-if="installed && !loading" class="text-gray-400">
            {{ t('misc.hook_card.events_routed', { n: routedEvents.length }, routedEvents.length) }}
          </span>
          <Button
            v-if="installed && !loading"
            variant="link"
            size="sm"
            @click="showWiring = !showWiring"
          >{{ showWiring ? t('misc.hook_card.hide_commands') : t('misc.hook_card.show_commands') }}</Button>
        </div>
        <i18n-t v-if="foreign && !loading" keypath="misc.hook_card.foreign_note" tag="p" class="text-xs text-amber-700 mt-1" scope="global">
          <template #preview>{{ foreignPreview }}</template>
          <template #where>{{ foreignWhere }}</template>
          <template #adopt><strong>{{ t('misc.hook_card.adopt') }}</strong></template>
          <template #install><strong>{{ t('misc.hook_card.install') }}</strong></template>
        </i18n-t>
        <p v-else-if="stale && !loading" class="text-xs text-amber-700 mt-1">
          {{ t('misc.hook_card.stale_note') }}
        </p>
      </div>
      <div v-if="installed !== null && !loading" class="flex gap-2 shrink-0">
        <Button v-if="foreign" variant="primary" size="sm" @click="emit('adopt')">{{ t('misc.hook_card.adopt') }}</Button>
        <template v-if="installed">
          <Button :variant="stale ? 'primary' : 'secondary'" size="sm" @click="emit('refresh')">{{ t('common.actions.refresh') }}</Button>
          <Button variant="secondary" size="sm" @click="emit('toggle')">{{ t('common.actions.remove') }}</Button>
        </template>
        <!-- Still offered beside Adopt: two checkouts sharing one config is a
             real setup, and only the user knows which case this is. -->
        <Button v-else :variant="foreign ? 'secondary' : 'primary'" size="sm" @click="emit('toggle')">{{ t('misc.hook_card.install') }}</Button>
      </div>
    </div>

    <div v-if="showWiring && installed" class="mt-3 border-t border-border pt-2 space-y-2">
      <div v-for="row in eventRows" :key="row.event" class="text-xs">
        <div class="flex items-center gap-2">
          <span class="font-mono text-gray-700">{{ row.event }}</span>
          <Badge v-if="row.missing" color="yellow" :label="t('misc.hook_card.not_routed')" />
          <Badge v-else-if="row.stale" color="yellow" :label="t('misc.hook_card.stale')" />
        </div>
        <pre v-if="row.current" class="text-[11px] text-gray-500 whitespace-pre-wrap break-all">{{ row.current }}</pre>
        <pre
          v-if="row.stale || row.missing"
          class="text-[11px] text-emerald-700 whitespace-pre-wrap break-all"
        >{{ row.expected }}</pre>
      </div>
    </div>
  </div>
</template>
