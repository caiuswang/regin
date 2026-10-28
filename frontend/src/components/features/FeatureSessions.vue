<script setup>
// The sessions declared against this feature: the evidence the cost and
// work-time facts are summing, with the controls that add and withdraw it.
//
// The gaps beside the rows are the same ones the cost fact is qualified by,
// drawn at the size of what they are missing once they outnumber the rows.
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Card from '../Card.vue'
import Icon from '../ui/Icon.vue'
import FeatureEvidence from './FeatureEvidence.vue'
import { useLedger } from './ledgerContext.js'

const { ledger, canWrite, canOpenTrace, undeclareFailed, undeclare, declare } = useLedger()
const { t } = useI18n()
</script>

<template>
  <Card data-testid="feature-sessions">
    <div class="fse-head">
      <div>
        <h2 class="card-header fse-title">{{ t('pipeline.feature_ledger_view.sessions.title') }}</h2>
        <p class="fse-sub">{{ t('pipeline.feature_ledger_view.sessions.sub') }}</p>
      </div>
      <Button
        v-if="canWrite"
        variant="secondary"
        size="sm"
        class="fse-declare"
        data-testid="feature-declare-session"
        :aria-label="t('pipeline.feature_ledger_view.sessions.declare')"
        @click="declare"
      >
        <Icon name="plus" :size="12" /> {{ t('pipeline.feature_ledger_view.sessions.declare') }}
      </Button>
    </div>
    <p
      v-if="undeclareFailed"
      class="fse-fail"
      role="alert"
      data-testid="undeclare-refusal"
    >{{ undeclareFailed }}</p>
    <FeatureEvidence
      :rows="ledger.sessions.rows"
      :gaps="ledger.sessions.gaps"
      :can-open-trace="canOpenTrace"
      :can-undeclare="canWrite"
      @undeclare="undeclare"
    />
  </Card>
</template>

<style scoped>
.fse-head {
    display: flex; align-items: flex-start; justify-content: space-between; gap: 0.75rem;
    margin-bottom: 0.5rem;
}
.fse-title { margin-bottom: 0; }
.fse-sub { font-size: 11.5px; color: var(--color-fg-subtle); }
.fse-declare { margin-left: auto; }
.fse-fail {
    margin-bottom: 0.5rem; border-radius: 0.5rem; background: var(--color-red-50);
    color: var(--color-red-700); padding: 0.4rem 0.6rem; font-size: 0.8125rem;
}
</style>
