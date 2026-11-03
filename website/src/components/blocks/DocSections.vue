<script setup>
import DocBlock from './DocBlock.vue'
import { sectionNumber, useDocSections } from '../docs/sections.js'

// sections: [title, DocBlock[], id?][] — the prototype's CONTENT[<id>] shape.
// A translated title cannot be slugged into the English anchor, so non-English
// sections carry the English section's anchor as an explicit id.
const props = defineProps({
  sections: { type: Array, required: true },
})

function anchor([title, , id]) {
  return id ?? `s-${title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}`
}

useDocSections(() => props.sections.map((section) => ({ id: anchor(section), label: section[0] })))
</script>

<template>
  <div class="doc-sections">
    <section v-for="(section, i) in sections" :id="anchor(section)" :key="anchor(section)" class="doc-section">
      <h2 class="doc-section-title"><span class="doc-section-n">{{ sectionNumber(i) }}</span>{{ section[0] }}</h2>
      <DocBlock v-for="(block, bi) in section[1]" :key="bi" :block="block" />
    </section>
  </div>
</template>
