<script setup>
// Choose the defect to KEEP when this one is a duplicate, and see it first.
//
// Open defects of the same feature lead, because a duplicate is most often
// reported against the feature that caused it; the search below them asks
// the server (`GET /api/defects?q=`) so a keeper on another page is reachable.
// The confirm names both ids, because merging deletes the duplicate.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Input from '../ui/Input.vue'
import DefectImages from './DefectImages.vue'
import { defectRef } from '../../utils/pipelineFormat'

const props = defineProps({
  defect: { type: Object, required: true },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['confirm', 'cancel'])
const { t } = useI18n()

const SIZE = 8
const query = ref('')
const sameFeature = ref([])
const found = ref([])
const foundTotal = ref(0)
const foundQ = ref('')
const keeper = ref(null)
const error = ref('')
const search = ref(null)
let issued = 0

const others = rows => rows.filter(r => r.id !== props.defect.id)
// The server's `q` is a case-insensitive substring of the symptom.
const matches = (row, q) => !q || (row.symptom || '').toLowerCase().includes(q.toLowerCase())

async function read(params) {
  const body = await api.get(`/defects?${new URLSearchParams({
    status: 'open', sort: 'opened:desc', size: String(SIZE), ...params })}`)
  return body
}

async function lookup() {
  const mine = ++issued
  error.value = ''
  const q = query.value.trim()
  try {
    const body = await read(q ? { q } : {})
    if (mine !== issued) return
    const shown = new Set(sameFeature.value.map(r => r.id))
    found.value = others(body.items || []).filter(r => !shown.has(r.id))
    foundTotal.value = body.pagination?.total ?? found.value.length
    foundQ.value = q
  } catch (e) {
    if (mine === issued) error.value = e?.message || String(e)
  }
}

onMounted(async () => {
  if (props.defect.feature_id) {
    try {
      const body = await read({ feature_id: String(props.defect.feature_id) })
      sameFeature.value = others(body.items || [])
    } catch (e) {
      error.value = e?.message || String(e)
    }
  }
  await lookup()
  search.value?.focus()
})

// The server total counts every match, including this defect and the
// same-feature rows already listed above; neither is "more".
const more = computed(() => {
  const q = foundQ.value
  const self = props.defect.status === 'open' && matches(props.defect, q) ? 1 : 0
  return foundTotal.value - found.value.length - self
    - sameFeature.value.filter(r => matches(r, q)).length
})

const groups = computed(() => [
  { key: 'same', label: t('misc.defect_merge_picker.same_feature'), rows: sameFeature.value },
  { key: 'found', label: query.value.trim() ? t('misc.defect_merge_picker.matches') : t('misc.defect_merge_picker.other_open'),
    rows: found.value },
].filter(g => g.rows.length))

function onEscape() {
  if (keeper.value) keeper.value = null
  else emit('cancel')
}
</script>

<template>
  <div class="mp" data-testid="merge-picker">
    <template v-if="!keeper">
      <i18n-t keypath="misc.defect_merge_picker.explain" tag="p" class="mp-note" scope="global"
              data-testid="merge-explain">
        <template #id>{{ defect.id }}</template>
        <template #link><b>{{ t('misc.defect_actions.verb.link_task') }}</b></template>
      </i18n-t>
      <label class="sr-only" :for="`mp-${defect.id}`">{{ t('misc.defect_merge_picker.search_label') }}</label>
      <Input
        :id="`mp-${defect.id}`"
        ref="search"
        v-model="query"
        type="text"
        :placeholder="t('misc.defect_merge_picker.search_placeholder')"
        :disabled="busy"
        data-testid="merge-search"
        @input="lookup"
        @keydown.esc.stop.prevent="onEscape"
      />
      <p v-if="error" class="mp-note mp-note--error" role="alert">{{ error }}</p>
      <p v-else-if="!groups.length" class="mp-note">{{ t('misc.defect_merge_picker.none') }}</p>
      <div v-for="g in groups" :key="g.key" class="mp-group">
        <p class="mp-label">{{ g.label }}</p>
        <ul class="mp-list">
          <li v-for="row in g.rows" :key="row.id">
            <Button
              variant="ghost" size="sm" class="mp-option"
              :data-testid="`merge-option-${row.id}`"
              @click="keeper = row"
            ><b>{{ defectRef(row.id) }}</b> <span>{{ row.symptom }}</span></Button>
          </li>
        </ul>
      </div>
      <p v-if="more > 0" class="mp-note" data-testid="merge-more">
        {{ t('misc.defect_merge_picker.more', { n: more }) }}
      </p>
      <Button variant="ghost" size="sm" class="mp-cancel" @click="emit('cancel')">{{ t('common.actions.cancel') }}</Button>
    </template>

    <div v-else class="mp-preview" data-testid="merge-preview">
      <p class="mp-label">{{ t('misc.defect_merge_picker.keep', { ref: defectRef(keeper.id) }) }}<template v-if="keeper.feature_title"> · {{ keeper.feature_title }}</template></p>
      <p class="mp-symptom">{{ keeper.symptom }}</p>
      <p v-if="keeper.suspect_paths?.length" class="mp-paths">{{ keeper.suspect_paths.join(' · ') }}</p>
      <DefectImages v-if="keeper.attachments?.length" :defect="keeper" />
      <p class="mp-note">
        {{ t('misc.defect_merge_picker.consequence', { id: defect.id, keeper: keeper.id }) }}
      </p>
      <div class="mp-actions">
        <Button
          variant="danger" size="sm" :disabled="busy"
          data-testid="merge-confirm"
          @click="emit('confirm', keeper.id)"
        >{{ t('misc.defect_merge_picker.confirm', { id: defect.id, keeper: keeper.id }) }}</Button>
        <Button variant="ghost" size="sm" :disabled="busy" data-testid="merge-back"
                @click="keeper = null">{{ t('common.actions.back') }}</Button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.mp { display: flex; flex-direction: column; gap: 0.4rem; flex-basis: 100%; min-width: 0; max-width: 44rem; }
.mp-group { display: flex; flex-direction: column; gap: 0.15rem; }
.mp-label {
    font-size: 10.5px; letter-spacing: 0.06em; text-transform: uppercase;
    color: var(--color-fg-faint);
}
.mp-list { display: flex; flex-direction: column; }
.mp-list .mp-option {
    display: flex; justify-content: flex-start; gap: 0.4rem; width: 100%;
    height: auto; min-height: 28px; padding: 0.25rem 0.4rem; text-align: left;
    font-weight: 400; white-space: normal;
}
.mp-option b { font-family: var(--font-mono, monospace); flex-shrink: 0; }
.mp-option span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.mp .mp-cancel { align-self: flex-start; }
.mp-preview {
    display: flex; flex-direction: column; gap: 0.35rem;
    border: 1px solid var(--color-border); border-radius: var(--radius-lg);
    background: var(--color-surface-2); padding: 0.5rem 0.65rem;
}
.mp-symptom { font-size: 13px; line-height: 1.5; color: var(--color-fg); overflow-wrap: anywhere; }
.mp-paths { font-family: var(--font-mono, monospace); font-size: 11px; color: var(--color-fg-muted); overflow-wrap: anywhere; }
.mp-note { font-size: 11.5px; color: var(--color-fg-muted); }
.mp-note--error { color: var(--color-danger); }
.mp-actions { display: flex; flex-wrap: wrap; gap: 0.4rem; }
</style>
