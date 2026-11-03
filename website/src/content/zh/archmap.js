// The Architecture diagram: regin's four layers as bands of parts, the agent
// they wrap, the server under all of them, and flows that light a path through
// them. Mirrors ARCHITECTURE.md "How It Works" and regin-plugin/README.md.

export const YOU = {
  id: 'you', name: '你', sub: '浏览器 · 手机',
  detail: '操作者。流水线概览是首页，/live 引导运行中的会话，/trace 回放会话，收件箱汇总智能体的汇报。',
}

export const AGENT = {
  id: 'agent', name: '你的智能体', sub: '你正在用的编码智能体',
  providers: ['Claude Code', 'Kimi Code', 'CodeBuddy Code'],
  detail: '你正在用的编码智能体，在切片的分支上工作：目前支持 Claude Code、Kimi Code 和 CodeBuddy Code，WorkBuddy 也可追踪。每一个都是 lib/providers 中的一个 provider 适配器，所以接入下一个智能体只需写适配器，而不必重写。regin 包裹智能体，而不是取代它。',
}

export const SERVE = {
  id: 'serve', name: 'regin serve', sub: 'Flask JSON API · SQLite db/regin.db · Vue SPA',
  detail: '一个 API，一个存储——功能、任务、缺陷、仓库、模式、追踪——由 Vue SPA 渲染。每一层都在这里读写；智能体记忆有自己单独的数据库。',
}

export const BANDS = [
  { id: 'workbench', name: '工作台', role: '承载工作', parts: [
    { id: 'features', name: '功能', sub: '规格在行上 · 事件日志',
      detail: '功能把规格写在自己这一行上：意图、设计、Gherkin 验收、切片表。阶段和 rounds-to-done（完成轮数）都是对只追加事件日志的查询。工作区把这一切限定在一个项目内。' },
    { id: 'dag', name: '任务 DAG', sub: '切片 → 任务 · requires / after',
      detail: 'slice-check、tail 和 transcribe 把切片表转成带依赖边的任务。一次运行结束后，会释放等待它的任务。' },
    { id: 'defects', name: '缺陷', sub: '归咎于某次发布 · 带检查关闭',
      detail: '任何问题都声明在功能名下。发布之后声明的缺陷是一次逃逸，要多花一轮；关闭缺陷时要写明本该发现它的那项检查。' },
  ] },
  { id: 'runs', name: '运行', role: '启动与引导', port: '启动 · 引导', parts: [
    { id: 'runctl', name: '运行控制', sub: '装配 · Agent SDK · ACP · tmux',
      detail: '装配一个就绪任务时，选定 provider、worktree 和 skills。Claude Code 在 regin serve 内通过 Agent SDK 运行；Kimi Code 和 CodeBuddy Code 走 ACP；任何一个都可以跑在 tmux 窗格里。没有声明启动方式的 provider 无法装配。运行以智能体自己报告的 task finish 作为结束。' },
    { id: 'bridge', name: '智能体桥接', sub: '/live · mod 通道 · tmux',
      detail: '把你的消息送进实时会话——有 regin-bridge mod 通道时走通道，否则以受保护的按键输入送进它的 tmux 窗格。提问和权限请求都在 /live 上回答。' },
    { id: 'mcp', name: 'regin MCP', sub: 'send_to_user · 流水线工具',
      detail: '一个面向任何智能体的 MCP 服务器：send_to_user 用于进展、经验和阻塞汇报，另有功能、任务和缺陷工具——让智能体自己读写流水线。' },
  ] },
  { id: 'observe', name: '可观测', role: '记录发生了什么', port: 'hooks · mods', parts: [
    { id: 'hooks', name: 'hook_manager', sub: '每个 hook 事件一个分发器',
      detail: '智能体触发的每个 hook 事件——Claude Code、Kimi、CodeBuddy、WorkBuddy——都从这里进入；它运行每个已注册的处理器并合并它们的结果。追踪、规则闸门和记忆注入都建立在它之上。' },
    { id: 'mods', name: 'Mods', sub: 'regin-plugin · 血缘 · 裁决',
      detail: 'regin 自带的 Claude Code 插件，因此仅适用于 Claude Code 会话：bridge、permit、lineage、meter、band、compact、ask、attribution。它们汇报 hook 不携带的信息——子智能体血缘、权限裁决、速率限制、运行所处阶段。' },
    { id: 'trace', name: '追踪', sub: 'span · 轮次 · 成本 · 评分',
      detail: 'hook 事件和 SDK 消息投影到同一种 span 结构上。span 只追加；去重和排序在读取时完成。轮次、token、成本和事后评分都由它们汇总而来。' },
  ] },
  { id: 'guide', name: '引导', role: '塑造它的行为', port: 'skills · 规则 · 召回', parts: [
    { id: 'skills', name: 'Skills', sub: '模式 → provider skills',
      detail: '模式是操作指南；提升之后，会部署到 provider 的 skills 目录，只在触发条件匹配时加载。' },
    { id: 'rules', name: '规则引擎', sub: 'GritQL · Radon · bundles',
      detail: '强制执行的那一半，位于 PostToolUse：GritQL 结构规则、Radon 复杂度、规则包（例如本站的 Vue/CSS 约定）。违规会反馈给智能体。' },
    { id: 'memory', name: '记忆', sub: '经验 · 独立数据库 · 召回',
      detail: '经验存放在独立的 SQLite 数据库中：从 send_to_user 捕获，离线整合，过时即被取代，注入到匹配的提示中。' },
  ] },
]

export const PARTS = Object.fromEntries([YOU, AGENT, SERVE, ...BANDS.flatMap((b) => b.parts.map((p) => ({ ...p, band: b.id })))]
  .map((p) => [p.id, p]))

export const FLOWS = [
  { id: 'launch', name: '启动任务', steps: [
    ['you', '你在流水线概览上装配一个就绪任务。'],
    ['dag', '它依赖的一切都已完成，于是它离开 DAG。'],
    ['runctl', 'provider、worktree 和 skills 设定完毕，运行启动。'],
    ['agent', '智能体在切片的分支上开工。'],
  ] },
  { id: 'watch', name: '观察它工作', steps: [
    ['agent', '每次工具调用都会触发一个 hook 事件。'],
    ['hooks', 'hook_manager 运行每个处理器并合并结果。'],
    ['trace', '事件落为一个 span——只追加，读取时合并。'],
  ] },
  { id: 'mods', name: 'Mods 汇报', steps: [
    ['agent', '有些信息永远到不了 hook：谁派生了子智能体，某次调用为何被放行。'],
    ['mods', 'regin 的 mods 把它们交过来。'],
    ['trace', '它们落在同一批 span 上。'],
  ] },
  { id: 'steer', name: '用手机引导', steps: [
    ['you', '你在 /live 上输入一条追问。'],
    ['bridge', '桥接负责送达：优先走 mod 通道，否则用 tmux 按键输入。'],
    ['agent', '智能体把它当作下一条提示。'],
  ] },
  { id: 'guard', name: '守住一次编辑', steps: [
    ['agent', '智能体编辑一个文件。'],
    ['hooks', 'PostToolUse 触发。'],
    ['rules', 'GritQL、Radon 和规则包检查这次编辑。'],
    ['agent', '违规作为反馈返回，智能体随即修复。'],
  ] },
  { id: 'recall', name: '召回一条经验', steps: [
    ['agent', '你给智能体发一条提示。'],
    ['hooks', 'UserPromptSubmit 触发。'],
    ['memory', '匹配的经验被排序并选出。'],
    ['agent', '它们作为召回的经验随提示一起送入。'],
  ] },
  { id: 'skills', name: '加载一个 skill', steps: [
    ['skills', '一个已提升的模式放在 provider 的 skills 目录里。'],
    ['agent', '当触发条件与任务匹配时，智能体加载它。'],
  ] },
  { id: 'report', name: '回报', steps: [
    ['agent', '智能体调用 send_to_user，然后调用 task finish。'],
    ['mcp', 'regin MCP 服务器接收这两者。'],
    ['dag', '运行结束；等待它的任务被释放。'],
    ['you', '消息到达你的收件箱——紧急时还会推送到 Telegram、飞书或 webhook。'],
  ] },
  { id: 'ship', name: '发布与计数', steps: [
    ['you', '你执行 feature ship：完成声明。'],
    ['features', 'shipped 被追加到功能的事件日志。'],
    ['defects', '之后声明的缺陷是一次逃逸：多一轮。'],
    ['dag', '它的修复任务加入 DAG，循环再跑一遍。'],
  ] },
]
