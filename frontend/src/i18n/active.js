// The composer the plain-JS formatters (utils/time.js, utils/ledgerFormat.js)
// render through. Kept apart from index.js because index.js leans on
// `import.meta.glob`, which node's test runner cannot load; the unit tests
// bind a composer of their own here instead.
let active = null

export function bindFormatter(composer) {
  active = composer
}

export function formatter() {
  if (!active) throw new Error('no i18n composer bound — call bindFormatter() first')
  return active
}
