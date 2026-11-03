// Navigation over one locale's DOCS_PAGES. Each locale module binds its own
// list, so PREV/NEXT and the world map never mix languages.
export function docsNav(pages) {
  const levelLabel = (page) => `${page.group === 'REFERENCE' ? 'REF' : 'LEVEL'} ${page.code}`
  const pageFor = (path) => pages.find((page) => page.path === path) ?? null
  const neighbours = (page) => {
    const i = pages.findIndex((p) => p.path === page.path)
    return { prev: pages[i - 1] ?? null, next: pages[i + 1] ?? null }
  }
  // Sub-pages (those with a parent) are listed only while the reader is
  // inside that parent's section.
  const worldMap = (currentPath) => {
    const groups = []
    for (const page of pages) {
      if (page.parent && currentPath !== page.parent && !currentPath?.startsWith(`${page.parent}/`)) continue
      let group = groups.find((g) => g.label === page.group)
      if (!group) groups.push((group = { label: page.group, pages: [] }))
      group.pages.push(page)
    }
    return groups
  }
  return { levelLabel, pageFor, neighbours, worldMap }
}
