import { createRouter, createWebHistory, START_LOCATION } from 'vue-router'
import { DOCS_PAGES } from './content/docs.js'
import { DOCS_PAGES as ZH_DOCS_PAGES } from './content/zh/docs.js'
import { localePath, readPref } from './i18n/locale.js'
import { UI } from './i18n/ui.js'

const views = import.meta.glob('./views/*View.vue')

const en = { locale: 'en' }
const zh = { locale: 'zh-CN' }

// Every page is registered once per locale; route.meta.locale is the only
// place a component learns which language it renders.
const routes = [
  { path: '/', name: 'home', component: () => import('./views/HomeView.vue'), meta: { ...en, home: true } },
  ...DOCS_PAGES.map((page) => ({
    path: page.path,
    name: page.path.slice(1).replace('/', '-'),
    component: views[`./views/${page.view}.vue`],
    meta: { ...en, page },
  })),
  { path: '/:pathMatch(.*)*', name: 'not-found', component: () => import('./views/NotFoundView.vue'), meta: { ...en, title: UI.en.notFoundTitle } },

  { path: '/zh', name: 'zh-home', component: () => import('./views/HomeView.vue'), meta: { ...zh, home: true } },
  ...ZH_DOCS_PAGES.map((page) => ({
    path: localePath('zh-CN', page.path),
    name: `zh-${page.path.slice(1).replace('/', '-')}`,
    component: views[`./views/${page.view}.vue`],
    meta: { ...zh, page },
  })),
  { path: '/zh/:pathMatch(.*)*', name: 'zh-not-found', component: () => import('./views/NotFoundView.vue'), meta: { ...zh, title: UI['zh-CN'].notFoundTitle } },
]

export const HEADER_OFFSET = 76

export function scrollBehaviour() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'
}

const router = createRouter({
  history: createWebHistory(),
  routes,
  async scrollBehavior(to, from, savedPosition) {
    if (savedPosition) return savedPosition
    if (!to.hash) return { top: 0 }
    // A deep link measures its target once the web fonts have swapped in;
    // measured earlier, the reflow moves the section off the 76px line. A
    // first load jumps, it does not animate from the top.
    await document.fonts.ready
    const behavior = from === START_LOCATION ? 'instant' : scrollBehaviour()
    return { el: to.hash, top: HEADER_OFFSET, behavior }
  },
})

// The stored preference is consulted once, for the URL the visitor arrived
// on; in-site navigation never changes language behind the reader's back.
router.beforeEach((to, from) => {
  if (from !== START_LOCATION || to.meta.locale !== 'en' || readPref() !== 'zh-CN') return true
  return { path: localePath('zh-CN', to.path), query: to.query, hash: to.hash, replace: true }
})

const BASE_TITLE = 'regin — a workbench for building software with AI coding agents'
const BASE_TITLES = { en: BASE_TITLE, 'zh-CN': UI['zh-CN'].baseTitle }

router.afterEach((to) => {
  const locale = to.meta.locale ?? 'en'
  document.documentElement.lang = locale
  const title = to.meta.page?.title ?? to.meta.title
  document.title = title ? `${title} · regin` : BASE_TITLES[locale]
})

export default router
