<script setup>
import '@vue-flow/core/dist/style.css'
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { translateOr } from '../i18n'
import { VueFlow } from '@vue-flow/core'
import Badge from './Badge.vue'
import ToggleSwitch from './ToggleSwitch.vue'
import Button from './ui/Button.vue'

const props = defineProps({
  handlers: { type: Array, default: () => [] },
  handlersByEvent: { type: Object, default: () => ({}) },
  handlerLoading: { type: Object, default: () => ({}) },
  selectedProvider: { type: String, default: '' },
  // Events the selected agent's hook system can fire. Empty = "all" (Claude
  // full spec): every agent has a different lifecycle, so events this agent
  // never emits are dimmed instead of pretending they're part of its flow.
  supportedEvents: { type: Array, default: () => [] },
})

const emit = defineEmits(['toggle-handler', 'set-priority', 'reset-priority'])
const i18n = useI18n()
const { t } = i18n

// --- Static graph definition ---

const MAIN_X = 220
const SIDE_X = 20
const W_MAIN = 200
const W_SIDE = 160

// Most node labels are hook event identifiers and stay verbatim; only these
// prose labels are translated (at render time, via nodeLabel).
const NODE_LABEL_KEYS = {
  'session-start': 'misc.hook_lifecycle_diagram.node.session_start',
  'session-end': 'misc.hook_lifecycle_diagram.node.session_end',
  setup: 'misc.hook_lifecycle_diagram.node.setup',
  notification: 'misc.hook_lifecycle_diagram.node.notification',
}

function mainNode(id, label, events, y, isSpecial = null) {
  return { id, type: 'lifecycle', position: { x: MAIN_X, y }, style: { width: `${W_MAIN}px` }, data: { label, labelKey: NODE_LABEL_KEYS[id], events, isSide: false, isSpecial } }
}
function sideNode(id, label, events, y) {
  return { id, type: 'lifecycle', position: { x: SIDE_X, y }, style: { width: `${W_SIDE}px` }, data: { label, labelKey: NODE_LABEL_KEYS[id], events, isSide: true, isSpecial: null } }
}

function nodeLabel(data) {
  return data.labelKey ? t(data.labelKey) : data.label
}

const LIFECYCLE_NODES = [
  mainNode('session-start',    'Session Start',                    ['SessionStart'],                               0,    'start'),
  mainNode('prompt-submit',    'UserPromptSubmit',                  ['UserPromptSubmit'],                           130),
  mainNode('pre-tool',         'PreToolUse',                        ['PreToolUse'],                                 250),
  mainNode('perm-request',     'PermissionRequest',                 ['PermissionRequest'],                          370),
  mainNode('post-tool',        'PostToolUse / PostToolUseFailure',  ['PostToolUse', 'PostToolUseFailure'],          490),
  mainNode('subagent',         'SubagentStart / SubagentStop',      ['SubagentStart', 'SubagentStop'],              610),
  mainNode('task',             'TaskCreated / TaskCompleted',       ['TaskCreated', 'TaskCompleted'],               730),
  mainNode('stop',             'Stop / StopFailure',                ['Stop', 'StopFailure'],                        850,  'stop'),
  mainNode('teammate-idle',    'TeammateIdle',                      ['TeammateIdle'],                               990),
  mainNode('pre-compact',      'PreCompact',                        ['PreCompact'],                                 1100),
  mainNode('post-compact',     'PostCompact',                       ['PostCompact'],                                1210),
  mainNode('session-end',      'Session End',                       ['SessionEnd'],                                 1320),

  sideNode('setup',            'Setup (Opt-in)',                    ['Setup'],                                      0),
  sideNode('expansion',        'UserPromptExpansion',               ['UserPromptExpansion'],                        130),
  sideNode('perm-denied',      'PermissionDenied',                  ['PermissionDenied'],                           370),
  sideNode('elicitation',      'Elicitation / Result',              ['Elicitation', 'ElicitationResult'],           490),
  sideNode('notification',     'Notification (Async)',              ['Notification'],                               850),
  sideNode('config-change',    'ConfigChange',                      ['ConfigChange'],                               990),
  sideNode('worktree',         'WorktreeCreate / Remove',           ['WorktreeCreate', 'WorktreeRemove'],           1100),
  sideNode('cwd',              'CwdChanged / FileChanged',          ['CwdChanged', 'FileChanged'],                  1210),
  sideNode('instructions',     'InstructionsLoaded',                ['InstructionsLoaded'],                         1320),
]

// Directed edges for the main lifecycle flow
const LIFECYCLE_EDGES = [
  { id: 'e1',  source: 'session-start',  target: 'prompt-submit',  type: 'smoothstep', animated: false, style: { stroke: '#9ca3af' } },
  { id: 'e2',  source: 'prompt-submit',  target: 'pre-tool',       type: 'smoothstep', animated: false, style: { stroke: '#9ca3af' } },
  { id: 'e3',  source: 'pre-tool',       target: 'perm-request',   type: 'smoothstep', animated: false, style: { stroke: '#9ca3af' } },
  { id: 'e4',  source: 'perm-request',   target: 'post-tool',      type: 'smoothstep', animated: false, style: { stroke: '#9ca3af' } },
  { id: 'e5',  source: 'post-tool',      target: 'subagent',       type: 'smoothstep', animated: false, style: { stroke: '#9ca3af' } },
  { id: 'e6',  source: 'subagent',       target: 'task',           type: 'smoothstep', animated: false, style: { stroke: '#9ca3af' } },
  { id: 'e7',  source: 'task',           target: 'stop',           type: 'smoothstep', animated: false, style: { stroke: '#9ca3af' } },
  { id: 'e8',  source: 'stop',           target: 'teammate-idle',  type: 'smoothstep', animated: false, style: { stroke: '#d1d5db' } },
  { id: 'e9',  source: 'teammate-idle',  target: 'pre-compact',    type: 'smoothstep', animated: false, style: { stroke: '#d1d5db' } },
  { id: 'e10', source: 'pre-compact',    target: 'post-compact',   type: 'smoothstep', animated: false, style: { stroke: '#d1d5db' } },
  { id: 'e11', source: 'post-compact',   target: 'session-end',    type: 'smoothstep', animated: false, style: { stroke: '#d1d5db' } },
  // side connections (dashed)
  { id: 'es1', source: 'setup',          target: 'session-start',  type: 'smoothstep', style: { stroke: '#d1d5db', strokeDasharray: '4 3' } },
  { id: 'es2', source: 'expansion',      target: 'prompt-submit',  type: 'smoothstep', style: { stroke: '#d1d5db', strokeDasharray: '4 3' } },
  { id: 'es3', source: 'perm-denied',    target: 'perm-request',   type: 'smoothstep', style: { stroke: '#d1d5db', strokeDasharray: '4 3' } },
  { id: 'es4', source: 'elicitation',    target: 'post-tool',      type: 'smoothstep', style: { stroke: '#d1d5db', strokeDasharray: '4 3' } },
  { id: 'es5', source: 'notification',   target: 'stop',           type: 'smoothstep', style: { stroke: '#d1d5db', strokeDasharray: '4 3' } },
]

// --- Reactive enrichment ---

const MAIN_GAP = 120

// Which main node each side node hangs off (mirrors the dashed `es*` edges).
// Used to re-anchor side nodes after the main spine is repacked per agent.
const SIDE_ANCHOR = {
  setup: 'session-start', expansion: 'prompt-submit', 'perm-denied': 'perm-request',
  elicitation: 'post-tool', notification: 'stop',
}

// Empty supportedEvents = "this agent fires everything" (Claude full spec) →
// show the whole graph as authored. A specific agent fires a subset, so we
// list ONLY its events and repack them into a gapless lifecycle.
const supportedSet = computed(() => new Set(props.supportedEvents))
const filtered = computed(() => supportedSet.value.size > 0)

function nodeSupported(node) {
  return !filtered.value || node.data.events.some(ev => supportedSet.value.has(ev))
}

function enrich(node, position) {
  const all = node.data.events.flatMap(ev => props.handlersByEvent[ev] || [])
  const enabled = all.filter(h => h.enabled)
  return {
    ...node,
    position,
    data: {
      ...node.data,
      enabledCount: enabled.length,
      totalCount: all.length,
      kinds: [...new Set(enabled.map(h => h.kind))],
    },
  }
}

const enrichedNodes = computed(() => {
  const visible = LIFECYCLE_NODES.filter(nodeSupported)
  if (!filtered.value) return visible.map(n => enrich(n, n.position))

  // Repack the agent's events: main spine stacked top-to-bottom, each side
  // node aligned to the new Y of its anchor (or its own slot if orphaned).
  const mainY = {}
  let mi = 0
  let si = 0
  const mains = visible.filter(n => !n.data.isSide).map(n => {
    const y = mi++ * MAIN_GAP
    mainY[n.id] = y
    return enrich(n, { x: MAIN_X, y })
  })
  const sides = visible.filter(n => n.data.isSide).map(n => {
    const anchor = SIDE_ANCHOR[n.id]
    const y = anchor != null && anchor in mainY ? mainY[anchor] : si++ * MAIN_GAP
    return enrich(n, { x: SIDE_X, y })
  })
  return [...mains, ...sides]
})

// Edges: reconnect the spine through only the visible main nodes so the flow
// stays continuous, plus any side link whose endpoints both survive.
const enrichedEdges = computed(() => {
  if (!filtered.value) return LIFECYCLE_EDGES
  const ids = new Set(enrichedNodes.value.map(n => n.id))
  const mains = enrichedNodes.value.filter(n => !n.data.isSide)
  const spine = mains.slice(0, -1).map((n, i) => ({
    id: `e-${n.id}-${mains[i + 1].id}`,
    source: n.id, target: mains[i + 1].id,
    type: 'smoothstep', style: { stroke: '#9ca3af' },
  }))
  const sideEdges = LIFECYCLE_EDGES.filter(
    e => e.id.startsWith('es') && ids.has(e.source) && ids.has(e.target),
  )
  return [...spine, ...sideEdges]
})

// --- Node click → detail panel ---

const selectedNode = ref(null)

const selectedHandlers = computed(() => {
  if (!selectedNode.value) return []
  // Dedupe by name: a handler registered to multiple events
  // (`turn_trace`) shouldn't appear twice on a node that covers >1 event.
  const seen = new Set()
  const merged = []
  for (const ev of selectedNode.value.data.events) {
    for (const h of (props.handlersByEvent[ev] || [])) {
      if (seen.has(h.name)) continue
      seen.add(h.name)
      merged.push(h)
    }
  }
  merged.sort((a, b) => a.priority - b.priority || a.name.localeCompare(b.name))
  return merged
})

function alsoFiresOn(h) {
  const others = h.events.filter(e => !selectedNode.value.data.events.includes(e)).join(', ') || h.events.join(', ')
  return t('misc.hook_lifecycle_diagram.also_fires_on', { events: others })
}

function onNodeClick({ node }) {
  selectedNode.value = selectedNode.value?.id === node.id ? null : node
}

// --- Inline priority edit ---
//
// Each row's priority input is uncontrolled-but-seeded: the displayed
// value is the handler's current effective priority; on blur or Enter
// we emit `set-priority` to the parent if the user's input differs
// from what's currently on screen. Parent issues the API call and
// refetches — the new prop value flows back through `selectedHandlers`
// and updates the field naturally.

function onPriorityChange(handler, event) {
  const raw = event.target.value
  const next = Number(raw)
  if (!Number.isFinite(next) || Number.isNaN(next)) {
    // Reset the field to the canonical value if the user typed junk.
    event.target.value = String(handler.priority)
    return
  }
  const clamped = Math.max(0, Math.min(9999, Math.round(next)))
  if (clamped === handler.priority) {
    event.target.value = String(handler.priority)
    return
  }
  emit('set-priority', { name: handler.name, priority: clamped })
}

// --- Node style helpers ---


function nodeStyle(data) {
  if (data.isSpecial === 'start') return { border: '2px solid #16a34a', background: '#dcfce7' }
  if (data.isSpecial === 'stop')  return { border: '2px solid #dc2626', background: '#fee2e2' }
  if (data.enabledCount > 0) {
    if (data.kinds.includes('gate')) return { border: '2px solid #d97706', background: '#fffbeb' }
    return { border: '2px solid #2563eb', background: '#eff6ff' }
  }
  if (data.totalCount > 0) return { border: '1px solid #d1d5db', background: '#f9fafb' }
  return { border: '1px solid #e5e7eb', background: '#ffffff' }
}
</script>

<template>
  <div class="flex overflow-hidden border border-gray-200 rounded-lg" style="height: 560px">
    <!-- Canvas: fills available width; nodes sit on the left, dot-grid extends right -->
    <div class="relative flex-1" style="height: 560px">
      <VueFlow
        :nodes="enrichedNodes"
        :edges="enrichedEdges"
        :nodes-connectable="false"
        :nodes-draggable="false"
        :zoom-on-scroll="true"
        :default-viewport="{ x: 64, y: 56, zoom: 0.92 }"
        :min-zoom="0.25"
        :max-zoom="2"
        @node-click="onNodeClick"
      >
        <template #node-lifecycle="{ data }">
          <div
            class="rounded-md px-3 py-2 cursor-pointer select-none transition-shadow focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-500 focus-visible:outline-offset-1"
            :class="[data.isSide ? 'text-xs' : 'text-sm font-medium']"
            :style="[nodeStyle(data), data.isSide ? { borderStyle: 'dashed' } : {}]"
          >
            <div :class="data.isSide ? 'text-gray-500' : 'text-gray-800'">{{ nodeLabel(data) }}</div>
            <div v-if="data.totalCount > 0 && !data.isSide" class="flex flex-wrap gap-1 mt-1.5">
              <span
                v-for="kind in data.kinds"
                :key="kind"
                class="inline-block text-[10px] px-1.5 py-0.5 rounded font-medium"
                :class="{
                  'bg-red-100 text-red-700':       kind === 'gate',
                  'bg-blue-100 text-blue-700':     kind === 'enrich',
                  'bg-gray-100 text-gray-600':     kind === 'trace',
                  'bg-purple-100 text-purple-700': kind === 'notify',
                }"
              >{{ kind }}</span>
              <span v-if="data.enabledCount === 0" class="text-[10px] text-gray-400">{{ t('misc.hook_lifecycle_diagram.all_disabled') }}</span>
            </div>
            <div v-else-if="data.totalCount === 0 && !data.isSide" class="text-[10px] text-gray-300 mt-0.5">{{ t('misc.hook_lifecycle_diagram.no_handlers') }}</div>
          </div>
        </template>
      </VueFlow>
    </div>

    <!-- Detail panel: slides in as flex sidebar when a node is selected -->
    <transition name="panel">
      <div
        v-if="selectedNode"
        class="flex-none w-72 border-l border-gray-200 bg-white flex flex-col"
      >
        <div class="flex items-center justify-between px-3 py-2 border-b border-gray-100 bg-gray-50 flex-none">
          <span class="text-xs font-semibold text-gray-700">{{ nodeLabel(selectedNode.data) }}</span>
          <Button
            variant="ghost"
            size="icon"
            class="h-auto w-auto p-0 text-gray-400 hover:bg-transparent hover:text-gray-600 text-base leading-none"
            :aria-label="t('misc.hook_lifecycle_diagram.close_panel')"
            @click="selectedNode = null"
          >×</Button>
        </div>
        <div class="flex-1 overflow-y-auto p-3 space-y-1">
          <div v-if="!selectedHandlers.length" class="text-xs text-gray-400">{{ t('misc.hook_lifecycle_diagram.none_registered') }}</div>
          <p v-else class="text-[10px] text-gray-400 mb-1.5 leading-snug">
            {{ t('misc.hook_lifecycle_diagram.priority_help') }}
          </p>
          <div
            v-for="h in selectedHandlers"
            :key="h.name"
            class="flex items-start gap-2 py-1.5 border-b border-gray-50 last:border-0"
          >
            <div class="flex-1 min-w-0">
              <div class="flex items-center gap-1.5 flex-wrap">
                <span class="text-xs font-medium text-gray-800">{{ translateOr(i18n, `shell.hook_handlers.${h.name}.label`, h.label) }}</span>
                <span
                  class="text-[10px] px-1.5 py-0.5 rounded font-medium"
                  :class="{
                    'bg-red-100 text-red-700':       h.kind === 'gate',
                    'bg-blue-100 text-blue-700':     h.kind === 'enrich',
                    'bg-gray-100 text-gray-600':     h.kind === 'trace',
                    'bg-purple-100 text-purple-700': h.kind === 'notify',
                  }"
                >{{ translateOr(i18n, `shell.hook_kinds.${h.kind}`, h.kind) }}</span>
                <span
                  v-if="h.events.length > 1"
                  class="text-[10px] text-amber-700 bg-amber-50 px-1 rounded"
                  :title="alsoFiresOn(h)"
                >{{ t('misc.hook_lifecycle_diagram.multi_event') }}</span>
              </div>
              <div class="text-[10px] text-gray-400 mt-0.5 flex items-center gap-1.5 flex-wrap">
                <label class="flex items-center gap-1">
                  {{ t('misc.hook_lifecycle_diagram.priority') }}
                  <input
                    type="number"
                    min="0"
                    max="9999"
                    :value="h.priority"
                    :key="`${h.name}-${h.priority}`"
                    class="w-16 px-1 py-0.5 border border-gray-200 rounded text-[11px] text-gray-700 focus:outline-none focus:border-blue-400"
                    @change="onPriorityChange(h, $event)"
                    @keydown.enter.prevent="onPriorityChange(h, $event); $event.target.blur()"
                  />
                </label>
                <span v-if="h.priority_overridden" class="text-gray-400">{{ t('misc.hook_lifecycle_diagram.default_priority', { n: h.default_priority }) }}</span>
                <Button
                  v-if="h.priority_overridden"
                  variant="link"
                  size="sm"
                  class="text-blue-600 hover:text-blue-800 underline"
                  @click="emit('reset-priority', h.name)"
                >{{ t('misc.hook_lifecycle_diagram.reset') }}</Button>
              </div>
            </div>
            <ToggleSwitch
              :model-value="h.enabled"
              :loading="!!handlerLoading[`${selectedProvider}:${h.name}`]"
              :disabled="!h.wired"
              :on-label="t('misc.hook_lifecycle_diagram.on')"
              :off-label="h.wired ? t('misc.hook_lifecycle_diagram.off') : t('misc.hook_lifecycle_diagram.not_wired')"
              @change="emit('toggle-handler', h.name)"
            />
          </div>
        </div>
      </div>
    </transition>
  </div>
</template>

<style scoped>
.panel-enter-active, .panel-leave-active { transition: opacity 0.15s, transform 0.15s; }
.panel-enter-from, .panel-leave-to { opacity: 0; transform: translateX(-8px); }

:deep(.vue-flow__pane) {
  background-color: var(--color-slate-50);
  background-image: radial-gradient(var(--color-slate-300) 1px, transparent 1px);
  background-size: 20px 20px;
}

/* tell Vue Flow the node dimensions without hard-coding width on the element */
:deep(.vue-flow__node-lifecycle) {
  padding: 0;
  border: none;
  background: transparent;
  border-radius: 6px;
}
</style>
