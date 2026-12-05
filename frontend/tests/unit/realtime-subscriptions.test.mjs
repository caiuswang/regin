import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'
import { webcrypto } from 'node:crypto'

function realtime() {
  const streams = [], writes = []
  let accept
  const context = vm.createContext({
    crypto: webcrypto, navigator: {}, window: { addEventListener() {} },
    document: { addEventListener() {} }, AbortSignal,
    setTimeout: () => 1, clearTimeout() {}, setInterval: () => 2, clearInterval() {},
    EventSource: class { constructor() { streams.push(this) } addEventListener() {} close() {} },
    api: { getToken: () => 'test', onUnauthorized() {}, post: async (path, body) => {
      writes.push({ path, body })
      if (path === '/auth/stream-ticket') return { ticket: 'ticket' }
      await new Promise(resolve => { accept = resolve })
      return {}
    } },
  })
  const source = readFileSync(new URL('../../src/composables/useRealtime.js', import.meta.url), 'utf8')
    .replace("import api from '../api'", '').replaceAll('export ', '')
  vm.runInContext(source + '\nglobalThis.testApi = { useRealtime, setInterests, refreshAll, control }', context)
  return { ...context.testApi, streams, writes, accept: () => accept() }
}
const flush = () => new Promise(setImmediate)

test('关闭兜底轮询的订阅仍会在重连时刷新', async () => {
  const rt = realtime(), refreshed = []
  rt.useRealtime('events-only', { receive() {}, pollFallback: false, refresh: () => refreshed.push('events-only') })
  rt.useRealtime('trace', { receive() {}, refresh: () => refreshed.push('trace') })
  await flush()
  rt.refreshAll(true)
  assert.deepEqual(refreshed, ['trace'])
  rt.refreshAll()
  assert.deepEqual(refreshed, ['trace', 'events-only', 'trace'])
})

test('首次连接及转发收到订阅确认后回读', async () => {
  const rt = realtime(), reads = []
  rt.useRealtime('events-only', { receive() {}, refresh() {}, onSubscribed: () => reads.push('read') })
  rt.setInterests('events-only', ['trace:one'])
  await flush()
  assert.deepEqual(reads, [])
  rt.streams[0].onopen()
  await flush()
  assert.deepEqual(reads, [])
  rt.accept()
  await flush()
  assert.deepEqual(reads, ['read'])
  rt.control({ ctl: 'topics-ready', topics: ['trace:one'] })
  assert.deepEqual(reads, ['read', 'read'])
})
