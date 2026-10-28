// The feature page's two readings, for specs: the overview at
// `/features/:id`, the workbench at `/features/:id/workbench`. A workbench
// section other than Tasks and Defects is folded until opened — by its
// toggle, or by arriving with its `#hash`, which unfolds it.

export const overviewPath = (id) => `/features/${id}`
export const workbenchPath = (id, anchor) => `/features/${id}/workbench${anchor ? `#${anchor}` : ''}`

/** Unfold a workbench section (`spec`, `slices`, `images`, `tasks`, `defects`, `sessions`, `related`). */
export async function openSection(page, key) {
  const toggle = page.getByTestId(`wb-toggle-${key}`)
  if ((await toggle.getAttribute('aria-expanded')) !== 'true') await toggle.click()
}

/** The workbench head's `⋯` menu: Refresh-from-tracker and Abandon live there. */
export async function openMoreMenu(page) {
  await page.getByTestId('feature-more').click()
}
