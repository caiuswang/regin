// Every artifact below is real output from regin running on its own repo —
// nothing invented. The Workbench artifact is the Pixel theme's feature (F139,
// shipped 2026-10-07); the Runs artifact is this website's own feature (F153,
// 2026-10-09); the trace numbers and the hook refusal are from
// the session that built the first version of the site (trace 3b3adbbc,
// 2026-07-16). The numbers are dated snapshots, copied from the prototype.

import taskgraphShot from '../../assets/shots/pixel/taskgraph.webp'
import taskboardShot from '../../assets/shots/pixel/taskboard.webp'
import traceShot from '../../assets/shots/pixel/trace.webp'
import handlersShot from '../../assets/shots/pixel/handlers.webp'

// The hero's loop tiles, one per layer, in the order you meet them.
export const LAYERS = [
  {
    name: '工作台',
    code: '1-1',
    verb: 'SPEC',
    anchor: 'workbench',
    to: '/pipeline',
    summary: '功能带着规格和验收测试，切分成任务，以完成声明收尾。',
  },
  {
    name: '运行',
    code: '1-2',
    verb: 'RUN',
    anchor: 'runs',
    to: '/runs',
    summary: '在 Claude Code、Kimi 或 CodeBuddy 上启动任务，实时跟进，随时引导或停止。',
  },
  {
    name: '可观测',
    code: '1-3',
    verb: 'WATCH',
    anchor: 'observability',
    to: '/dashboard',
    summary: '每个会话都有追踪：工具调用、编辑、token、时间、成本。',
  },
  {
    name: '引导',
    code: '1-4',
    verb: 'COUNT',
    anchor: 'guidance',
    to: '/guidance',
    summary: '由 hooks 强制执行的规则与记忆，让智能体始终贴合规格。',
  },
]

// A HUD stat is a run of segments; a `[text, tone]` pair is a bold value.
// A pre line is a run of segments; a `[text, tone]` pair is coloured.
export const PILLARS = [
  {
    layer: '工作台',
    hud: 'WORKBENCH · SPEC',
    stats: [
      ['F139 ROUNDS ', ['1', 'green']],
      ['ESCAPES ', ['0', 'green']],
      ['COST ', ['$140.43', 'ink']],
      ['TIME ', ['7H17M', 'ink']],
    ],
    title: '功能是一行记录，完成是一项声明。',
    body: '规格写在功能行上，验收项就是具名测试，再切分成切片，变成带依赖关系的任务。完成声明之后发现的任何问题，都作为缺陷记到该功能名下。得分是 **rounds-to-done（完成轮数）**——只从声明的事件中计数，从不推断。',
    pre: [
      [['$ ', 'dim'], 'regin feature ledger 139'],
      ['#139  重新设计Pipeline操作界面-游戏像素风格'],
      [['shipped  rounds=1  open_defects=0  escapes=0', 'green']],
      ['  completed and never walked back'],
      [''],
      ['cost (upper bound)  $140.43 across 28 sessions'],
      ['work time  7h 17m'],
      ['human prompts  0 across 0 human sessions'],
    ],
    caption: '构建仪表盘 Pixel 主题的那个功能的台账：经历 15 个切片、12 个缺陷，一次发布，从未回退。',
    link: { to: '/pipeline', label: '流水线如何运作 →' },
    shot: {
      src: taskgraphShot,
      alt: '限定在功能 #139 的任务图：切片 S1 到 S7 作为任务全部完成，由依赖边相连。',
      cap: '任务日志 · F139 的切片构成的任务图',
    },
  },
  {
    layer: '运行',
    hud: 'RUNS · RUN',
    stats: [
      ['DONE ', ['1', 'green']],
      ['RUNNING ', ['2', 'ink']],
      ['ARMED ', ['2', 'gold']],
      ['AGENTS ', ['CLAUDE · KIMI · CODEBUDDY', 'ink']],
    ],
    title: '启动运行，然后引导它。',
    body: '为任务装配 provider、模型和启动方式，然后在仪表盘上启动——Claude 走 Agent SDK，Kimi 或 CodeBuddy 走 ACP 或 tmux。**/live** 跟进每个会话：它在做什么、卡在哪个问题上，并提供引导和停止。智能体把进展汇报到收件箱。',
    pre: [
      [['$ ', 'dim'], 'regin task list --status ""'],
      ['#473   ', ['armed  ', 'gold'], '   spec   S5 — integrate + verify'],
      ['#472   ', ['armed  ', 'gold'], '   spec   S4 — Website Pipeline + Runs pages'],
      ['#471   ', ['running', 'ink'], '   spec   S3 — Website copy + IA'],
      ['#470   ', ['running', 'ink'], '   spec   S2 — Setup + CLI reference'],
      ['#469   ', ['done   ', 'green'], '   spec   S1 — Positioning text'],
    ],
    caption: '本网站自己的功能，2026-10-09：S2 和 S3 并行运行，S4 和 S5 在等待各自的依赖。',
    link: { to: '/runs', label: '运行如何启动 →' },
    shot: {
      src: taskboardShot,
      alt: 'Pixel 主题下的流水线任务看板：想法、已装配、运行中、已完成四列，其中两个实时运行可以观看或停止。',
      cap: '任务日志 · 想法 → 已装配 → 运行中 → 已完成',
    },
  },
  {
    layer: '可观测',
    hud: 'OBSERVABILITY · WATCH',
    stats: [
      ['TRACE ', ['3B3ADBBC', 'ink'], ' · TURN ', ['8', 'ink']],
    ],
    title: '会话查看器，而不是终端回滚。',
    body: 'hooks 和转录记录早已产出你需要的一切——只是终端把它压平了。regin 把这条流摄入为 span，可按工具、智能体和阶段筛选，逐轮回放，并汇总为 token、成本和时间归因。',
    tiles: [
      { label: 'SPANS', value: '552' },
      { label: 'TOOLS', value: '16' },
    ],
    meter: { label: '可归因到工具的成本', part: 5.59, whole: 55.14 },
    caption: '第一次构建网站的会话，第 8 轮。关键在于这个拆分：$5.59 可追溯到具体的工具调用，其余是共享上下文。',
    link: { to: '/dashboard', label: '采集如何运作 →' },
    shot: {
      src: traceShot,
      alt: '一个会话追踪：span、时长、上下文峰值、token、成本和轮数，以及横跨八条提示的活动时间线。',
      cap: '会话追踪 · 逐轮回放',
    },
  },
  {
    layer: '引导',
    hud: 'GUIDANCE · COUNT',
    stats: [
      ['VIOLATIONS ', ['2', 'gold']],
      ['FIXED ', ['SAME TURN', 'green']],
    ],
    title: '智能体越不过去的规则。',
    body: '写成文字的约定，下一个会话就忘了。模式和 skills 在智能体动手之前告诉它怎么做；规则引擎运行在 hooks 里，每次编辑都在进行中受检，并在同一轮内被推回到规格上。新会话触及相同领域时，会召回过往会话的经验。',
    pre: [
      [['PostToolUse ▸ rule-check:', 'dim'], ['2 violation(s) in SiteHeader.vue', 'gold']],
      ['- focus_visible_styling_coverage (warn):'],
      ['  interactive element at line 15'],
      ['  lacks focus-visible styling'],
      ['- prefer_button_primitive (warn):'],
      ['  use the <Button> primitive, not a raw <button>'],
      [['Fix these before claiming the edit is complete.', 'ink']],
    ],
    caption: '来自构建本站第一版的那个会话的一次真实拦截——智能体必须先修好这两处才能继续。',
    link: { to: '/guidance', label: '模式、规则与记忆 →' },
    shot: {
      src: handlersShot,
      alt: '设置 → Claude Code 的 Hook 处理器：46 个处理器及其事件、类型（gate、trace、enrich）和启用状态。',
      cap: '46 个 HOOK 处理器 · GATE · TRACE · ENRICH',
    },
  },
]
