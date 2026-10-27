<script setup>
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Card from '../Card.vue'
import Button from '../ui/Button.vue'
import Select from '../ui/Select.vue'

const props = defineProps({
  repo: { type: String, required: true },
  data: { type: Object, default: null },
  busy: { type: Boolean, default: false },
  compact: { type: Boolean, default: false },
})

const emit = defineEmits(['created', 'error'])
const { t } = useI18n()

const open = ref(false)
const creating = ref(false)
const selectedProvider = ref('')
const selectedComplexity = ref('auto')
const selectedAgent = ref('')
const topicRequest = ref('')
const selectedTemplateSlugs = ref([])

const selectedProposalProvider = computed(() => props.data?.providers?.find((provider) => provider.id === selectedProvider.value) || null)
const selectedProviderAgents = computed(() => selectedProposalProvider.value?.agents || [])
const availableTemplates = computed(() => {
  const provider = selectedProvider.value
  const templates = props.data?.prompt_templates || []
  return templates.filter((t) => {
    const applies = t.applies_to || []
    return applies.length === 0 || applies.includes(provider)
  })
})
const providerOptions = computed(() => (props.data?.providers || []).map((p) => ({
  value: p.id,
  label: (p.network && !p.configured) || (p.id === 'external-agent' && !p.configured) ? t('guidance.proposal_create_card.not_configured', { label: p.label }) : p.label,
})))
const createDisabled = computed(() => (
  props.busy || creating.value
  || ((selectedProposalProvider.value?.network || selectedProposalProvider.value?.id === 'external-agent') && !selectedProposalProvider.value?.configured)
))

function selectDefaultProvider() {
  if (!props.data?.providers?.some((provider) => provider.id === selectedProvider.value) && props.data?.providers?.length) {
    selectedProvider.value = props.data.providers.find((provider) => provider.id === 'langchain' && provider.configured)?.id || props.data.providers[0].id
  }
}

function syncAgentForProvider() {
  if (selectedProposalProvider.value?.id === 'external-agent') {
    if (!selectedProviderAgents.value.includes(selectedAgent.value)) {
      selectedAgent.value = selectedProviderAgents.value[0] || ''
    }
  } else {
    selectedAgent.value = ''
  }
}

function toggleTemplate(slug) {
  const set = new Set(selectedTemplateSlugs.value)
  if (set.has(slug)) set.delete(slug)
  else set.add(slug)
  selectedTemplateSlugs.value = Array.from(set)
}

async function createProposal() {
  emit('error', '')
  if (selectedProposalProvider.value?.network && !selectedProposalProvider.value?.configured) {
    emit('error', t('guidance.proposal_create_card.err_not_configured', { label: selectedProposalProvider.value.label }))
    return
  }
  creating.value = true
  emit('busy', true)
  try {
    const result = await api.post(`/repos/${props.repo}/topics/proposals`, {
      scope: 'all',
      provider: selectedProvider.value,
      complexity: selectedComplexity.value,
      agent: selectedProposalProvider.value?.id === 'external-agent' ? selectedAgent.value : undefined,
      topic_request: topicRequest.value.trim(),
      prompt_template_ids: selectedTemplateSlugs.value,
    })
    if (!result.ok) {
      emit('error', result.msg || result.error || t('guidance.proposal_create_card.err_failed'))
      return
    }
    emit('created', result.proposal.id)
  } catch (err) {
    emit('error', err.message || String(err))
  } finally {
    creating.value = false
    emit('busy', false)
  }
}

watch(() => props.data, () => {
  selectDefaultProvider()
  syncAgentForProvider()
}, { immediate: true })

watch(selectedProvider, () => {
  syncAgentForProvider()
  selectedTemplateSlugs.value = []
})
</script>

<template>
  <Button
    v-if="compact && !open"
    variant="secondary"
    class="w-full min-h-11 justify-between"
    @click="open = true"
  >
    <span>{{ t('guidance.proposal_create_card.generate_prompt') }}</span>
    <span class="text-xs text-fg-faint font-normal">{{ selectedProposalProvider?.label || '' }}</span>
  </Button>
  <Card v-else>
    <div class="topics-proposal-controls">
      <Select
        v-model="selectedProvider"
        :aria-label="t('guidance.proposal_create_card.provider_aria')"
        block
        class="topics-input"
        :options="providerOptions"
      />
      <Select
        v-model="selectedComplexity"
        :aria-label="t('guidance.proposal_create_card.complexity_aria')"
        block
        class="topics-input"
        :options="['auto', 'simple', 'standard', 'complex'].map((value) => ({ value, label: t(`guidance.proposal_create_card.complexity.${value}`) }))"
      />
      <Select
        v-if="selectedProposalProvider?.id === 'external-agent'"
        v-model="selectedAgent"
        :aria-label="t('guidance.proposal_create_card.agent_aria')"
        block
        class="topics-input"
        :options="selectedProviderAgents"
      />
      <input
        v-model="topicRequest"
        type="text"
        :aria-label="t('guidance.proposal_create_card.focus_aria')"
        class="topics-input topics-input-grow focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
        :placeholder="t('guidance.proposal_create_card.focus_placeholder')"
      >
      <Button
        variant="primary"
        :disabled="createDisabled"
        @click="createProposal"
      >
        {{ creating ? t('guidance.proposal_create_card.working') : t('guidance.proposal_create_card.generate') }}
      </Button>
      <Button
        v-if="compact"
        variant="ghost"
        size="sm"
        class="min-h-9"
        @click="open = false"
      >
        {{ t('guidance.proposal_create_card.hide') }}
      </Button>
    </div>
    <div v-if="availableTemplates.length" class="topics-template-chips">
      <span class="topics-template-chips-label">{{ t('guidance.proposal_create_card.templates_label') }}</span>
      <Button
        v-for="template in availableTemplates"
        :key="template.slug"
        variant="ghost"
        size="sm"
        class="topics-template-chip"
        :class="{ 'topics-template-chip-active': selectedTemplateSlugs.includes(template.slug) }"
        :title="template.description || template.label"
        @click="toggleTemplate(template.slug)"
      >
        {{ template.label }}
      </Button>
      <router-link to="/prompt-templates" class="topics-template-chips-manage">{{ t('guidance.proposal_create_card.manage') }}</router-link>
    </div>
  </Card>
</template>
