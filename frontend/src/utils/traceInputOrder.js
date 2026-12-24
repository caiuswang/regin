export function compareTraceInputOrder(a, b) {
  const at = a.prompt_start_time || a.start_time || ''
  const bt = b.prompt_start_time || b.start_time || ''
  if (at !== bt) return at < bt ? -1 : 1
  return (a.id ?? 0) - (b.id ?? 0)
}
