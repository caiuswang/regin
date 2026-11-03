<script setup>
import Button from '../ui/Button.vue'
import { useUi } from '../../i18n/locale.js'

defineProps({ track: { type: Array, required: true } })
defineEmits(['go'])
const ui = useUi()
</script>

<template>
  <ol class="play-track" :aria-label="ui.playStagesAria">
    <li v-for="(t, i) in track" :key="t.code">
      <Button
        variant="bare" class="play-track-key"
        :class="{ 'is-current': t.current, 'is-ok': t.ok, 'is-locked': t.locked }"
        :disabled="t.locked" :aria-current="t.current ? 'step' : undefined"
        :aria-label="`${t.mark} ${t.label}`"
        @click="$emit('go', i)"
      >
        <span class="play-track-mark">{{ t.mark }}</span>
        <span class="play-track-label">{{ t.label }}</span>
      </Button>
    </li>
  </ol>
</template>
