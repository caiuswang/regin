<script setup>
import { computed } from 'vue'
import BlockShot from '../components/blocks/BlockShot.vue'
import BlockNote from '../components/blocks/BlockNote.vue'
import PipelineTables from '../components/pipeline/PipelineTables.vue'
import FactTiles from '../components/pipeline/FactTiles.vue'
import LedgerPre from '../components/pipeline/LedgerPre.vue'
import StageHeading from '../components/pipeline/StageHeading.vue'
import PlText from '../components/pipeline/PlText.vue'
import PixelQuest from '../components/quest/PixelQuest.vue'
import { useDocSections } from '../components/docs/sections.js'
import { useContent } from '../i18n/content.js'
import overviewShot from '../assets/shots/pixel/overview.webp'
import graphShot from '../assets/shots/pixel/taskgraph.webp'
import defectsShot from '../assets/shots/pixel/defects.webp'
import featuresShot from '../assets/shots/pixel/features.webp'

const content = useContent()
const t = computed(() => content.value.pipeline.PIPELINE_COPY)

useDocSections(() => content.value.pipeline.PIPELINE_SECTIONS)
</script>

<template>
  <div class="pl-page">
    <section id="s-loop" class="pl-section is-wide">
      <h2 class="pl-h2">{{ t.loop.h }}</h2>
      <PixelQuest />
      <p class="pl-p"><PlText :text="t.loop.p" /></p>
      <BlockShot :src="overviewShot" :alt="t.loop.alt">
        <PlText :text="t.loop.cap" />
      </BlockShot>
      <PipelineTables kind="loop" />
    </section>

    <section id="s-example" class="pl-section is-wide">
      <h2 class="pl-h2">{{ t.example.h }}</h2>
      <p class="pl-p"><PlText :text="t.example.p" /></p>
      <FactTiles />
    </section>

    <section id="s-spec" class="pl-section">
      <StageHeading :stage="1" :title="t.spec.h" />
      <p class="pl-p"><PlText :text="t.spec.p" /></p>
    </section>

    <section id="s-slices" class="pl-section">
      <StageHeading :stage="2" :title="t.slices.h" />
      <p class="pl-p"><PlText :text="t.slices.p" /></p>
      <PipelineTables kind="slices" />
      <BlockShot :src="graphShot" :alt="t.slices.alt" :cap="t.slices.cap" />
    </section>

    <section id="s-runs" class="pl-section">
      <StageHeading :stage="3" :title="t.runs.h" />
      <p class="pl-p"><PlText :text="t.runs.p" /></p>
    </section>

    <section id="s-defects" class="pl-section">
      <StageHeading :stage="4" :title="t.defects.h" />
      <p class="pl-p"><PlText :text="t.defects.p" /></p>
      <BlockShot :src="defectsShot" :alt="t.defects.alt" :cap="t.defects.cap" />
    </section>

    <section id="s-ship" class="pl-section">
      <StageHeading :stage="5" :title="t.ship.h" />
      <p class="pl-p"><PlText :text="t.ship.p" /></p>
      <LedgerPre />
    </section>

    <section id="s-features" class="pl-section">
      <h2 class="pl-h2">{{ t.features.h }}</h2>
      <p class="pl-p"><PlText :text="t.features.p" /></p>
      <BlockShot :src="featuresShot" :alt="t.features.alt" />
      <BlockNote tone="TIP" class="pl-tip" :t="t.features.tip" />
    </section>

    <section id="s-where" class="pl-section">
      <h2 class="pl-h2">{{ t.where.h }}</h2>
      <PipelineTables kind="surfaces" />
    </section>
  </div>
</template>
