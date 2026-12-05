# Build your own workbench components

The workbench is an open extension host. Choose your own pages, boards and data;
regin does not prescribe a component catalog. Extensions are ordinary source
folders with a manifest and a self-contained JavaScript entry. The editor on
**Projects → Workbench** installs, enables, arranges and previews them.

## 安装源代码示例

`example/extensions/project-notes/` 是可直接安装的扩展示例。在项目的
**Workbench** 页打开 **Add your own components**，输入服务器上示例目录的绝对路径，
选择 **Install source**，审查代码权限后选择 **Enable for this scope**。保存布局后，
项目页面会按编辑器中的顺序显示已启用的组件。

安装会复制目录。通过 Git URL 安装时，仓库根目录须包含清单及其引用的构建产物。
重新安装相同扩展 ID 时，项目数据继续使用原来的存储。

## Extension shape

```yaml
schema: workbench-extension/v1
id: my-workspace
name: My workspace
version: 0.1.0
api: 1
entry: dist/main.js
contributes:
  surfaces:
    - {key: workspace, slot: nav, title: My workspace, export: Workspace}
    - {key: panel, slot: overview.panel, title: My summary, export: Summary}
```

The folder name must equal `id`. A `nav` or `pipeline.tab` surface opens its component at
`/x/<extension-id>/<key>`; use `page` for a routed surface without a navigation entry.
Surface keys must be unique within a manifest. Contribution ids are `<extension-id>.<key>`.
The same component can also appear in `pipeline.tab` or `feature.section`.

```js
export function activate(ctx) {
  const { h, ref, watch } = ctx.vue
  const Workspace = {
    props: { project: { type: [Number, String], default: null } },
    setup(props) {
      const text = ref('')
      const error = ref('')
      let issued = 0
      watch(() => props.project, async project => {
        const mine = ++issued
        text.value = ''
        try {
          const value = await ctx.storageFor(project).get('draft')
          if (mine === issued) text.value = value || ''
        } catch (e) { if (mine === issued) error.value = e.message }
      }, { immediate: true })
      return () => h('section', [
        h(ctx.ui.MarkdownContent, { markdown: text.value }),
        error.value ? h('p', { role: 'alert' }, error.value) : null,
      ])
    },
  }
  ctx.register.surface('workspace', Workspace)
}
```

Register each surface using its declared key, or export the component under the
manifest's `export` name. The full manifest validator is
`lib/workbench/manifest.py`; runtime behavior is in `frontend/src/workbench/runtime.js`.

## Host contract

Surface components receive their owning `project` prop. A `feature.section`
also receives the current feature ledger as an optional `feature` prop;
other slots pass `null`. Use that identity for feature context, not the shell filter.

| Member | Contract |
|---|---|
| `ctx.vue` | The host Vue runtime: `h`, `ref`, `computed`, `watch`, lifecycle hooks, etc. Do not bundle another Vue runtime. |
| `ctx.extensionId` | The installed extension id; use it when constructing links to its `/x/<id>/<surface>` pages. |
| `ctx.onBeforeNavigate(guard)` | Call during surface setup to guard router leave/update navigation. Return `false` to keep an unsaved draft on screen; registrations follow the surface lifecycle. |
| `ctx.ui` | `Button`, `Card`, `Icon`, `Input`, `Textarea`, `MarkdownContent`, `MarkdownEditor`, `FeaturePicker`. Their props and slots are defined in `frontend/src/components/`. |
| `ctx.api.get(path)` | Authenticated GET under `/api`; use `/pipeline/overview?project=ID` for project summaries, or another read endpoint. Errors reject. |
| `ctx.api.post(path, body)` | Authenticated POST under `/api`; refused writes reject. The viewer's permissions apply. |
| `ctx.storageFor(project)` | Extension-and-project-scoped `get(key)`, `set(key, value)`, `list()`. Unset keys return `null`; writes require editor/admin. A value is JSON, at most 256 KiB. |
| `ctx.storage` | Same storage for the shell's current project. Use `storageFor(props.project)` in surface components. |
| `ctx.project` | Readonly ref with current shell project `{id, name}`; a surface's `project` prop is authoritative for its own storage and queries. |
| `ctx.register.surface(key, component)` | Bind a declared surface to a Vue component. |
| `ctx.register.command(key, fn)` | Bind a manifest-declared command to the command palette. |

## Build contract

| Rule | Why |
|---|---|
| Emit one self-contained ESM entry | The runtime fetches with authentication and imports a blob URL; relative/bare module imports cannot resolve from that blob. Bundle local source modules into the entry. |
| Receive Vue and UI through `activate(ctx)` | Keeps one reactive runtime and the same UI primitives as regin. |
| Use existing `--color-*` and `--radius-*` CSS variables | Components follow the app's light/dark theme. |
| Capture the project and ignore stale asynchronous completions | Switching projects must not display the previous project's data or write a draft to the next project. |
| Persist on explicit actions | A preview may mount a real component. Mounting should read data, never create or overwrite it. |
| Surface permission and network failures | A viewer can read components but cannot persist changes. |

## Preview and trust

| Condition | Result |
|---|---|
| Layout edited | Preview changes immediately; shell layout changes only after Save. Discard restores the stored arrangement. |
| Core overview panel previewed | Uses real project data with interactions disabled. |
| Extension previewed | Runs the real component, including its controls and explicit data writes. Layout draft isolation does not undo extension data edits. |
| Feature section previewed | Shows arrangement and default fold state; a real feature supplies its content outside the editor. |
| Source installed through UI/CLI | Copied into the user extension location, trusted by the administrator's installation choice, initially disabled. Trusted code has the signed-in user's full access. |
| Repo extension discovered | Enablement and fingerprint trust are separate; review and trust before code runs. Changed code requires trust again. |
| Page opened with `?safe=1` | No extension code loads for that page's lifetime. |

A source extension is not sandboxed. Only install reviewed code. Hiding a
component changes presentation; it does not revoke API access.
