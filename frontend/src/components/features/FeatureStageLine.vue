<script setup>
// The workbench's head: where the feature stands, what it is called, and the
// lifecycle verbs.
//
// Ship (or Reopen, once shipped) is the one verb in plain sight; the rarer
// ones — pulling a tracked feature's stage back from its issue, and taking the
// feature down — wait behind `⋯`. Every one of them is the controller's write,
// confirmed there (R6).
//
// Blocking defects are not a second banner here: Ship says so in its title,
// and the ship confirm lists them, because that is the moment they matter.
//
// A failed refresh leaves the stage and its timestamp untouched and says so
// next to them, inline — nothing was persisted, so it must not look like
// state.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import DropdownMenu from '../ui/DropdownMenu.vue'
import Icon from '../ui/Icon.vue'
import FeatureProjectPicker from './FeatureProjectPicker.vue'
import FeatureStageRow from './FeatureStageRow.vue'
import FeatureTitle from './FeatureTitle.vue'
import { asOf } from '../../utils/ledgerFormat'
import { useLedger } from './ledgerContext.js'

const {
  ledger, canWrite, offers, busyAction, refreshing, refreshFailed, writeFailed,
  setLedger, refreshStage, ship, reopen, abandon,
} = useLedger()
const { t } = useI18n()

const l = computed(() => ledger.value)
const busy = computed(() => Boolean(busyAction.value))
const failed = computed(() => refreshFailed.value || l.value.sync_error || '')
const synced = computed(() => asOf(l.value.synced_at))
const canRefresh = computed(() => canWrite.value && !l.value.stage_live)

const openDefects = computed(() => l.value.ship_check?.open_defects || [])
const shipTitle = computed(() => (openDefects.value.length
  ? t('pipeline.feature_ledger_view.workbench.ship_blocked', { n: openDefects.value.length })
  : undefined))

const menu = computed(() => [
  ...(canRefresh.value ? [{
    label: refreshing.value
      ? t('misc.feature_stage_line.refreshing')
      : t('pipeline.feature_ledger_view.workbench.refresh_from', { ref: l.value.external_ref || l.value.origin }),
    disabled: refreshing.value, testid: 'refresh-stage', onSelect: refreshStage,
  }] : []),
  ...(offers('abandon') ? [{
    label: busyAction.value === 'abandon'
      ? t('misc.feature_stage_line.abandoning')
      : t('pipeline.feature_ledger_view.workbench.abandon'),
    danger: true, disabled: busy.value, testid: 'abandon-feature', onSelect: abandon,
  }] : []),
])
</script>

<template>
  <header class="wbh" data-testid="workbench-head">
    <div class="wbh-main">
      <FeatureStageRow
        :feature-id="l.id" :stage="l.stage"
        :external-ref="l.external_ref" :external-url="l.external_url"
        :live="l.stage_live" :synced-at="l.synced_at" :refreshing="refreshing"
      >
        <template #project>
          <FeatureProjectPicker
            :feature-id="l.id"
            :project-id="l.project_id"
            :project-name="l.project_name"
            :can-write="canWrite"
            @saved="setLedger"
          />
        </template>
      </FeatureStageRow>
      <FeatureTitle
        class="wbh-title"
        :feature-id="l.id" :title="l.title" :editable="canWrite && l.stage_live"
        @saved="setLedger"
      />
    </div>

    <div v-if="offers('ship') || offers('reopen') || menu.length" class="wbh-verbs">
      <!-- The done-claim, and the only control that writes it. A run settling
           says *this session finished*, never *this shipped*. -->
      <Button
        v-if="offers('ship')"
        variant="primary" size="sm"
        data-testid="ship-feature"
        :disabled="busy"
        :title="shipTitle"
        :aria-label="t('misc.feature_stage_line.ship_aria', { title: l.title })"
        @click="ship"
      >
        <Icon name="check" :size="12" />
        {{ busyAction === 'ship' ? t('misc.feature_stage_line.shipping') : t('misc.feature_stage_line.ship') }}
      </Button>
      <Button
        v-if="offers('reopen')"
        variant="secondary" size="sm"
        data-testid="reopen-feature"
        :disabled="busy"
        :aria-label="t('misc.feature_stage_line.reopen_aria', { title: l.title })"
        @click="reopen"
      >
        <Icon name="refresh-cw" :size="12" />
        {{ busyAction === 'reopen' ? t('misc.feature_stage_line.reopening') : t('misc.feature_stage_line.reopen') }}
      </Button>
      <DropdownMenu v-if="menu.length" :items="menu" :head="l.title">
        <template #trigger>
          <Button
            variant="secondary" size="sm" data-testid="feature-more"
            :aria-label="t('pipeline.feature_ledger_view.workbench.more_aria', { title: l.title })"
          >
            <Icon name="more-horizontal" :size="14" />
          </Button>
        </template>
      </DropdownMenu>
    </div>

    <!-- Inline, never a toast: the refusal is read beside the verb that drew
         it, and the stage it did not change. -->
    <p v-if="writeFailed" class="wbh-fail" role="alert" data-testid="feature-write-failed">{{ writeFailed }}</p>
    <p v-if="failed" class="wbh-note" role="status" data-testid="stage-refresh-failed">
      <Icon name="alert-triangle" :size="12" />
      <span>
        {{ synced ? t('misc.feature_stage_line.failed_as_of', { error: failed, time: synced })
          : t('misc.feature_stage_line.failed', { error: failed }) }}
      </span>
    </p>
  </header>
</template>

<style scoped>
.wbh {
    display: flex; flex-wrap: wrap; align-items: flex-end; gap: 0.5rem 1rem;
    padding-bottom: 0.85rem; border-bottom: 1px solid var(--color-border);
}
.wbh-main { flex: 1 1 18rem; min-width: 0; display: flex; flex-direction: column; gap: 0.35rem; }
.wbh-title {
    font-family: var(--font-display); font-size: 30px; line-height: 1.1;
    font-weight: 400; color: var(--color-fg); min-width: 0;
}
/* The kicker over the title: one mono, uppercase line, the stage leading in
   the accent ink rather than as a pill. */
.wbh :deep(.fsr) {
    font-family: var(--font-mono); font-size: 11.5px; font-weight: 500;
    letter-spacing: 0.08em; text-transform: uppercase; color: var(--color-fg-muted);
}
.wbh :deep(.fsr > :first-child) {
    background: none; box-shadow: none; border: 0; padding: 0;
    font: inherit; font-weight: 600; color: var(--color-blue-700);
}
.wbh :deep(.fsr .fsr-meta), .wbh :deep(.fsr .fsr-id), .wbh :deep(.fsr .fsr-ref) {
    font: inherit; color: inherit;
}
/* The project picker sits in the kicker as a word with a caret, not a field. */
.wbh :deep(.fpp-select) {
    border: 0; background: transparent; box-shadow: none; min-height: 0; height: auto;
    font: inherit; text-transform: none; letter-spacing: 0; color: var(--color-fg);
}
.wbh :deep(.fpp-select .p-select-label) { padding: 0 0.15rem 0 0; font: inherit; color: inherit; }
.wbh :deep(.fpp-select .p-select-dropdown) { width: auto; color: var(--color-fg-subtle); }
.wbh-verbs { flex: none; display: flex; align-items: center; gap: 0.4rem; margin-left: auto; }
.wbh-fail, .wbh-note { flex: 1 1 100%; }
.wbh-fail {
    border-radius: 0.5rem; background: var(--color-red-50); color: var(--color-red-700);
    padding: 0.4rem 0.6rem; font-size: 0.8125rem;
}
.wbh-note {
    display: flex; align-items: flex-start; gap: 0.4rem;
    border-radius: 0.5rem; background: var(--color-amber-50);
    color: var(--color-amber-800); padding: 0.4rem 0.6rem; font-size: 11.5px;
}
</style>
