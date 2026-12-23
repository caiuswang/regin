import hljs from 'highlight.js/lib/common'

const EXT_TO_LANG = {
  js: 'javascript', cjs: 'javascript', mjs: 'javascript', jsx: 'javascript',
  ts: 'typescript', tsx: 'typescript',
  py: 'python', pyi: 'python',
  rb: 'ruby', go: 'go', rs: 'rust',
  java: 'java', kt: 'kotlin', scala: 'scala', swift: 'swift',
  c: 'c', h: 'c', cpp: 'cpp', cc: 'cpp', cxx: 'cpp', hpp: 'cpp',
  cs: 'csharp', php: 'php',
  sh: 'bash', bash: 'bash', zsh: 'bash', fish: 'bash',
  yaml: 'yaml', yml: 'yaml',
  json: 'json', json5: 'json',
  toml: 'ini', ini: 'ini',
  html: 'xml', htm: 'xml', xml: 'xml', svg: 'xml',
  css: 'css', scss: 'scss', less: 'less',
  md: 'markdown', markdown: 'markdown',
  sql: 'sql',
  dockerfile: 'dockerfile',
  makefile: 'makefile', mk: 'makefile',
}

export function diffLanguage(filePath, diff) {
  const name = filePath.split('/').pop().toLowerCase()
  const ext = name.slice(name.lastIndexOf('.') + 1)
  const id = EXT_TO_LANG[ext]
  if (id && hljs.getLanguage(id)) return id
  const sample = diff.split('\n')
    .filter(line => /^[+ -]/.test(line))
    .map(line => line.slice(1)).join('\n')
  if (sample.length < 5) return null
  try {
    return hljs.highlightAuto(sample).language || null
  } catch {
    return null
  }
}
