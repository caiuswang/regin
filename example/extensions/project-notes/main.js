// Project notes: one markdown note per project, shown on the overview and in
// every feature of that project. Built on the host's Vue (`ctx.vue`) and
// primitives (`ctx.ui`); it bundles nothing of its own.
const KEY = 'notes'

export function activate(ctx) {
  const { h, ref, watch } = ctx.vue
  const { Button, MarkdownContent, Textarea } = ctx.ui

  // The note of the slot's project, re-read when that project changes.
  function useNote(props) {
    const text = ref('')
    const loaded = ref(false)
    const store = () => ctx.storageFor(props.project)
    watch(() => props.project, async () => {
      loaded.value = false
      text.value = (await store().get(KEY)) || ''
      loaded.value = true
    }, { immediate: true })
    return { text, loaded, save: value => store().set(KEY, value) }
  }

  const NotesPanel = {
    props: { project: { type: [Number, String], default: null } },
    setup(props) {
      const { text, loaded, save } = useNote(props)
      const draft = ref('')
      const saving = ref(false)
      watch(text, (value) => { draft.value = value }, { immediate: true })
      async function submit() {
        saving.value = true
        try {
          await save(draft.value)
          text.value = draft.value
        } finally {
          saving.value = false
        }
      }
      return () => h('section', { class: 'pl-panel', 'data-pl-part': 'panel', 'data-testid': 'project-notes-panel' }, [
        h('header', { class: 'pl-panel__head', 'data-pl-part': 'panel-head' },
          h('h2', { class: 'pl-panel__title', 'data-pl-part': 'panel-title' }, 'Project notes')),
        h('div', { style: 'padding: 0.75rem 1.1rem; display: grid; gap: 0.6rem' }, [
          h(Textarea, {
            modelValue: draft.value,
            'onUpdate:modelValue': (v) => { draft.value = v },
            rows: 4,
            disabled: !loaded.value,
            placeholder: 'Markdown notes for this project',
            'aria-label': 'Project notes',
            'data-testid': 'project-notes-input',
          }),
          h('div', null, h(Button, {
            size: 'sm', variant: 'primary',
            disabled: saving.value || draft.value === text.value,
            onClick: submit,
            'data-testid': 'project-notes-save',
          }, () => 'Save note')),
          text.value
            ? h(MarkdownContent, { markdown: text.value, 'data-testid': 'project-notes-preview' })
            : null,
        ]),
      ])
    },
  }

  const NotesSection = {
    props: { project: { type: [Number, String], default: null } },
    setup(props) {
      const { text, loaded } = useNote(props)
      return () => h('div', { 'data-testid': 'project-notes-section' }, !loaded.value
        ? null
        : text.value
          ? h(MarkdownContent, { markdown: text.value })
          : h('p', { style: 'font-size: 12.5px; color: var(--color-fg-muted)' },
            'No project notes yet. Write one on the overview.'))
    },
  }

  ctx.register.surface('panel', NotesPanel)
  ctx.register.surface('section', NotesSection)
}
