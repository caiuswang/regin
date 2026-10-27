<script setup>
import { ref, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Icon from './ui/Icon.vue'
import { useFlash } from '../composables/useFlash'
import { useConfirm } from '../composables/useConfirm'

// Extracted from PatternsView: the tag filter / manage panel. Manage-mode
// state is local, so closing the panel (parent v-if) resets it. Tag list
// mutations are reported up so the parent's loaded list stays the owner.
const props = defineProps({
  tags: { type: Array, default: () => [] },
  tagFilter: { type: String, default: null },
})
const emit = defineEmits(['filter', 'deleted', 'renamed'])

const { t } = useI18n()
const { flash } = useFlash()
const { confirm } = useConfirm()
const route = useRoute()
const router = useRouter()

const manageMode = ref(false)
const unusedTags = ref([])
const renamingTag = ref(null)
const renameValue = ref('')

const groupedTags = computed(() => {
  const groups = {}
  for (const tag of props.tags) {
    const cat = tag.category || 'uncategorized'
    if (!groups[cat]) groups[cat] = []
    groups[cat].push(tag)
  }
  for (const list of Object.values(groups)) {
    list.sort((a, b) => (b.doc_count - a.doc_count) || a.name.localeCompare(b.name))
  }
  return Object.entries(groups).sort((a, b) => a[0].localeCompare(b[0]))
})

async function enterManageMode() {
  manageMode.value = true
  try {
    const all = await api.get('/tags')
    unusedTags.value = (all || []).filter((tag) => (tag.doc_count || 0) === 0)
  } catch (e) {
    flash(e?.message || t('guidance.patterns_view.tags_load_failed'), 'error')
  }
}

function exitManageMode() {
  manageMode.value = false
  unusedTags.value = []
  renamingTag.value = null
  renameValue.value = ''
}

async function deleteTag(name) {
  const ok = await confirm(t('guidance.patterns_view.delete_tag_title'), t('guidance.patterns_view.delete_tag_confirm', { name }), true)
  if (!ok) return
  const result = await api.post(`/tags/${encodeURIComponent(name)}/delete`)
  if (!result.ok) { flash(result.msg || t('guidance.patterns_view.delete_tag_failed'), 'error'); return }
  emit('deleted', name)
  unusedTags.value = unusedTags.value.filter((tag) => tag.name !== name)
  if (route.query.tag === name) router.replace({ query: {} })
  flash(result.msg || t('guidance.patterns_view.deleted_tag', { name }))
}

function startRename(name) {
  renamingTag.value = name
  renameValue.value = name
}

function cancelRename() {
  renamingTag.value = null
  renameValue.value = ''
}

async function commitRename() {
  const oldName = renamingTag.value
  const newName = renameValue.value.trim().toLowerCase()
  if (!oldName) return
  if (!newName || newName === oldName) { cancelRename(); return }
  const result = await api.post(`/tags/${encodeURIComponent(oldName)}/rename`, { name: newName })
  if (!result.ok || !result.new_name) {
    flash(result.msg || t('guidance.patterns_view.rename_failed'), 'error')
    return
  }
  emit('renamed', oldName, result.new_name)
  const ut = unusedTags.value.find((tag) => tag.name === oldName)
  if (ut) ut.name = result.new_name
  if (route.query.tag === oldName) {
    router.replace({ query: { ...route.query, tag: result.new_name } })
  }
  cancelRename()
  flash(result.msg || t('guidance.patterns_view.renamed_to', { name: result.new_name }))
}
</script>

<template>
  <div class="tag-panel mb-3" :class="{ 'is-manage': manageMode }">
    <div class="tag-panel-header">
      <span v-if="manageMode" class="tag-panel-title">{{ t('guidance.patterns_view.tag_panel_editing') }}</span>
      <span v-else class="tag-panel-title">{{ t('guidance.patterns_view.tag_panel_filter') }}</span>
      <button
        v-if="!manageMode"
        type="button"
        class="tag-panel-action inline-flex items-center gap-1 focus-visible:outline-2 focus-visible:outline-blue-500"
        @click="enterManageMode"
      ><span>{{ t('guidance.patterns_view.manage_tags') }}</span> <Icon name="arrow-up-right" :size="13" /></button>
      <button
        v-else
        type="button"
        class="tag-panel-action is-done focus-visible:outline-2 focus-visible:outline-blue-500"
        @click="exitManageMode"
      >{{ t('common.actions.done') }}</button>
    </div>

    <div v-if="!manageMode" class="filter-bar tag-panel-row">
      <span class="filter-chip" :class="{ active: !tagFilter }" @click="emit('filter', null)">{{ t('guidance.patterns_view.all') }}</span>
    </div>

    <template v-for="[cat, catTags] in groupedTags" :key="cat">
      <div class="tag-group-header">{{ cat }}</div>
      <div class="filter-bar tag-panel-row">
        <template v-for="tg in catTags" :key="tg.name">
          <span
            v-if="!manageMode"
            class="filter-chip"
            :class="{ active: tagFilter === tg.name }"
            @click="emit('filter', tg.name)"
          >
            {{ tg.name }} <span class="filter-chip-count">{{ tg.doc_count }}</span>
          </span>
          <span v-else-if="renamingTag === tg.name" class="filter-chip is-renaming">
            <input
              v-model="renameValue"
              type="text"
              class="rename-input"
              :aria-label="t('guidance.patterns_view.rename_aria', { name: tg.name })"
              autofocus
              @keyup.enter="commitRename"
              @keyup.esc="cancelRename"
              @blur="commitRename"
            />
          </span>
          <span
            v-else
            class="filter-chip is-editable"
            :title="t('guidance.patterns_view.rename_title', { name: tg.name })"
            @dblclick="startRename(tg.name)"
          >
            {{ tg.name }} <span class="filter-chip-count">{{ tg.doc_count }}</span>
            <button
              type="button"
              class="chip-delete focus-visible:outline-2 focus-visible:outline-blue-500"
              :aria-label="t('guidance.patterns_view.delete_tag_aria', { name: tg.name })"
              @click.stop="deleteTag(tg.name)"
            >&times;</button>
          </span>
        </template>
      </div>
    </template>

    <details v-if="manageMode && unusedTags.length" class="unused-block">
      <summary class="unused-summary focus-visible:outline-2 focus-visible:outline-blue-500">
        {{ t('guidance.patterns_view.unused_tags', { n: unusedTags.length }, unusedTags.length) }}
      </summary>
      <div class="filter-bar tag-panel-row mt-2">
        <button
          v-for="tg in unusedTags"
          :key="tg.name"
          type="button"
          class="filter-chip is-unused focus-visible:outline-2 focus-visible:outline-blue-500"
          :aria-label="t('guidance.patterns_view.delete_unused_aria', { name: tg.name })"
          @click="deleteTag(tg.name)"
        >
          {{ tg.name }} &times;
        </button>
      </div>
    </details>
  </div>
</template>

<style scoped>
.filter-chip-count {
    font-size: 0.625rem;
    color: inherit;
    opacity: 0.7;
    margin-left: 0.125rem;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}

/* Tag filter panel */
.tag-panel {
    border: 1px solid var(--color-slate-200);
    border-radius: 0.75rem;
    padding: 0.625rem 0.875rem 0.75rem;
    background: var(--color-white);
    transition: border-color 150ms, background-color 150ms;
}
.tag-panel.is-manage {
    border-color: var(--color-amber-500);
    box-shadow: 0 0 0 1px var(--color-amber-200) inset;
}
.tag-panel-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    margin-bottom: 0.25rem;
}
.tag-panel-title {
    font-size: 0.6875rem;
    font-weight: 500;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--color-slate-500);
}
.tag-panel.is-manage .tag-panel-title { color: var(--color-amber-800); }
.tag-panel-action {
    font-size: 0.75rem;
    color: var(--color-blue-800);
    background: transparent;
    border: 0;
    cursor: pointer;
    padding: 0.125rem 0.375rem;
    border-radius: 0.375rem;
}
.tag-panel-action:hover { text-decoration: underline; }
.tag-panel-action.is-done { color: var(--color-emerald-700); font-weight: 500; }

.tag-panel-row {
    padding: 0.25rem 0;
    margin: 0;
}

.tag-group-header {
    font-size: 0.75rem;
    font-weight: 600;
    color: var(--color-blue-800);
    margin: 0.5rem 0 0.125rem;
}
.tag-panel.is-manage .tag-group-header { color: var(--color-amber-800); }

.filter-chip.is-editable {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
    background: var(--color-white);
    border: 1px solid var(--color-amber-200);
    padding: 0.25rem 0.375rem 0.25rem 0.625rem;
    cursor: default;
}
.filter-chip.is-editable:hover { background: var(--color-amber-100); color: var(--color-slate-600); }

.chip-delete {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 1.125rem;
    height: 1.125rem;
    border-radius: 9999px;
    border: 0;
    background: transparent;
    color: var(--color-red-700);
    font-size: 0.875rem;
    line-height: 1;
    cursor: pointer;
    padding: 0;
}
.chip-delete:hover { background: var(--color-red-200); }

.filter-chip.is-renaming {
    padding: 0.125rem 0.375rem;
    background: var(--color-white);
    border: 1px solid var(--color-blue-500);
    cursor: text;
}
.rename-input {
    width: 10rem;
    border: 0;
    outline: none;
    font: inherit;
    font-size: 0.8125rem;
    color: var(--color-slate-900);
    background: transparent;
    padding: 0;
}

.filter-chip.is-unused {
    background: var(--color-red-200);
    color: var(--color-red-700);
    border: 0;
    font-weight: 500;
}
.filter-chip.is-unused:hover { background: var(--color-red-300); color: var(--color-red-900); }

.unused-block { margin-top: 0.75rem; }
.unused-summary {
    font-size: 0.75rem;
    color: var(--color-slate-500);
    cursor: pointer;
    list-style: none;
    padding: 0.25rem 0;
    border-radius: 0.25rem;
}
.unused-summary:hover { color: var(--color-slate-900); }
.unused-summary::marker, .unused-summary::-webkit-details-marker { display: none; }
</style>
