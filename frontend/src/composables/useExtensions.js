import { ref } from 'vue'
import api from '../api'
import { useConfirm } from './useConfirm.js'
import { useFlash } from './useFlash.js'
import { formatter } from '../i18n/active.js'
import { forgetExtensionListings } from '../workbench/runtime.js'
import { reloadWorkbenchLayout } from './useWorkbenchLayout.js'

/**
 * useExtensions — Settings → Extensions over `/api/extensions`.
 *
 * Trust and enablement are separate acts on the server (R6, admin-only):
 * trusting lets a repo extension's code be served, enabling switches it on
 * for a scope. `scope` is a repo id, or null for all projects.
 */
export function useExtensions() {
  const { flash } = useFlash()
  const { confirm } = useConfirm()
  const items = ref([])
  const loading = ref(true)
  const busy = ref('')

  async function load() {
    loading.value = true
    try {
      items.value = (await api.get('/extensions')).extensions || []
    } catch (e) {
      flash(e.message || formatter().t('shell.settings_extensions.load_failed'), 'error')
      items.value = []
    } finally {
      loading.value = false
    }
  }

  async function act(ext, verb, body) {
    busy.value = `${ext.id}:${verb}`
    const result = await api.post(`/extensions/${ext.id}/${verb}`, body)
    busy.value = ''
    if (result.ok === false) {
      flash(result.msg || formatter().t('shell.settings_extensions.action_failed'), 'error')
      return false
    }
    // What renders where just changed: the slots and the loaded runtime
    // re-read it rather than waiting for a reload.
    forgetExtensionListings()
    reloadWorkbenchLayout()
    await load()
    return true
  }

  async function trust(ext) {
    const { t } = formatter()
    const ok = await confirm(
      t('shell.settings_extensions.trust_title', { id: ext.id }),
      t('shell.settings_extensions.trust_message', { id: ext.id, repo: ext.repo, fingerprint: ext.fingerprint }),
      true)
    if (!ok) return false
    return act(ext, 'trust', { repo: ext.repo, fingerprint: ext.fingerprint })
  }

  const untrust = ext => act(ext, 'untrust', { repo: ext.repo })
  const enable = (ext, scope) => act(ext, 'enable', { project: scope })
  const disable = (ext, scope) => act(ext, 'disable', { project: scope })

  return { items, loading, busy, load, trust, untrust, enable, disable }
}
