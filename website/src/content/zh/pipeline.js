// The Pipeline page's tables — Chinese copy; the ledger `pre` is terminal output,
// shared with the English module. Dated snapshot of F139.

export { LEDGER } from '../pipeline.js'

export const LOOP = [
  ['规格', '功能标签页 · 规格步骤', '一行功能记录承载规格：意图、非目标、设计图、Gherkin 验收和切片表。规格步骤本身就是一次任务运行，所以可以让智能体起草。'],
  ['切片', 'regin task slice-check / tail / transcribe', '切片表变成任务和依赖边。integrate → migrate → verify 行根据项目的命令表自动追加。'],
  ['运行', '任务标签页 · 装配、启动', '就绪的任务被装配（provider、worktree、skills）并启动。任务结束后，依赖它的任务会被重新检查并释放。'],
  ['观察', '/live、收件箱、追踪', '每次运行都是一个可以引导或停止的实时会话；它向收件箱汇报进展，并留下完整的追踪。'],
  ['发布', 'regin feature ship', '操作者的完成声明。运行结束不等于功能发布。'],
  ['计数', '缺陷、台账', '发现的任何问题都是记在功能名下的缺陷。发布之后才发现的属于逃逸，会让功能退回一轮。'],
]

export const FACTS = [
  ['SPEC', '10 张设计图、28 个 Gherkin 场景、15 个切片'],
  ['TASKS', '25 个，全部完成：1 个规格步骤、16 个构建、3 个缺陷修复、5 个后续跟进'],
  ['SESSIONS', '28 次任务运行，0 条手写提示'],
  ['TIME', '2026-10-06 06:56 写规格 → 2026-10-07 03:42 发布；活跃 7h 17m'],
  ['COST', '≤ $140.43（上限）'],
  ['DEFECTS', '构建期间声明 12 个，发布前全部关闭'],
  ['ROUNDS-TO-DONE', '1 —— 0 次逃逸，从未回退'],
]

export const SLICES = [
  ['S1', '接缝', '—', '主题注册表、html[data-pl-theme]、插槽组件；classic 即现有外观'],
  ['S2', '像素基础', 'S1', '设计令牌（浅色 + 深色）、Silkscreen 字体、精灵图、像素外框'],
  ['S3–S5', '概览 · 任务 · 功能', 'S2', '每个标签页一个，并行构建'],
  ['S6', '对话框 + 隐藏关卡', 'S5', '创建对话框、装配面板、选择器'],
  ['S7–S9', 'integrate → migrate → verify', 'S3, S4, S6', '链尾：合并回主干、迁移、完整测试套件'],
  ['S10, S11', '限定范围的概览 · 菜单 + 筛选', 'S9', '第二波，在第一次验证后切出'],
  ['S12 → S15', '全部缺陷，然后是深色配色', 'S11', 'S12 等待 S11 的菜单；S15 等待 S12'],
  ['S13–S14', 'integrate → verify', 'S10, S15', '第二条链尾'],
]

export const SURFACES = [
  ['/overview', '单个项目或全部项目的循环：计数、项目面板、下一步运行、待你决策。'],
  ['/features', '每个功能都在自己的 规格 → 构建 → 发布 轨道上，旁边是分诊栏。'],
  ['/tasks', '任务可以按列表、看板或依赖图查看；依赖图中拖动边即可编辑。'],
  ['/defects', '全部缺陷，可按功能、状态和分诊筛选。'],
  ['/features/:id', '单个功能的台账：规格、切片、图片、任务、缺陷、会话、成本。'],
  ['regin feature', 'new、spec、stage、ledger、ship、reopen、abandon。'],
  ['regin task', 'add、list、show；slice-check、tail、transcribe；finish。'],
  ['regin defects', 'open、list、rounds、attribute、fix-item、close、reopen。'],
]

export const PIPELINE_SECTIONS = [
  { id: 's-loop', label: '循环' },
  { id: 's-example', label: '实例' },
  { id: 's-spec', label: '规格' },
  { id: 's-slices', label: '切片 → 任务图' },
  { id: 's-runs', label: '运行' },
  { id: 's-defects', label: '缺陷' },
  { id: 's-ship', label: '发布与计数' },
  { id: 's-features', label: '功能标签页' },
  { id: 's-where', label: '在哪里找到' },
]

// The page's own prose, in the PlText grammar: **bold**, `code`, *emphasis*
// and [label](/route).
export const PIPELINE_COPY = {
  loop: {
    h: '循环',
    p: '仪表盘的 **流水线（Pipeline）** 有三个标签页——概览、功能、任务——以及一个作用于全部标签页的项目选择器。概览为单个项目画出整个循环：工坊里的功能、看板上的任务、虫穴里的缺陷，以及正在等你处理的事项。',
    alt: 'Pixel 主题下的流水线概览，限定在 regin 项目。',
    cap: '限定在 `regin` 的 `/overview`——迄今 109 个功能、378 个任务、139 个缺陷。',
  },
  example: {
    h: '实例：Pixel 主题',
    p: '功能 **#139** 要求流水线支持主题切换，并在经典主题之外再发布一个游戏像素主题——同样的路由、同样的数据、同样的快捷键，换一种外观。它是个好例子，因为它很普通：一个 UI 功能，某天早上写好规格，大约 21 小时后发布，完全由任务运行构建，途中出了十来个缺陷。',
  },
  spec: {
    h: '规格',
    p: '这个功能最初是一行带 **规格步骤** 的记录。它的规格写在这一行上，而不是文件里：意图和非目标用文字描述，设计是十张图，两个主题维度（浅色/深色 × classic/pixel）画成图示，外加 28 个 Gherkin 场景——`switching keeps place`、`colour budget`……每个场景都是仓库里的一个具名测试，构建前为红，发布时为绿。',
  },
  slices: {
    h: '切片变成任务图',
    p: '`regin task slice-check` 拒绝没有可证伪验收项的切片表，`tail` 追加 integrate → migrate → verify，`transcribe` 把每一行转录为带依赖边的任务。十五个切片，分两波：',
    alt: '限定在功能 #139 的任务图视图，每个节点都已完成。',
    cap: 'S3、S4 和 S5 只依赖 S2，所以它们并行运行。依赖边可以在这里手动添加和删除。',
  },
  runs: {
    h: '运行',
    p: '依赖全部完成的任务就变为 *就绪*。装配时选定 provider、是否给它单独的 git worktree，以及它加载的 skills；启动后会在切片的分支上开启一个会话，最终合并回 `f139/integration`。一次运行结束后，等待它的任务随即释放——S2 完成后，S3、S4 和 S5 同时启动。功能 #139 用了 28 个会话，没有一条手写提示。[运行（Runs）→](/runs)',
  },
  defects: {
    h: '缺陷',
    p: '操作者发现的每个问题都作为 **缺陷** 声明在 #139 名下——数字粘连、分诊栏挡住统计、分组标题偏离设计。缺陷在功能标签页上分诊，由 `fix` 任务修复。关闭缺陷时必须写明本该发现它的那项检查。',
    alt: '筛选到功能 #139 的全部缺陷：十二个已关闭的缺陷。',
    cap: 'Pixel 主题的十二个缺陷，在发布前全部关闭。',
  },
  ship: {
    h: '发布与计数',
    p: '运行结束不等于功能完成。发布——`regin feature ship 139`——就是 **完成声明**。之后才声明的缺陷是一次 *逃逸*：它让功能退回一轮。得分是 **rounds-to-done（完成轮数）**，只根据已声明的事件计算。',
  },
  features: {
    h: '功能标签页',
    p: '每个功能都位于一条 规格 → 构建 → 发布 轨道上，旁边是任务进度、轮数和未关闭的缺陷。右侧的栏是分诊队列。',
    alt: 'Pixel 主题下的功能标签页，带阶段筛选、功能轨道和分诊栏。',
    tip: '发布了两套主题：**Pixel**（默认）和 **Classic**。在标签栏右侧的选择器中切换——按浏览器保存，只影响外观。',
  },
  where: { h: '在哪里找到' },
}
