// A feature's stage → its message key: the one table the stage tabs (classic
// and pixel) and the stage bar read. `''` is the All tab.
export const STAGE_LABEL_KEYS = {
  '': 'pipeline.stage.all',
  spec: 'pipeline.stage.spec',
  building: 'pipeline.stage.building',
  shipped: 'pipeline.stage.shipped',
  escaped: 'pipeline.stage.escaped',
}

export function stageLabelKey(stage) {
  return STAGE_LABEL_KEYS[stage] || null
}

// A stage as the lowercase word a track, a row or a badge prints beside it —
// a second table because the tab labels are title-case nouns. A stage outside
// the table (abandoned) has no key, and the caller prints the raw value.
export const STAGE_WORD_KEYS = {
  spec: 'pipeline.stage_word.spec',
  building: 'pipeline.stage_word.building',
  shipped: 'pipeline.stage_word.shipped',
  escaped: 'pipeline.stage_word.escaped',
}

export function stageWordKey(stage) {
  return STAGE_WORD_KEYS[stage] || null
}

export function stageWord(stage, t) {
  const key = stageWordKey(stage)
  return key ? t(key) : stage
}
