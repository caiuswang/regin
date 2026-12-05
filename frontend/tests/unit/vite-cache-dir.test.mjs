import { test } from 'node:test'
import assert from 'node:assert/strict'
import { loadConfigFromFile } from 'vite'

test('the default dep cache is not under the node_modules worktrees share', async () => {
  const saved = process.env.REGIN_VITE_CACHE_DIR
  delete process.env.REGIN_VITE_CACHE_DIR
  try {
    const loaded = await loadConfigFromFile({ command: 'serve', mode: 'development' }, 'vite.config.js')
    assert.doesNotMatch(loaded.config.cacheDir, /node_modules/)
  } finally {
    if (saved !== undefined) process.env.REGIN_VITE_CACHE_DIR = saved
  }
})
