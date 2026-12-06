<script setup>
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Dialog from '../ui/Dialog.vue'
import Textarea from '../ui/Textarea.vue'

const props = defineProps({ traceId: { type: String, required: true } })
const { t } = useI18n()
const open = ref(false)
const busy = ref(false)
const error = ref('')
const prompt = ref('')
const state = ref({})
const path = computed(() => `/sessions/${encodeURIComponent(props.traceId)}/external-codex-takeover`)
const canEdit = ['admin', 'editor'].includes(api.getStoredUser()?.role)
const label = key => t(`misc.codex_takeover.${key}`)

async function apply(operation, next = result => result) {
  busy.value = true
  error.value = ''
  try {
    const result = await operation()
    if (result.ok === false) {
      error.value = result.msg
      return
    }
    state.value = next(result)
  } catch (failure) {
    error.value = failure.message || label('failed')
  } finally {
    busy.value = false
  }
}

function show(value) {
  open.value = value
  if (value) apply(() => api.get(path.value))
}

function prepare() {
  return apply(() => api.post(`${path.value}/prepare`))
}

function send() {
  const { generation, ticket } = state.value
  const text = prompt.value.trim()
  return apply(
    () => generation
      ? api.post(`${path.value}/turn`, { generation, prompt: text })
      : api.post(path.value, { confirmed: true, ticket, prompt: text }),
    result => {
      prompt.value = ''
      open.value = false
      return result
    },
  )
}

function release() {
  return apply(() => api.del(path.value, { generation: state.value.generation }), () => ({}))
}
</script>

<template>
  <Dialog v-if="canEdit" :open="open" :title="label('title')" @update:open="show">
    <template #trigger>
      <Button size="sm" variant="secondary" class="mb-3 self-start focus-visible:ring-2">{{ label('title') }}</Button>
    </template>
    <div class="grid gap-3 text-sm">
      <p>{{ label(state.generation ? 'connected' : state.ticket ? 'prepared' : 'instructions') }}</p>
      <label v-if="state.ticket || state.generation" class="grid gap-2">
        {{ label('prompt') }}
        <Textarea v-model="prompt" :disabled="busy" />
      </label>
      <p v-if="error" role="alert">{{ error }}</p>
    </div>
    <template #footer>
      <Button v-if="state.generation" size="sm" variant="secondary" class="focus-visible:ring-2" :disabled="busy" @click="release">
        {{ label('release') }}
      </Button>
      <Button v-if="state.ticket || state.generation" size="sm" class="focus-visible:ring-2" :disabled="busy || !prompt.trim()" @click="send">
        {{ label(state.generation ? 'send' : 'confirm') }}
      </Button>
      <Button v-else size="sm" class="focus-visible:ring-2" :disabled="busy" @click="prepare">{{ label('prepare') }}</Button>
    </template>
  </Dialog>
</template>
