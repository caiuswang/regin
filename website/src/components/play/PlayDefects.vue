<script setup>
import PixelSprite from './PixelSprite.vue'
import Button from '../ui/Button.vue'
import { BUG_PALETTE, BUG_ROWS } from '../../content/play.js'
import { useContent } from '../../i18n/content.js'
import { fill, useUi } from '../../i18n/locale.js'

defineProps({ st: { type: Object, required: true } })
defineEmits(['fix'])
const content = useContent()
const ui = useUi()
</script>

<template>
  <p class="play-micro-label play-defects-head">{{ ui.playDefectsHead }}</p>
  <div v-for="(text, i) in content.play.P_DEFECTS" :key="i" class="play-defect" :class="{ 'is-fixed': st.fixed[i] }">
    <Button variant="bare" class="play-bug" :disabled="st.fixed[i]" :aria-label="fill(ui.playDefectFix, { text })" @click="$emit('fix', i)">
      <span class="play-bug-sprite"><PixelSprite :rows="BUG_ROWS" :palette="BUG_PALETTE" /></span>
    </Button>
    <span class="play-defect-text">
      <span class="play-defect-name">{{ text }}</span>
      <span class="play-defect-st">{{ st.fixed[i] ? ui.playDefectClosed : ui.playDefectOpen }}</span>
    </span>
  </div>
</template>
