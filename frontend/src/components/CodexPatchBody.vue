<script setup>
defineProps({ patch: { type: Object, required: true } })
const diffLines = text => text.split(/(?<=\n)/)
</script>

<template>
  <div class="code-surface rounded-b-lg bg-slate-900 text-xs text-slate-200">
    <pre v-for="diagnostic in patch.diagnostics" :key="diagnostic" class="max-h-64 overflow-auto whitespace-pre-wrap break-words px-3 py-2">{{ diagnostic }}</pre>
    <section v-for="(file, index) in patch.files" :key="index" class="border-t border-slate-700">
      <div class="flex flex-wrap gap-x-2 px-3 py-2">
        <span class="text-orange-300">{{ file.op }}</span>
        <span class="break-all font-mono">{{ file.path }}<template v-if="file.to"> → {{ file.to }}</template></span>
      </div>
      <pre v-if="file.diff"
        class="max-h-96 overflow-auto px-3 pb-2 font-mono"><span
          v-for="(line, n) in diffLines(file.diff)" :key="n"
          :class="{ 'text-emerald-300': line.startsWith('+'), 'text-red-300': line.startsWith('-') }"
        >{{ line }}</span></pre>
      <p v-else-if="!patch.aggregateDiff" class="px-3 pb-2 text-slate-300">{{ patch.unavailable }}</p>
    </section>
    <pre v-if="patch.aggregateDiff" class="max-h-96 overflow-auto px-3 pb-2 font-mono">{{ patch.aggregateDiff }}</pre>
    <p v-else-if="!patch.files.length" class="px-3 py-2">{{ patch.unavailable }}</p>
  </div>
</template>
