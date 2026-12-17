<script setup>
import { computed, h, inject, ref, render, watch, nextTick, onBeforeUnmount, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import RefChip from './refs/RefChip.vue'
import CodeBlock from './markdown/CodeBlock.vue'
import MermaidDiagram from './markdown/MermaidDiagram.vue'
import { useRefResolve } from '../composables/useRefResolve.js'
import { parseRefs } from '../utils/refs.js'
import { headingId, outlineFromDom } from '../editor/outline.js'
import { followChip, mountPoints, slotted } from '../utils/refRender.js'
import { downloadAttachment } from '../utils/attachmentDownload.js'
import api from '../api.js'
import { openFilePreview } from '../composables/useFilePreview.js'
import { rawUrl, resolveSessionReference } from './files/source.js'

const props = defineProps({
  markdown: { type: String, default: '' },
  concealedTexts: { type: Array, default: () => [] },
  // Opt-in (D11): only the spec and task body surfaces draw references as
  // chips. The other consumers, streaming conversation cards among them, keep
  // plain links and never ask the server to resolve anything.
  refs: { type: Boolean, default: false },
  // The project whose repo a `file:` reference is looked up in.
  project: { type: Number, default: null },
  // A trace source lets assistant prose open local file links through the
  // authenticated viewer instead of handing them to the browser as URLs.
  sessionId: { type: String, default: '' },
  sessionCwd: { type: String, default: '' },
})
// The rendered headings (`OutlineEntry[]`), after every render: what an
// outline lists.
const emit = defineEmits(['outline'])

const source = computed(() => props.markdown || '')
const found = computed(() => (props.refs ? parseRefs(source.value) : []))
const slotTag = Math.random().toString(36).slice(2, 8)
const html = computed(() => marked(
  props.refs ? slotted(source.value, found.value, slotTag) : source.value,
  { breaks: false }))
const container = ref(null)
const router = useRouter()
const codexConversation = inject('codexConversation', null)
const explicitPreview = computed(() => !!(props.sessionId && codexConversation?.value))
const { items } = useRefResolve(
  () => found.value.map((r) => r.ref),
  // Only a file reference is looked up per project; a body without one asks
  // without it.
  () => (found.value.some((r) => r.kind === 'file') ? props.project : null))
let chips = []
let blocks = []
let sessionBlobUrls = []
let sessionPaint = 0
let disposed = false

function paintChips() {
  for (const { host, at } of chips) {
    const r = found.value[at]
    if (r) render(h(RefChip, { target: r.ref, label: r.label, item: items.value[r.ref] }), host)
  }
}

function dropChips() {
  for (const { host } of chips) render(null, host)
  chips = []
}

function drawChips() {
  dropChips()
  if (!props.refs || !container.value) return
  chips = mountPoints(container.value, found.value, source.value, slotTag)
  paintChips()
}

// Each fenced block becomes a component in place of the `<pre>` marked drew:
// a diagram for `mermaid`, highlighted code for the rest. marked ends the
// code with the fence's newline, which the block itself does not hold.
function mountBlocks() {
  for (const code of container.value.querySelectorAll('pre > code')) {
    const pre = code.parentElement
    const language = /(?:^|\s)language-(\S+)/.exec(code.className)?.[1] ?? null
    const text = code.textContent.replace(/\n$/, '')
    const host = document.createElement('div')
    host.className = 'md-block'
    pre.replaceWith(host)
    render(blockFor(language, text), host)
    blocks.push(host)
  }
}

function blockFor(language, text) {
  return language === 'mermaid' ? h(MermaidDiagram, { source: text }) : h(CodeBlock, { code: text, language })
}

function dropBlocks() {
  for (const host of blocks) render(null, host)
  blocks = []
}

function releaseSessionImages() {
  for (const url of sessionBlobUrls) URL.revokeObjectURL(url)
  sessionBlobUrls = []
}

function prepareSessionReferences(root) {
  if (!props.sessionId) return
  for (const link of root.querySelectorAll('a[href]')) {
    const resolved = resolveSessionReference(link.getAttribute('href'), props.sessionId, props.sessionCwd, explicitPreview.value)
    if (!resolved) continue
    if (resolved.kind === 'local') {
      link.dataset.sessionPath = resolved.source.path
      link.dataset.sessionAnchor = resolved.anchor
      link.setAttribute('href', '#')
    } else if (resolved.kind === 'external') {
      link.target = '_blank'
      link.rel = 'noopener noreferrer'
    } else {
      if (explicitPreview.value) {
        link.dataset.sessionError = 'bad_source'
        link.setAttribute('href', '#')
      } else {
        link.removeAttribute('href')
        link.dataset.sessionRefused = 'true'
      }
    }
  }
  for (const image of root.querySelectorAll('img[src]')) {
    if (explicitPreview.value) image.removeAttribute('srcset')
    const resolved = resolveSessionReference(image.getAttribute('src'), props.sessionId, props.sessionCwd)
    if (!resolved) continue
    if (resolved.kind === 'local') {
      image.dataset.sessionPath = resolved.source.path
      image.dataset.sessionAnchor = resolved.anchor
      image.removeAttribute('src')
    } else if (resolved.kind === 'external') {
      image.dataset.sessionExternalSrc = resolved.href
      image.removeAttribute('src')
    } else if (resolved.kind === 'refused' || resolved.kind === 'unavailable') {
      image.removeAttribute('src')
      image.dataset.sessionRefused = 'true'
    }
  }
}

async function loadSessionImage(image, source, id) {
  try {
    const external = image.dataset.sessionExternalSrc
    const url = await api.getBlobUrl(external
      ? `/files/external-image?url=${encodeURIComponent(external)}`
      : rawUrl(source))
    if (disposed || id !== sessionPaint) {
      URL.revokeObjectURL(url)
      return
    }
    sessionBlobUrls.push(url)
    image.src = url
  } catch {
    image.dataset.sessionRefused = 'true'
  }
}

function paintSessionImages() {
  const id = ++sessionPaint
  releaseSessionImages()
  if (!container.value || !props.sessionId) return
  for (const image of container.value.querySelectorAll('img[data-session-path], img[data-session-external-src]')) {
    loadSessionImage(image, { session: props.sessionId, path: image.dataset.sessionPath }, id)
  }
}

// In document order, for the outline to jump to; numbered rather than
// slugged because a spec repeats its headings ("Rules" under every section).
function numberHeadings() {
  container.value.querySelectorAll('h1, h2, h3, h4').forEach((el, n) => { el.id = headingId(n) })
}

// A saved attachment's chip is an authenticated download, which an `<a>`
// cannot make on its own.
function followAttachment(event) {
  const chip = event.target?.closest?.('a.att-chip[data-attachment-path]')
  if (!chip || event.defaultPrevented || event.button !== 0) return
  event.preventDefault()
  downloadAttachment({ path: chip.dataset.attachmentPath, filename: chip.getAttribute('download') })
    .catch(() => {})
}

function onClick(event) {
  followAttachment(event)
  const target = event.target?.closest?.('[data-session-path], [data-session-error]')
  if (target && event.button === 0) {
    event.preventDefault()
    event.stopPropagation()
    const file = { session: props.sessionId, path: target.dataset.sessionPath }
    if (explicitPreview.value && target.tagName === 'A') {
      file.conversation = true
      file.error = target.dataset.sessionError
    }
    openFilePreview(file, target.dataset.sessionAnchor || '')
    return
  }
  if (props.refs) followChip(event, (to) => router.push(to))
}

function applyConceal() {
  if (!container.value || !props.concealedTexts.length) return
  const concealedSet = {}
  props.concealedTexts.forEach(t => { concealedSet[t.toLowerCase()] = true })

  const headings = container.value.querySelectorAll('h2, h3')
  headings.forEach(h => {
    if (!concealedSet[h.textContent.trim().toLowerCase()]) return
    const level = parseInt(h.tagName[1])
    const content = []
    let next = h.nextElementSibling
    while (next) {
      const m = next.tagName && next.tagName.match(/^H(\d)$/)
      if (m && parseInt(m[1]) <= level) break
      content.push(next)
      next = next.nextElementSibling
    }
    const details = document.createElement('details')
    details.className = 'concealed-section'
    details.style.marginBottom = '1em'
    const summary = document.createElement('summary')
    summary.style.cursor = 'pointer'
    summary.style.listStyle = 'none'
    const wrapper = document.createElement(h.tagName)
    wrapper.innerHTML =
      '<span class="conceal-arrow">\u25B6</span>' +
      '<span style="opacity:0.4">' + h.innerHTML + '</span>' +
      '<span style="font-size:0.6em;vertical-align:middle;background:var(--color-amber-400);color:var(--color-amber-900);padding:1px 6px;border-radius:4px;font-weight:500;margin-left:8px">concealed</span>'
    details.addEventListener('toggle', function () {
      const arrow = this.querySelector('.conceal-arrow')
      arrow.textContent = this.open ? '\u25BC' : '\u25B6'
    })
    summary.appendChild(wrapper)
    details.appendChild(summary)
    const body = document.createElement('div')
    body.style.opacity = '0.5'
    content.forEach(el => body.appendChild(el))
    details.appendChild(body)
    h.parentNode.replaceChild(details, h)
  })
}

// Concealing first: it rebuilds headings from their HTML, so a chip mounted
// before it would be left behind in the copy. Every pass starts over from the
// HTML, because the last one already replaced the placeholders and the
// `<pre>`s the next one looks for.
function settle() {
  dropBlocks()
  if (!container.value) return
  if (explicitPreview.value) {
    const template = document.createElement('template')
    template.innerHTML = html.value
    const fragment = template.content
    for (const node of fragment.querySelectorAll('[data-session-path], [data-session-anchor], [data-session-error], [data-session-external-src]')) {
      for (const attr of ['path', 'anchor', 'error', 'external-src']) node.removeAttribute(`data-session-${attr}`)
    }
    prepareSessionReferences(fragment)
    container.value.replaceChildren(DOMPurify.sanitize(fragment, {
      RETURN_DOM_FRAGMENT: true,
      FORBID_TAGS: ['form', 'input', 'button', 'textarea', 'select', 'style'],
      FORBID_ATTR: ['style', 'srcset'],
    }))
  } else {
    container.value.innerHTML = html.value
  }
  applyConceal()
  if (!explicitPreview.value) prepareSessionReferences(container.value)
  numberHeadings()
  drawChips()
  mountBlocks()
  paintSessionImages()
  emit('outline', outlineFromDom(container.value))
}

// Bound here rather than in the template: the body is no clickable surface.
// The chips inside it are the links, each with its own hover and focus.
onMounted(() => {
  container.value?.addEventListener('click', onClick)
  nextTick(settle)
})
// With chips, the text rather than the HTML: an edit to a label alone leaves
// the placeholders, and so `html`, exactly as they were.
watch(() => (props.refs ? source.value : html.value), () => nextTick(settle))
watch(() => props.concealedTexts, () => nextTick(settle))
watch(() => [props.sessionId, props.sessionCwd, explicitPreview.value], () => nextTick(settle))
watch(items, paintChips)
onBeforeUnmount(() => {
  disposed = true
  releaseSessionImages()
  dropChips()
  dropBlocks()
})
</script>

<template>
  <div ref="container" class="pattern-content"></div>
</template>

<style scoped>
:deep(img) { max-width: 100%; height: auto; }
:deep(img[data-session-path]) { cursor: zoom-in; }
.conceal-arrow { display:inline-block; width:1em; font-size:0.6em; color:var(--color-gray-400); vertical-align:middle; transition:transform 0.15s; margin-right:4px; }
:deep(details.concealed-section > summary) { list-style:none; }
:deep(details.concealed-section > summary::-webkit-details-marker) { display:none; }
</style>
