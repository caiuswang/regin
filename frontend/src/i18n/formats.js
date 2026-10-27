const dateFormats = {
  short: { year: 'numeric', month: 'short', day: 'numeric' },
  long: { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' },
  time: { hour: '2-digit', minute: '2-digit' },
  day: { month: 'short', day: 'numeric' },
}

const numberFormats = {
  decimal: { style: 'decimal', maximumFractionDigits: 2 },
  percent: { style: 'percent', maximumFractionDigits: 1 },
  usd: { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 2 },
}

export const datetimeFormats = {
  en: dateFormats,
  'zh-CN': dateFormats,
}

export const numberFormatsByLocale = {
  en: numberFormats,
  'zh-CN': numberFormats,
}
