<script setup>
// The level track: SPEC → BUILD → SHIP as stations on a dashed line, a bot at
// the current one, the ship flag coloured by outcome. Classic's props plus two
// optional marks — `live` hangs an AGENT tag over the bot, `openDefects` a bug
// beside it — so a call site that passes neither gets a plain track.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import PixelSprite from '../PixelSprite.vue'

const props = defineProps({
  stage: { type: String, required: true },
  compact: { type: Boolean, default: false },
  showLabel: { type: Boolean, default: true },
  live: { type: Boolean, default: false },
  openDefects: { type: Number, default: 0 },
})

const { t } = useI18n()

const STATIONS = [
  { key: 'spec', nameKey: 'pipeline.pixel_stage_track.station.spec' },
  { key: 'build', nameKey: 'pipeline.pixel_stage_track.station.build' },
  { key: 'ship', nameKey: 'pipeline.pixel_stage_track.station.ship' },
]
const AT = { spec: 0, building: 1, shipped: 2, escaped: 2 }
const FLAG = { shipped: 'flag', escaped: 'flag.escaped' }

const at = computed(() => AT[props.stage] ?? -1)
const flag = computed(() => FLAG[props.stage] || 'flag.cold')
const scale = computed(() => (props.compact ? 1 : 2))
// A stage outside AT has no word of its own, so it reads as the raw value.
const word = computed(() => (Object.hasOwn(AT, props.stage) ? t(`pipeline.pixel_stage_track.word.${props.stage}`) : props.stage))
const label = computed(() => [
  t('pipeline.pixel_stage_track.aria_stage', { stage: word.value }),
  props.live && t('pipeline.pixel_stage_track.aria_live'),
  props.openDefects > 0 && t('pipeline.pixel_stage_track.aria_defects', { n: props.openDefects }, props.openDefects),
].filter(Boolean).join(' · '))
</script>

<template>
  <div
    data-pl-part="level"
    :data-stage="stage"
    :data-pl-compact="compact ? '' : undefined"
    role="img"
    :aria-label="label"
  >
    <div data-pl-part="level-track">
      <span
        v-for="(s, i) in STATIONS"
        :key="s.key"
        data-pl-part="level-station"
        :data-reached="i <= at ? '' : undefined"
        :data-current="i === at ? '' : undefined"
      >
        <span data-pl-part="level-actors">
          <span v-if="i === at" data-pl-part="level-bot">
            <span v-if="live" data-pl-part="level-agent" data-testid="level-agent">{{ t('pipeline.pixel_stage_track.agent') }}</span>
            <PixelSprite name="bot" :scale="scale" data-pl-glyph="feature.building" />
          </span>
          <PixelSprite v-if="i === 2" :name="flag" :scale="scale" :data-pl-glyph="`feature.${stage === 'escaped' ? 'escaped' : 'shipped'}`" />
          <PixelSprite v-if="i === at && openDefects > 0" name="bug" :scale="scale" data-pl-glyph="defect.wild" data-testid="level-bug" />
        </span>
        <i data-pl-part="level-tick" />
        <span v-if="!compact" data-pl-part="level-name">{{ t(s.nameKey) }}</span>
      </span>
    </div>
    <span v-if="compact && showLabel" data-pl-part="level-word" :data-value="stage">{{ word }}</span>
  </div>
</template>
