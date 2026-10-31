import { ref, watch } from 'vue'
import api from '../api'

// The task's launch prompt as the launch would build it, re-read whenever the
// key changes while `active` holds. Assembling it resolves every reference,
// which is not free, so a caller that shows it only on demand passes `active`.
export function useLaunchPromptPreview(taskId, refreshKey, active = () => true) {
  const loading = ref(false)
  const error = ref('')
  const preview = ref(null)
  let seq = 0

  async function load() {
    const mine = ++seq
    loading.value = true
    error.value = ''
    try {
      const body = await api.get(`/tasks/${taskId()}/prompt-preview`)
      if (mine === seq) preview.value = body
    } catch (e) {
      if (mine === seq) { preview.value = null; error.value = e?.message || String(e) }
    } finally {
      if (mine === seq) loading.value = false
    }
  }

  watch(() => [active(), taskId(), refreshKey()], ([on]) => {
    if (on) load()
  }, { immediate: true })

  return { loading, error, preview }
}
