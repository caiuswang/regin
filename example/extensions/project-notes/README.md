# project-notes — a sample workbench extension

One markdown note per project, kept in the extension's own store
(`ctx.storageFor(project)`), shown as an **Overview** panel you edit and as a
read-only **feature section** on every feature of that project.

It also carries one of each data contribution:

| Kind | Key | What applying it does |
|---|---|---|
| layout preset | `notes-first` | copies a layout putting the note first into the project |
| stage template | `design-review` | copies a `spec`-role stage, prompt included, into the project |
| theme | `paper` | adds `project-notes.paper` to the pipeline theme picker |

Install, enable and (for the theme) nothing else — a user-location extension
is trusted by being there:

```bash
regin extension install example/extensions/project-notes
regin extension enable project-notes --project <id>
regin extension apply-preset project-notes notes-first --project <id>
regin extension apply-stage project-notes design-review --project <id>
```
