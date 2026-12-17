import { computed, ref, watch } from 'vue'
import api from '../api'

const nameChar = /[\p{L}\p{N}_:-]/u

function skillToken(text, caret) {
  const left = text.slice(0, caret).match(/(^|[^\p{L}\p{N}_$:-])\$([\p{L}\p{N}_:-]*)$/u)
  if (!left) return null
  const suffix = text.slice(caret).match(/^[\p{L}\p{N}_:-]*/u)[0]
  return { start: caret - left[2].length - 1, end: caret + suffix.length, query: left[2] }
}

function hasToken(text, start, token) {
  return start >= 0 && text[start - 1] !== '$' && !nameChar.test(text[start - 1] || '')
    && text.startsWith(token, start) && !nameChar.test(text[start + token.length] || '')
}

export function useSkillMentions(draft, target) {
  const open = ref(false)
  const loading = ref(false)
  const error = ref('')
  const query = ref('')
  const activeIndex = ref(0)
  const rows = ref([])
  const filtered = computed(() => rows.value.filter(row =>
    row.name.toLowerCase().startsWith(query.value.toLowerCase())))
  let generation = 0
  let token = null
  let selected = null

  function close() {
    generation++
    token = null
    open.value = false
    activeIndex.value = 0
  }

  watch(target, close, { flush: 'sync' })
  watch(draft, (text, before) => {
    if (!selected) return
    const { start, name } = selected
    const marker = `$${name}`
    const end = start + marker.length
    if (text.slice(0, end) === before.slice(0, end) && hasToken(text, start, marker)) return
    const shifted = start + text.length - before.length
    if (text.slice(shifted) === before.slice(start) && hasToken(text, shifted, marker)) {
      selected = { ...selected, start: shifted }
      return
    }
    selected = null
  }, { flush: 'sync' })

  async function load(sessionId) {
    const request = ++generation
    rows.value = []
    error.value = ''
    loading.value = true
    try {
      const catalog = await api.get(`/sessions/${sessionId}/bridge-skills`)
      if (request === generation) rows.value = catalog.skills
    } catch (err) {
      if (request === generation) error.value = err.message
    } finally {
      if (request === generation) loading.value = false
    }
  }

  function sync(text, caret) {
    const [sessionId, , enabled] = target()
    const match = enabled && sessionId && skillToken(text, caret)
    if (!match || (selected?.start === match.start && text.slice(match.start, match.end) === `$${selected.name}`)) {
      close()
      return
    }
    token = match
    if (!open.value) {
      open.value = true
      load(sessionId)
    }
    if (query.value !== token.query) activeIndex.value = 0
    query.value = token.query
  }

  function setActive(index) { activeIndex.value = index }

  function accept(text, item = filtered.value[activeIndex.value]) {
    if (!item || !token || !filtered.value.includes(item)) return null
    const { name, id } = item
    const { start, end } = token
    const insert = `$${name}`
    const next = text.slice(0, start) + insert + text.slice(end)
    close()
    return { text: next, caret: start + insert.length, select: () => { selected = { name, id, start } } }
  }

  function handleKeydown(event, text) {
    if (event.key === 'Escape') {
      close()
      return { handled: true }
    }
    const count = filtered.value.length
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      const step = event.key === 'ArrowDown' ? 1 : -1
      if (count) setActive((activeIndex.value + step + count) % count)
      return { handled: true }
    }
    if (event.key === 'Tab' || (event.key === 'Enter' && !event.metaKey && !event.ctrlKey)) {
      const result = accept(text)
      return result ? { handled: true, ...result } : { handled: event.key === 'Enter' }
    }
    return { handled: false }
  }

  function selection() {
    if (!selected) return undefined
    const { name, id, start } = selected
    const prefix = draft.value.slice(0, start).trimStart().replaceAll(/[\x00-\x08\x0b-\x1f]/g, '')
    return { name, id, start: [...prefix].length }
  }

  function trigger(caret) {
    const before = draft.value.slice(0, caret)
    const after = draft.value.slice(caret)
    const insert = `${before && !/\s$/u.test(before) ? ' ' : ''}$`
    const text = before + insert + (after && !/^\s/u.test(after) ? ' ' : '') + after
    return { text, caret: caret + insert.length }
  }

  return { open, loading, error, query, activeIndex, filtered, sync, close,
           setActive, accept, handleKeydown, selection, trigger }
}
