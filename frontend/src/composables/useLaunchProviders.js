import { computed } from 'vue'
import { formatter } from '../i18n/active.js'
import {
  declares, effortChoices, modelEntry, modelIds, permissionChoices,
} from '../utils/launchVocabulary.js'

export { declares }

// Sentinel for "not one of the offered aliases". The launch routes accept any
// model string, so an operator pinning an exact id must stay able to say so —
// the menu decides what is one tap away, not what is legal.
export const CUSTOM_MODEL = '__custom__'

// D1 of #140: a launch that names no provider runs on claude, whatever the
// install's active provider is.
export const DEFAULT_PROVIDER = 'claude'

export function launchDeclared(row, mode) {
  return !row || row.launch_modes.includes(mode)
}

// Named for what it does (defer to the install) rather than "default", which
// the CLI also has as a real value — and naming the configured one, so an
// operator can tell whether picking something changed anything.
export function deferOption(configured, noun) {
  return {
    value: '',
    get label() {
      return configured
        ? formatter().t('common.launch.use_server_setting_of', { configured })
        : formatter().t('common.launch.noun_default', { noun })
    },
  }
}

/**
 * useLaunchProviders — the provider half of `/agent-runs/launch-options`,
 * shared by every form that starts an agent (the task arm sheets and the
 * /live launch sheet), so a provider is offered, labelled and given models
 * the same way wherever a run is launched.
 *
 * `options` is the ref the form loaded launch-options into.
 */
export function useLaunchProviders(options) {
  const providers = computed(() => options.value?.providers || [])

  function providerRow(id) {
    return providers.value.find(p => p.id === (id || DEFAULT_PROVIDER)) || null
  }

  // A provider whose CLI is not on PATH stays listed, disabled, naming the
  // binary — the operator learns what to install instead of wondering why
  // kimi is not offered.
  const providerOptions = computed(() => providers.value.map(p => ({
    value: p.id,
    label: p.available
      ? p.display_name
      : formatter().t('common.launch.not_on_path', { name: p.display_name, binary: p.binary || p.id }),
    disabled: !p.available,
  })))

  function providerModels(id) {
    const row = providerRow(id)
    return row ? modelIds(row) : options.value?.models || []
  }

  function modelOptions(id) {
    const row = providerRow(id)
    const configured = row ? row.default_model : options.value?.default_model
    const models = row
      ? row.models.map(m => ({ value: m.id, label: m.label || m.id }))
      : (options.value?.models || []).map(m => ({ value: m, label: m }))
    return [
      deferOption(configured, 'CLI'),
      ...models,
      { value: CUSTOM_MODEL, get label() { return formatter().t('common.launch.custom_model') } },
    ]
  }

  // The efforts the chosen model takes, its own default named in the sentinel.
  function effortOptions(id, model) {
    const row = providerRow(id)
    const values = row ? effortChoices(row, model) : options.value?.efforts || []
    const configured = row ? modelEntry(row, model)?.default_effort : options.value?.default_effort
    return [
      deferOption(configured, 'CLI'),
      ...values.map(e => ({ value: e, label: e })),
    ]
  }

  function permissionModes(id) {
    const row = providerRow(id)
    return row ? permissionChoices(row) : options.value?.permission_modes || []
  }

  function defaultPermissionMode(id) {
    const row = providerRow(id)
    return (row ? row.default_permission_mode : options.value?.default_permission_mode) || 'default'
  }

  return {
    providers, providerRow, providerOptions, providerModels, modelOptions,
    effortOptions, permissionModes, defaultPermissionMode,
  }
}
