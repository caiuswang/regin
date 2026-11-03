// Every route in the F154 spec's `Route` type, plus one path that must fall
// through to the 404.
export const DOCS_ROUTES = [
  '/getting-started',
  '/pipeline',
  '/runs',
  '/dashboard',
  '/guidance',
  '/architecture',
  '/configuration',
  '/cli',
  '/topics',
  '/topics/routing',
  '/topics/proposals',
  '/topics/evolution',
  '/topics/memory',
]

export const NOT_FOUND_ROUTE = '/no-such-page'

export const ALL_ROUTES = ['/', ...DOCS_ROUTES, NOT_FOUND_ROUTE]

// F196: every route has a Chinese twin under /zh.
export const zhPath = (path) => (path === '/' ? '/zh' : `/zh${path}`)
export const ZH_ROUTES = ALL_ROUTES.map(zhPath)
