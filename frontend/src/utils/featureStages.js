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
