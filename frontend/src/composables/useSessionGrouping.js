import { computed, ref, watch } from 'vue'
import { formatter } from '../i18n/active.js'
import { parseLocalIso } from '../utils/sessionActivity.js'
import { primaryRepo } from '../utils/sessionRowFormat.js'

// Grouping is a PRESENTATION axis over the rows already loaded — the server
// order stays `last_seen DESC` and keyset pagination is untouched. That means
// a group's count is always "of what you can see", which is why the list
// footer reports the server-side total separately.
const GROUP_KEY = 'regin_sessions_group'

function labelled(entry) {
  return Object.defineProperty(entry, 'label', {
    get() { return formatter().t(this.labelKey) },
    enumerable: true,
  })
}

export const GROUP_OPTIONS = [
  { value: 'active', labelKey: 'sessions.use_session_grouping.option.active' },
  { value: 'day', labelKey: 'sessions.use_session_grouping.option.day' },
  { value: 'repo', labelKey: 'sessions.use_session_grouping.option.repo' },
  { value: 'flat', labelKey: 'sessions.use_session_grouping.option.flat' },
].map(labelled)

function dayKey(d) {
  return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`
}

// The `day` / `short` datetime formats render "Jul 3" / "Jul 3, 2025" under en.
function dayLabel(d, today, yesterday) {
  const { t, d: fmt } = formatter()
  const stamp = fmt(d, 'day')
  if (dayKey(d) === today) return t('sessions.use_session_grouping.today', { date: stamp })
  if (dayKey(d) === yesterday) return t('sessions.use_session_grouping.yesterday', { date: stamp })
  return d.getFullYear() === new Date().getFullYear() ? stamp : fmt(d, 'short')
}

// Bucket rows in encounter order, so within every group the server's
// newest-first ordering survives.
function bucket(rows, keyOf) {
  const out = []
  const index = new Map()
  for (const row of rows) {
    const { key, label, tone } = keyOf(row)
    let group = index.get(key)
    if (!group) {
      group = { key, label, tone, rows: [] }
      index.set(key, group)
      out.push(group)
    }
    group.rows.push(row)
  }
  return out
}

function byDay(rows) {
  const now = new Date()
  const today = dayKey(now)
  const yesterday = dayKey(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1))
  return bucket(rows, (row) => {
    const d = parseLocalIso(row.last_seen)
    if (!d) return { key: 'unknown', label: formatter().t('sessions.use_session_grouping.undated'), tone: 'muted' }
    return { key: dayKey(d), label: dayLabel(d, today, yesterday), tone: 'muted' }
  })
}

function byRepo(rows) {
  const groups = bucket(rows, (row) => {
    const name = primaryRepo(row)
    return { key: name || '￿', label: name || formatter().t('sessions.use_session_grouping.no_repo'), tone: 'muted' }
  })
  // Alphabetical, with the unmatched bucket pinned last (￿ sorts after
  // every real repo name).
  return groups.sort((a, b) => a.key.localeCompare(b.key))
}

function byActive(rows, isActive) {
  const active = rows.filter(isActive)
  const rest = rows.filter(r => !isActive(r))
  const out = []
  if (active.length) out.push({ key: 'active', label: formatter().t('sessions.use_session_grouping.active_now'), tone: 'live', rows: active })
  if (rest.length) out.push({ key: 'earlier', label: formatter().t('sessions.use_session_grouping.earlier'), tone: 'muted', rows: rest })
  return out
}

export function useSessionGrouping(rows, isActive) {
  const mode = ref(
    GROUP_OPTIONS.some(o => o.value === localStorage.getItem(GROUP_KEY))
      ? localStorage.getItem(GROUP_KEY)
      : 'active'
  )
  watch(mode, (v) => localStorage.setItem(GROUP_KEY, v))

  const groups = computed(() => {
    const list = rows.value || []
    if (!list.length) return []
    if (mode.value === 'day') return byDay(list)
    if (mode.value === 'repo') return byRepo(list)
    if (mode.value === 'active') return byActive(list, isActive)
    return [{ key: 'flat', label: null, tone: 'muted', rows: list }]
  })

  return { mode, groups }
}
