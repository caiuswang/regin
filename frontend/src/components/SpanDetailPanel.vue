<script setup>
// Span detail panel, extracted from SessionTraceView: the sticky sidebar Card
// that renders everything about the currently-selected span — meta grid,
// prompt / assistant-response / rule-check / workflow-run / AskUserQuestion /
// deny sections, and the generic attributes table.
//
// Reads only `selectedSpan` plus the rule-trigger info needed for the
// mark-as-noise control; all the per-section display helpers live here. The
// parent still owns trigger fetching (we emit `suppress-changed` to re-fetch).
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { fmtTokens, denyBadgeLabel, askModeLabel, askModeMark, askOptMark } from '../utils/traceFormatters.js'
import { plainText } from '../utils/plainText.js'
import { visibleAttributeKeys as resolveAttributeKeys, isSendToUserSpan, mcpCallFor } from '../utils/spanAttributes.js'
import { isAskSpan } from '../utils/liveRows.js'
import CollaborationBody from './CollaborationBody.vue'
import UserNoticeBody from './UserNoticeBody.vue'
import ReadImagePreview from './files/ReadImagePreview.vue'
import { isImageRead } from './files/source.js'
import Card from './Card.vue'
import McpCallDetail from './McpCallDetail.vue'
import MarkdownContent from './MarkdownContent.vue'
import SuppressButton from './triggers/SuppressButton.vue'
import Button from './ui/Button.vue'
import SpanDetailHeader from './SpanDetailHeader.vue'

const props = defineProps({
  selectedSpan: { type: Object, default: null },
  ruleTriggersByRuleId: { type: Object, default: () => ({}) },
  canSuppressRule: { type: Boolean, default: false },
  workflowRunsById: { type: Object, default: () => ({}) },
  sessionCwd: { type: String, default: '' },
  traceId: { type: String, default: '' },
  traceStart: { type: Number, default: 0 },
})

defineEmits(['suppress-changed', 'view-message'])
const { t } = useI18n()

const promptExpanded = ref(false)

// Identity + which attributes are still worth a generic table row now resolve
// through utils/spanAttributes.js, shared with the presentation reader: one
// resolver means the rail and the reader can never disagree about a span.
const isSendToUser = computed(() => isSendToUserSpan(props.selectedSpan))
const mcpCall = computed(() => mcpCallFor(props.selectedSpan))
const isCollaboration = computed(() => !!props.selectedSpan?.attributes?.collaboration_operation)
const visibleAttributeKeys = computed(() => resolveAttributeKeys(props.selectedSpan, isSendToUser.value ? ['user_message_title'] : [])
  .filter(key => !isCollaboration.value || !key.startsWith('collaboration_')))
const imageRead = computed(() => isImageRead(props.selectedSpan))

const selectedPromptText = computed(() => {
  if (props.selectedSpan?.name !== 'prompt') return ''
  return props.selectedSpan?.attributes?.text || ''
})

// The rail is a metadata surface: its prose box is an excerpt, so collapsed it
// shows plain text — a clipped prompt that opens on "## " reads as broken. The
// expanded state shows the prompt verbatim, marks and all.
const promptBoxText = computed(() => (
  promptExpanded.value || !selectedPromptNeedsExpand.value
    ? selectedPromptText.value
    : plainText(selectedPromptText.value)
))

const PROMPT_COLLAPSE_CHAR_THRESHOLD = 500
const PROMPT_COLLAPSE_LINE_THRESHOLD = 8
const selectedPromptNeedsExpand = computed(() => {
  const text = selectedPromptText.value
  return (
    text.length > PROMPT_COLLAPSE_CHAR_THRESHOLD
    || text.split('\n').length > PROMPT_COLLAPSE_LINE_THRESHOLD
  )
})

function ruleSeverityClass(sev) {
  if (sev === 'error') return 'text-red-700 bg-red-50 border-red-200'
  if (sev === 'warn') return 'text-amber-700 bg-amber-50 border-amber-200'
  return 'text-slate-600 bg-slate-50 border-slate-200'
}

function _answerFor(q) {
  if (!props.selectedSpan) return undefined
  const answers = props.selectedSpan.attributes?.answers || {}
  return answers[q?.question]
}
function optLabel(opt) {
  if (opt && typeof opt === 'object') return opt.label
  return opt
}
function optDescription(opt) {
  return opt && typeof opt === 'object' ? (opt.description || '') : ''
}
function isChosenOption(q, opt) {
  const ans = _answerFor(q)
  if (!ans) return false
  const label = optLabel(opt)
  if (q?.multiSelect && Array.isArray(ans)) return ans.includes(label)
  return ans === label
}
function freeTextAnswer(q) {
  const ans = _answerFor(q)
  if (!ans || typeof ans !== 'string') return ''
  const labels = (q?.options || []).map(optLabel)
  if (labels.includes(ans)) return ''
  return ans
}
function annotationNote(q) {
  if (!props.selectedSpan) return ''
  const ann = props.selectedSpan.attributes?.annotations || {}
  return ann[q?.question]?.notes || ''
}
</script>

<template>
  <Card v-if="selectedSpan">
    <SpanDetailHeader :span="selectedSpan" :trace-start="traceStart" class="mb-4" />
    <div
      v-if="selectedSpan.name === 'prompt' && selectedPromptText"
      class="mb-4"
    >
      <div class="flex items-center justify-between gap-3 mb-1.5">
        <div class="text-xs text-gray-400">{{ t('misc.span_detail_panel.prompt') }}</div>
        <div class="flex items-center gap-2">
          <span class="text-[10px] font-mono text-slate-500">
            {{ t('misc.span_detail_panel.chars', { n: selectedSpan.attributes.chars || selectedPromptText.length }) }}
          </span>
          <Button
            v-if="selectedPromptNeedsExpand"
            variant="link"
            size="sm"
            class="text-[11px]"
            @click="promptExpanded = !promptExpanded"
          >
            {{ promptExpanded ? t('misc.span_detail_panel.collapse') : t('misc.span_detail_panel.show_full_prompt') }}
          </Button>
        </div>
      </div>
      <div
        class="relative bg-slate-50 border border-slate-200 rounded px-3 py-2 text-sm text-slate-800 whitespace-pre-wrap break-words"
        :class="promptExpanded || !selectedPromptNeedsExpand ? 'max-h-[40rem] overflow-y-auto' : 'max-h-40 overflow-hidden'"
      >
        {{ promptBoxText }}
        <div
          v-if="selectedPromptNeedsExpand && !promptExpanded"
          class="pointer-events-none absolute inset-x-0 bottom-0 h-12 rounded-b bg-gradient-to-t from-slate-50 to-transparent"
        />
      </div>
    </div>
    <!-- Assistant response: render markdown above the attributes table. -->
    <div
      v-if="selectedSpan.name === 'assistant_response' && selectedSpan.attributes.text"
      class="mb-4"
    >
      <div class="flex items-center justify-between mb-1">
        <div class="text-xs text-gray-400">{{ t('misc.span_detail_panel.response') }}</div>
        <span
          v-if="selectedSpan.attributes.truncated"
          class="text-[10px] text-amber-700 bg-amber-50 border border-amber-200 px-1.5 py-0.5 rounded"
          :title="t('misc.span_detail_panel.truncated_title', { n: selectedSpan.attributes.response_chars })"
        >{{ t('misc.span_detail_panel.truncated') }}</span>
      </div>
      <div class="bg-gray-50 border border-gray-200 rounded px-3 py-2 max-h-96 overflow-y-auto text-sm">
        <MarkdownContent :markdown="selectedSpan.attributes.text" />
      </div>
    </div>
    <!-- Rule check: header chip + per-rule pass/fail list. -->
    <div
      v-if="selectedSpan.name === 'rule.check'"
      class="mb-4 space-y-2"
    >
      <div class="flex items-center gap-2 flex-wrap">
        <span class="text-xs text-gray-400">{{ t('misc.span_detail_panel.rule_check') }}</span>
        <span
          v-for="(tag, ti) in (selectedSpan.attributes.engine_tags || [])"
          :key="ti"
          class="text-[10px] font-mono text-slate-700 bg-slate-100 border border-slate-200 px-1.5 py-0.5 rounded"
          :title="t('misc.span_detail_panel.engine_title', { engine: tag.engine, language: tag.language })"
        >{{ tag.engine }}·{{ tag.language }}</span>
        <span
          v-if="selectedSpan.attributes.status === 'violation'"
          class="text-[10px] font-semibold text-red-700 bg-red-50 border border-red-200 px-1.5 py-0.5 rounded uppercase tracking-wider"
        >{{ t('misc.span_detail_panel.violations', { n: selectedSpan.attributes.violating_rule_count }, selectedSpan.attributes.violating_rule_count) }}</span>
        <span
          v-else-if="selectedSpan.attributes.status === 'no_applicable_rules'"
          class="text-[10px] font-semibold text-slate-500 bg-white border border-dashed border-slate-300 px-1.5 py-0.5 rounded uppercase tracking-wider"
          :title="t('misc.span_detail_panel.no_applicable_title')"
        >{{ t('misc.span_detail_panel.no_applicable') }}</span>
        <span
          v-else-if="selectedSpan.attributes.status === 'all_rules_out_of_scope'"
          class="text-[10px] font-semibold text-slate-500 bg-white border border-dashed border-slate-300 px-1.5 py-0.5 rounded uppercase tracking-wider"
          :title="t('misc.span_detail_panel.out_of_scope_title')"
        >{{ t('misc.span_detail_panel.out_of_scope') }}</span>
        <span
          v-else
          class="text-[10px] font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 rounded uppercase tracking-wider"
        >{{ t('misc.span_detail_panel.ok') }}</span>
        <span class="text-xs text-slate-500 font-mono">
          {{ t('misc.span_detail_panel.applicable_of', { applicable: selectedSpan.attributes.applicable_rule_count || 0, total: selectedSpan.attributes.total_rules || 0 }) }}
        </span>
      </div>
      <div
        v-if="selectedSpan.attributes.relative_path"
        class="text-xs font-mono text-slate-700 break-all"
      >{{ selectedSpan.attributes.relative_path }}</div>
      <ul
        v-if="(selectedSpan.attributes.applicable_rules || []).length"
        class="border border-slate-200 rounded-md divide-y divide-slate-100 bg-white"
      >
        <li
          v-for="rule in selectedSpan.attributes.applicable_rules"
          :key="rule.id"
          class="px-3 py-2 text-sm flex items-start gap-2"
          :class="[
            rule.violated ? 'bg-red-50/50' : '',
            ruleTriggersByRuleId[rule.id]?.suppressed ? 'opacity-60' : '',
          ]"
        >
          <span
            class="shrink-0 mt-0.5 w-4 text-center font-mono text-xs"
            :class="rule.violated ? 'text-red-600' : 'text-emerald-600'"
            :title="rule.violated ? t('misc.span_detail_panel.match_count_title', { n: rule.match_count }) : t('misc.span_detail_panel.no_matches')"
          >{{ rule.violated ? '✗' : '✓' }}</span>
          <span
            class="min-w-0 flex-1"
            :class="ruleTriggersByRuleId[rule.id]?.suppressed ? 'line-through decoration-slate-300' : ''"
          >
            <span class="flex items-center gap-1.5 flex-wrap">
              <span class="font-mono text-[12px] text-slate-800">{{ rule.id }}</span>
              <span
                v-if="rule.severity"
                class="text-[10px] uppercase tracking-wider px-1 rounded border"
                :class="ruleSeverityClass(rule.severity)"
              >{{ rule.severity }}</span>
              <span
                v-if="rule.violated && rule.match_count > 1"
                class="text-[10px] text-red-600 font-mono tabular-nums"
              >×{{ rule.match_count }}</span>
              <span
                v-if="ruleTriggersByRuleId[rule.id]?.suppression"
                class="text-[10px] text-slate-500 italic"
                :title="ruleTriggersByRuleId[rule.id]?.suppression?.reason || t('misc.span_detail_panel.no_reason_given')"
              >{{ t('misc.span_detail_panel.noise', { user: ruleTriggersByRuleId[rule.id]?.suppression?.suppressed_by_username }) }}</span>
            </span>
            <span
              v-if="rule.summary"
              class="block text-[12px] text-slate-600 mt-0.5"
            >{{ rule.summary }}</span>
            <span
              v-if="rule.guide"
              class="block text-[11px] font-mono text-blue-600 mt-0.5"
              :title="t('misc.span_detail_panel.guide_title', { path: `patterns/${rule.guide}.md` })"
            >{{ `patterns/${rule.guide}.md` }}</span>
          </span>
          <SuppressButton
            v-if="canSuppressRule && ruleTriggersByRuleId[rule.id]"
            class="shrink-0 ml-1"
            :trigger-id="ruleTriggersByRuleId[rule.id].id"
            :suppressed="ruleTriggersByRuleId[rule.id].suppressed"
            :enabled="!!rule.violated"
            @changed="$emit('suppress-changed')"
          />
        </li>
      </ul>
    </div>

    <!-- Dynamic-workflow launch: jump to the captured run this Workflow call started. -->
    <div
      v-if="selectedSpan.name === 'tool.Workflow' && selectedSpan.attributes?.workflow_run_id"
      class="mb-4"
    >
      <div
        v-if="workflowRunsById[selectedSpan.attributes.workflow_run_id]"
        class="flex flex-wrap items-center gap-1.5 mb-2 text-[11px]"
      >
        <span
          v-if="workflowRunsById[selectedSpan.attributes.workflow_run_id].status"
          class="px-1.5 py-0.5 rounded border font-medium"
          :class="workflowRunsById[selectedSpan.attributes.workflow_run_id].status === 'running'
            ? 'bg-amber-50 border-amber-200 text-amber-700'
            : 'bg-emerald-50 border-emerald-200 text-emerald-700'"
        >{{ workflowRunsById[selectedSpan.attributes.workflow_run_id].status }}</span>
        <span class="px-1.5 py-0.5 rounded border border-slate-200 bg-slate-50 text-slate-600 font-mono">{{ t('misc.span_detail_panel.agents', { n: workflowRunsById[selectedSpan.attributes.workflow_run_id].agent_count }, workflowRunsById[selectedSpan.attributes.workflow_run_id].agent_count) }}</span>
        <span v-if="workflowRunsById[selectedSpan.attributes.workflow_run_id].phase_count" class="px-1.5 py-0.5 rounded border border-slate-200 bg-slate-50 text-slate-600 font-mono">{{ t('misc.span_detail_panel.phases', { n: workflowRunsById[selectedSpan.attributes.workflow_run_id].phase_count }, workflowRunsById[selectedSpan.attributes.workflow_run_id].phase_count) }}</span>
        <span v-if="workflowRunsById[selectedSpan.attributes.workflow_run_id].tokens" class="px-1.5 py-0.5 rounded border border-slate-200 bg-slate-50 text-slate-600 font-mono">{{ t('misc.span_detail_panel.tokens', { tokens: fmtTokens(workflowRunsById[selectedSpan.attributes.workflow_run_id].tokens) }) }}</span>
      </div>
      <router-link
        :to="`/trace/sessions/${selectedSpan.attributes.workflow_run_id}`"
        class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-emerald-300 bg-emerald-50 text-sm font-medium text-emerald-700 hover:bg-emerald-100 no-underline focus-visible:outline-2 focus-visible:outline-emerald-500"
        :title="t('misc.span_detail_panel.view_workflow_title')"
      >{{ t('misc.span_detail_panel.view_workflow') }}</router-link>
    </div>

    <!-- AskUserQuestion: render the Q&A round-trip as cards. -->
    <div
      v-if="isAskSpan(selectedSpan) && selectedSpan.attributes.questions"
      class="mb-4 space-y-3"
    >
      <div class="text-xs text-gray-400 mb-1">
        {{ t('misc.span_detail_panel.questions_answers') }}
        <span
          v-if="selectedSpan.attributes.denied"
          class="ml-1 text-[10px] uppercase tracking-wider bg-amber-100 border border-amber-200 text-amber-800 px-1 rounded"
        >{{ selectedSpan.attributes.deny_kind === 'chat' ? t('misc.span_detail_panel.chat_instead') : t('misc.span_detail_panel.denied') }}</span>
      </div>
      <div
        v-for="(q, qi) in selectedSpan.attributes.questions"
        :key="qi"
        class="border border-slate-200 rounded-md overflow-hidden bg-white"
      >
        <div class="bg-slate-50 px-3 py-2 border-b border-slate-200">
          <div
            v-if="q.header"
            class="text-[10px] font-semibold uppercase tracking-wider text-slate-500 mb-0.5"
          >{{ q.header }}</div>
          <div class="text-sm font-medium text-slate-800">{{ q.question }}</div>
          <div
            class="mt-1 inline-flex items-center gap-1 rounded-full border px-1.5 py-px text-[10px] font-medium"
            :class="q.multiSelect
              ? 'border-indigo-200 bg-indigo-50 text-indigo-700'
              : 'border-slate-200 bg-white text-slate-500'"
          >
            <span aria-hidden="true">{{ askModeMark(q.multiSelect) }}</span>
            {{ askModeLabel(q.multiSelect) }}
          </div>
        </div>
        <ul class="divide-y divide-slate-100">
          <li
            v-for="(opt, oi) in (q.options || [])"
            :key="oi"
            class="flex items-start gap-2 px-3 py-2 text-sm"
            :class="isChosenOption(q, opt) ? 'bg-green-50' : ''"
          >
            <span
              class="shrink-0 mt-0.5 w-4 text-center font-mono text-xs"
              :class="isChosenOption(q, opt) ? 'text-green-600' : 'text-slate-300'"
            >{{ askOptMark(q.multiSelect, isChosenOption(q, opt)) }}</span>
            <span class="min-w-0 flex-1">
              <span
                class="block font-medium"
                :class="isChosenOption(q, opt) ? 'text-slate-900' : 'text-slate-800'"
              >{{ optLabel(opt) }}</span>
              <span
                v-if="optDescription(opt)"
                class="block text-slate-500 mt-0.5"
              >{{ optDescription(opt) }}</span>
              <details
                v-if="opt && opt.preview"
                class="mt-1"
                open
              >
                <summary class="cursor-pointer text-[10px] text-slate-500 hover:text-slate-700 select-none">{{ t('misc.span_detail_panel.preview') }}</summary>
                <pre class="mt-1 text-[11px] text-slate-700 bg-slate-50 border border-slate-200 rounded p-2 whitespace-pre-wrap break-words max-h-80 overflow-y-auto font-mono">{{ opt.preview }}</pre>
              </details>
            </span>
          </li>
          <!-- Free-text "Other" answer that didn't match any option -->
          <li
            v-if="freeTextAnswer(q)"
            class="flex items-start gap-2 px-3 py-1.5 text-sm bg-amber-50"
          >
            <span class="shrink-0 mt-0.5 w-4 text-center font-mono text-xs text-amber-600">✎</span>
            <span class="text-slate-900">{{ freeTextAnswer(q) }}</span>
          </li>
        </ul>
        <div
          v-if="annotationNote(q)"
          class="px-3 py-1.5 bg-slate-50 border-t border-slate-100 text-xs text-slate-600 italic"
        >
          {{ t('misc.span_detail_panel.note', { note: annotationNote(q) }) }}
        </div>
      </div>
      <div
        v-if="selectedSpan.attributes.denied && selectedSpan.attributes.denial_reason"
        class="border border-amber-200 bg-amber-50 rounded-md px-3 py-2 text-sm text-slate-700 whitespace-pre-wrap"
      >
        <div
          class="text-[10px] font-semibold uppercase tracking-wider text-amber-700 mb-1"
          :title="t('misc.span_detail_panel.denied_injected_title')"
        >{{ t('misc.span_detail_panel.denied_injected') }}</div>
        {{ selectedSpan.attributes.denial_reason }}
      </div>
    </div>

    <!-- Generic-tool deny panel (any non-AskUserQuestion denied tool). -->
    <div
      v-if="selectedSpan.attributes?.denied
            && !isAskSpan(selectedSpan)
            && selectedSpan.attributes.denial_reason"
      class="mb-4 border border-amber-200 bg-amber-50 rounded-md px-3 py-2 text-sm text-slate-700 whitespace-pre-wrap"
    >
      <div class="flex items-center gap-2 mb-1">
        <span
          class="text-[10px] font-semibold uppercase tracking-wider text-amber-700"
          :title="t('misc.span_detail_panel.injected_title')"
        >{{ t('misc.span_detail_panel.injected') }}</span>
        <span
          class="text-[10px] uppercase tracking-wider bg-amber-100 border border-amber-200 text-amber-800 px-1 rounded"
        >{{ denyBadgeLabel(selectedSpan) }}</span>
      </div>
      {{ selectedSpan.attributes.denial_reason }}
    </div>
    <!-- MCP call: show the params asked and the result returned. -->
    <McpCallDetail v-if="mcpCall" :call="mcpCall" />
    <!-- send_to_user: jump to the rendered message in the Messages tab. -->
    <div v-if="isSendToUser" class="mb-4">
      <div class="text-xs text-gray-400 mb-1.5">{{ t('misc.span_detail_panel.agent_message') }}</div>
      <UserNoticeBody v-if="selectedSpan.attributes?.user_message || selectedSpan.attributes?.user_message_title" :attributes="selectedSpan.attributes" class="mb-2" />
      <Button
        variant="ghost"
        class="gap-1.5 rounded-md border border-blue-300 bg-blue-50 px-3 py-1.5 text-sm font-medium text-blue-700 hover:bg-blue-100 hover:text-blue-700"
        :title="t('misc.span_detail_panel.view_in_messages_title')"
        @click="$emit('view-message', selectedSpan)"
      >
        <svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/></svg>
        {{ t('misc.span_detail_panel.view_in_messages') }}
      </Button>
    </div>
    <ReadImagePreview v-if="imageRead" :span="selectedSpan" class="mb-4" />
    <div v-if="isCollaboration" class="mb-4" data-testid="collaboration-detail">
      <div class="text-xs text-gray-500 mb-1">{{ t('sessions.span_body.message_body') }}</div>
      <CollaborationBody :span="selectedSpan" :trace-id="traceId" :session-cwd="sessionCwd" />
    </div>
    <div v-if="visibleAttributeKeys.length">
      <div class="text-xs text-gray-400 mb-1">{{ t('misc.span_detail_panel.attributes') }}</div>
      <table class="w-full text-sm border-collapse table-fixed">
        <tbody>
          <tr v-for="key in visibleAttributeKeys" :key="key" class="border-b border-gray-100 align-top">
            <td class="py-1.5 pr-2 w-28 text-gray-500 font-mono text-xs break-all">{{ key }}</td>
            <td class="py-1.5 min-w-0">
              <code
                v-if="typeof selectedSpan.attributes[key] === 'string' && (selectedSpan.attributes[key].length > 60 || selectedSpan.attributes[key].includes('\n'))"
                class="text-xs bg-gray-50 px-1.5 py-1 rounded block whitespace-pre-wrap break-words max-h-80 overflow-y-auto"
              >{{ selectedSpan.attributes[key] }}</code>
              <code v-else class="text-xs bg-gray-50 px-1.5 py-0.5 rounded break-words">{{ selectedSpan.attributes[key] }}</code>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </Card>
  <Card v-else>
    <p class="text-sm text-gray-500">{{ t('misc.span_detail_panel.empty') }}</p>
  </Card>
</template>
