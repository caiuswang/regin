// The R5 matrix: which verbs a defect offers, by its place on the two axes
// (`status` × triage). One table, so the row menu, the list page and the tests
// read the same answer.

export function defectState(d) {
  if (d.status === 'closed') return d.triage_state === 'declined' ? 'declined' : 'closed'
  if (d.feature_id) return 'attributed'
  return d.queue_position === 'snoozed' ? 'snoozed' : 'untriaged'
}

export const PRIMARY = {
  untriaged: 'attribute',
  snoozed: 'unsnooze',
  attributed: 'close',
  declined: 'restore',
  closed: 'reopen',
}

// Kept short on purpose: the symptom is edited by clicking it, and folding
// duplicates is one verb (Merge, from the duplicate's side), not two.
export const MENU = {
  untriaged: ['attribute', 'merge', 'decline', 'snooze', 'attach'],
  snoozed: ['unsnooze', 'attribute', 'merge', 'decline'],
  attributed: ['attribute', 'close', 'fix_create', 'fix_link', 'fix_clear',
               'merge', 'attach'],
  declined: ['restore'],
  closed: ['reopen'],
}

// The groups a separator is drawn between in the menu.
export const GROUP = {
  attribute: 0, unsnooze: 0, restore: 0, reopen: 0, close: 0,
  decline: 0, snooze: 0,
  fix_create: 1, fix_link: 1, fix_clear: 1,
  merge: 2,
  attach: 3,
}

// The feature workbench's row (F185 "缺陷行"): every verb the state allows is
// drawn on the row, none behind a menu. Snooze is offered only where the
// server takes it — an attributed defect has left the queue it would be held
// out of — and a declined report is restored, not reopened, because reopening
// bumps the round its feature keeps for good. Close is not a row verb here.
export function rowVerbs(d) {
  if (d.status === 'closed') {
    return [d.triage_state === 'declined' ? 'restore' : 'reopen', 'attribute', 'attach']
  }
  if (d.queue_position === 'snoozed') return ['unsnooze', 'attribute', 'attach']
  return [
    ...(d.fix_task_id ? ['fix_clear', 'fix_move'] : ['fix_link']),
    ...(d.feature_id ? [] : ['snooze']),
    'merge', 'decline', 'attribute', 'attach',
  ]
}
