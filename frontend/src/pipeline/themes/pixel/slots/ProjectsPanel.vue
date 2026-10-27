<script setup>
// Projects as save slots (Overview): the same active rows, attention
// sort and links as the classic panel, drawn as one card per project.
import { useI18n } from 'vue-i18n'
import Button from '../../../../components/ui/Button.vue'
import ProjectsFirstRun from '../../../../components/projects/ProjectsFirstRun.vue'
import PixelSprite from '../PixelSprite.vue'
import { fmtAgo } from '../../../../utils/time.js'

defineProps({
  panel: { type: Object, required: true },
  compact: { type: Boolean, default: false },
})
const emit = defineEmits(['pick', 'all', 'added'])

const { t } = useI18n()

const to = (path, id, extra = {}) => ({ path, query: { project: String(id), ...extra } })
const openDefects = n => t('pipeline.pixel_projects_panel.open_defects', { n }, n)

function seen(row) {
  const none = t('pipeline.pixel_projects_panel.no_activity')
  return row.last_activity ? fmtAgo(row.last_activity, { style: 'narrow' }) || none : none
}
</script>

<template>
  <section
    class="pl-panel px-pj"
    :class="{ 'px-pj--compact': compact }"
    data-pl-part="panel"
    data-testid="projects-panel"
    aria-labelledby="pj-title"
  >
    <header class="pl-panel__head" data-pl-part="panel-head">
      <h2 id="pj-title" class="pl-panel__title" data-pl-part="panel-title">{{ t('pipeline.pixel_projects_panel.title') }}</h2>
      <span class="pl-panel__sub" data-pl-part="panel-meta" data-testid="projects-counts">{{ t('pipeline.pixel_projects_panel.counts', { active: panel.active, quiet: panel.quiet }) }}</span>
      <Button
        variant="link"
        size="sm"
        class="px-pj__all"
        data-pl-part="panel-link"
        data-testid="projects-all"
        @click="emit('all')"
      >{{ t('pipeline.pixel_projects_panel.all_link', { n: panel.total }) }}</Button>
    </header>
    <ProjectsFirstRun v-if="!panel.total" @added="emit('added', $event)" />
    <p v-else-if="!panel.rows.length" class="pl-panel__empty" data-pl-part="panel-empty" data-testid="projects-empty">
      {{ t('pipeline.pixel_projects_panel.all_quiet', { n: panel.total }) }}
    </p>
    <ul v-else class="px-pj__slots">
      <li
        v-for="row in panel.rows"
        :key="row.id"
        class="px-slot"
        data-pl-part="card"
        :data-testid="`projects-row-${row.id}`"
      >
        <div class="px-slot__head">
          <span>{{ seen(row) }}</span>
        </div>
        <Button
          variant="ghost"
          class="px-slot__pick"
          :data-testid="`projects-pick-${row.id}`"
          @click="emit('pick', String(row.id))"
        >
          <PixelSprite name="bot" :scale="2" />
          <span class="px-slot__name">{{ row.name }}</span>
        </Button>
        <p class="px-slot__figs">
          <router-link
            class="px-slot__link" :to="to('/features', row.id)"
            :data-testid="`projects-features-${row.id}`"
          >⚑ {{ t('pipeline.pixel_projects_panel.shipped', { shipped: row.stage_bar?.shipped || 0, total: row.features }) }}</router-link>
          ·
          <router-link
            class="px-slot__link" :to="to('/tasks', row.id)"
            :data-testid="`projects-tasks-${row.id}`"
          >◎ {{ t('pipeline.pixel_projects_panel.tasks', { n: row.open_tasks }) }}</router-link>
        </p>
        <p class="px-slot__attention" :class="{ 'is-clear': !row.escaped && !row.open_defects }">
          <PixelSprite v-if="row.escaped || row.open_defects" name="bug" />
          <span :data-testid="`projects-attention-${row.id}`"><router-link
            v-if="row.escaped" class="px-slot__link" :to="to('/features', row.id, { stage: 'escaped' })"
            :data-testid="`projects-escaped-${row.id}`"
          >{{ t('pipeline.pixel_projects_panel.escaped', { n: row.escaped }) }}</router-link><template v-if="row.escaped && row.open_defects"> · </template><router-link
            v-if="row.open_defects" class="px-slot__link" :to="to('/defects', row.id, { status: 'open' })"
            :data-testid="`projects-defects-${row.id}`"
          >{{ openDefects(row.open_defects) }}</router-link><template v-if="!row.escaped && !row.open_defects">{{ t('pipeline.pixel_projects_panel.all_clear') }}</template></span>
        </p>
      </li>
    </ul>
    <div v-if="panel.no_project" class="px-pj__slots">
      <div class="px-slot" data-pl-part="card" data-testid="projects-row-none">
        <div class="px-slot__head"><span>{{ t('pipeline.pixel_projects_panel.filed_nowhere') }}</span></div>
        <Button variant="ghost" class="px-slot__pick" data-testid="projects-pick-none" @click="emit('pick', panel.no_project.scope)">
          <PixelSprite name="tray" :scale="2" />
          <span class="px-slot__name">{{ t('pipeline.pixel_projects_panel.no_project') }}</span>
        </Button>
        <p class="px-slot__figs">
          <router-link
            class="px-slot__link" :to="to('/tasks', panel.no_project.scope)"
            data-testid="projects-tasks-none"
          >◎ {{ t('pipeline.pixel_projects_panel.tasks', { n: panel.no_project.open_tasks }) }}</router-link>
        </p>
        <p class="px-slot__attention" :class="{ 'is-clear': !panel.no_project.open_defects }">
          <PixelSprite v-if="panel.no_project.open_defects" name="bug" />
          <router-link
            v-if="panel.no_project.open_defects" class="px-slot__link" :to="to('/defects', panel.no_project.scope, { status: 'open' })"
            data-testid="projects-defects-none"
          >{{ openDefects(panel.no_project.open_defects) }}</router-link>
          <template v-else>{{ t('pipeline.pixel_projects_panel.all_clear') }}</template>
        </p>
      </div>
    </div>
  </section>
</template>

<style scoped>
.px-pj .px-pj__all { margin-left: auto; height: auto; padding: 0; }
.px-pj__slots {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr)); gap: 0.75rem;
    padding: 0.9rem 1.1rem 1.1rem;
}
.px-slot {
    display: flex; flex-direction: column; min-width: 0;
    border: 1px solid var(--pl-frame); box-shadow: 2px 2px 0 var(--pl-drop); background: var(--pl-paper);
}
.px-slot__head, .px-slot__figs, .px-slot__attention {
    font-family: var(--pl-font); font-size: 10px; letter-spacing: 0.08em; text-transform: uppercase;
}
.px-slot__head {
    display: flex; justify-content: space-between; gap: 0.5rem;
    padding: 0.35rem 0.6rem; border-bottom: 1px solid var(--pl-frame); color: var(--pl-text);
}
.px-slot .px-slot__pick {
    justify-content: flex-start; gap: 0.6rem; min-width: 0; height: auto;
    padding: 0.6rem 0.6rem 0.2rem; border-radius: 0; text-align: left; color: var(--pl-text); background: none;
}
.px-slot__name { font-size: 14px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.px-slot__pick:hover .px-slot__name { text-decoration: underline; }
.px-slot__figs { padding: 0 0.6rem 0.55rem 3.15rem; color: var(--pl-muted); }
.px-slot__attention {
    display: flex; align-items: center; gap: 0.5rem; margin-top: auto;
    padding: 0.4rem 0.6rem; border-top: 1px dashed var(--pl-rule); color: var(--pl-warn);
}
.px-slot__attention.is-clear { color: var(--pl-muted); }
.px-slot__link { color: inherit; text-decoration: none; }
.px-slot__link:hover { text-decoration: underline; }

.px-pj--compact .px-pj__slots { grid-template-columns: minmax(0, 1fr); }
.px-pj--compact .px-slot .px-slot__pick { min-height: 44px; }
</style>
