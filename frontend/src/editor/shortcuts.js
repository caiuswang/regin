// The keys the editor answers to, as the head's Shortcuts list shows them.
// The bindings themselves are Tiptap's and `extensions.js`'s; this only names
// them, by an `id` the list keys its `misc.shortcuts_popover.action.*` text
// off. A chord is a list of keys, `Mod` being ⌘ on a Mac and Ctrl elsewhere;
// a row with several chords lists them in the order the action names them,
// apart by ` / ` — or by `joiner` where a key is itself `/`.
//
// No ProseMirror here: the list is on the page before the rich face loads.

export const SHORTCUTS = [
  { id: 'marks',
    chords: [['Mod', 'B'], ['Mod', 'I'], ['Mod', 'Shift', 'S'], ['Mod', 'E']] },
  { id: 'link', chords: [['Mod', 'K']] },
  { id: 'heading', chords: [['Mod', 'Alt', '1'], ['Mod', 'Alt', '4']], range: true },
  { id: 'lists',
    chords: [['Mod', 'Shift', '8'], ['Mod', 'Shift', '7'], ['Mod', 'Shift', '9']] },
  { id: 'quote_code', chords: [['Mod', 'Shift', 'B'], ['Mod', 'Alt', 'C']] },
  { id: 'line_break', chords: [['Shift', 'Enter']] },
  { id: 'save', chords: [['Mod', 'Enter']] },
  { id: 'focus', chords: [['Mod', 'Shift', 'F'], ['Esc']] },
  { id: 'slash_ref', chords: [['/'], ['@']], joiner: ' · ' },
]

const MAC = { Mod: '⌘', Alt: '⌥', Shift: '⇧' }
const OTHER = { Mod: 'Ctrl', Alt: 'Alt', Shift: 'Shift' }

export function isMac(platform = globalThis.navigator?.platform ?? '') {
  return /mac|iphone|ipad|ipod/i.test(platform)
}

export function chordLabel(chord, mac) {
  const names = mac ? MAC : OTHER
  const keys = chord.map((key) => names[key] ?? key)
  return mac ? keys.join('') : keys.join('+')
}

export function shortcutLabel(row, mac) {
  const labels = row.chords.map((chord) => chordLabel(chord, mac))
  return labels.join(row.range ? ' … ' : row.joiner ?? ' / ')
}
