// The Pipeline quest map — Chinese copy; MAP and ROADS are shared with the English module.

export { MAP, ROADS } from '../quest.js'

export const LEVELS = [
  {
    id: 'spec', code: '1-1', name: '规格', kind: 'house', roof: 'green', x: 4, y: 4,
    detail: '功能是一行记录。规格写在这一行上：意图、设计图、Gherkin 验收测试和切片表。每个场景都是一个具名测试，构建前为红。',
  },
  {
    id: 'slice', code: '1-2', name: '切片', kind: 'house', roof: 'deep', x: 11, y: 4,
    detail: 'regin task slice-check 拒绝没有可证伪验收项的切片表；tail 追加 integrate → migrate → verify。',
  },
  {
    id: 'transcribe', code: '1-3', name: '转录', kind: 'library', roof: 'soft', x: 18, y: 4,
    detail: 'transcribe 把每一行切片转录为带依赖边的任务。只有上游为空的任务一开始就是就绪状态。',
  },
  {
    id: 'arm', code: '1-4', name: '装配', kind: 'tower', x: 25, y: 4,
    detail: '装配由人来做：选定 provider——Claude Code 走 Agent SDK，Kimi 或 CodeBuddy 走 ACP，任何一个都可以跑在 tmux 窗格里——以及 worktree 和本次运行加载的 skills。',
  },
  {
    id: 'run', code: '1-5', name: '运行', kind: 'forge', roof: 'deep', x: 25, y: 10,
    detail: '运行是一个可以引导或停止的实时会话。它向收件箱汇报，并留下完整的追踪。运行结束后，等待它的任务随即释放。',
  },
  {
    id: 'finish', code: '1-6', name: '完成', kind: 'chest', x: 17, y: 10,
    detail: '由智能体自己报告 task finish；没有报告就结束的会话记为失败。运行完成不等于功能完成。',
  },
  {
    id: 'ship', code: '1-7', name: '发布', kind: 'castle', x: 8, y: 10,
    detail: 'regin feature ship 是操作者的完成声明。得分是 rounds-to-done（完成轮数），只根据已声明的事件计算。',
  },
  {
    id: 'defect', code: 'BOSS', name: '缺陷', kind: 'cave', x: 8, y: 15,
    detail: '发布之后才声明的缺陷就是一次逃逸：它归咎于那次发布，并让功能退回一轮。',
  },
  {
    id: 'fix', code: '1-8', name: '修复', kind: 'smithy', roof: 'gold', x: 17, y: 15,
    detail: '由修复任务来修。关闭缺陷时必须写明本该发现它的那项检查。',
  },
]

export const QUEST = [
  { log: 'specced', say: ['spec', '一行新的功能记录。规格已写好，任务开始。'] },
  { walk: 'slice', say: ['slice', 'slice-check：没有问题。每个验收项都只有一个负责切片。'] },
  { walk: 'transcribe', say: ['transcribe', '切片变成带依赖边的任务。'] },
  { walk: 'arm', say: ['arm', '已装配：provider、worktree 和 skills 由人选定。'] },
  { walk: 'run', log: 'build_started', say: ['run', '运行开始。每次工具调用都记入追踪。'] },
  { walk: 'finish', chest: true, say: ['finish', 'task finish——智能体报告自己的结果。'] },
  { walk: 'ship', log: 'shipped', say: ['ship', 'feature ship：完成声明已记录在案。'] },
  { spawn: true, log: 'defect → blamed on ship', say: ['defect', '发布之后声明了一个缺陷。这就是一次逃逸。'] },
  { walk: 'defect', fight: true, say: ['defect', '被逼到墙角。缺失的检查已被点名。'] },
  { walk: 'fix', say: ['fix', '一个修复任务，测试先行。'] },
  { walk: 'run', log: 'restarted', round: true, say: ['run', '再跑一次要多花一轮：rounds-to-done = 2。'] },
  { walk: 'finish', chest: true },
  { walk: 'ship', log: 'shipped', victory: true, say: ['ship', '干净发布。2 轮完成。'] },
  { rest: 5 },
]
