// `hourCycle: 'h23'` everywhere a clock time shows: the English UI has always
// printed 24-hour times ("Sep 1, 20:30"), which `en` alone would turn into
// "08:30 PM".
const dateFormats = {
  short: { year: 'numeric', month: 'short', day: 'numeric' },
  long: { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' },
  time: { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' },
  day: { month: 'short', day: 'numeric' },
  seconds: { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' },
  stamp: { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' },
  month_year: { year: 'numeric', month: 'long' },
  weekday_narrow: { weekday: 'narrow' },
}

const numberFormats = {
  decimal: { style: 'decimal', maximumFractionDigits: 2 },
  percent: { style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1 },
  usd: { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2 },
  usd_whole: { style: 'currency', currency: 'USD', minimumFractionDigits: 0, maximumFractionDigits: 0 },
}

export const datetimeFormats = {
  en: dateFormats,
  'zh-CN': dateFormats,
}

export const numberFormatsByLocale = {
  en: numberFormats,
  'zh-CN': numberFormats,
}
