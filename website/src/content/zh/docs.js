// The one list of docs pages (F154 R2). The world map, the page card's HUD,
// PREV/NEXT, the router and document.title all read it; nothing else may
// enumerate docs pages.

import { docsNav } from '../docs-nav.js'

export const DOCS_PAGES = [
  {
    path: '/getting-started', view: 'GettingStartedView',
    group: 'START', code: '0-0', hud: 'GETTING STARTED', title: '快速开始',
    lead: '安装、配置并运行一个 regin 实例。regin 处于早期测试阶段——schema、设置键、hook 契约和 CLI 参数可能在没有兼容垫片的情况下变化；如需稳定，请固定到某个 commit。',
  },
  {
    path: '/pipeline', view: 'PipelineView',
    group: 'WORLD 1 · THE LOOP', code: '1-1', hud: 'WORKBENCH · SPEC', title: '流水线',
    lead: '工作台（Workbench）层的完整流程：一个功能携带其规格和验收测试，被切分为按依赖顺序运行的任务，以完成声明为准绳，并为针对它发现的每个缺陷记账。本页跟随一个真实功能走完全程——也就是截图所用的 Pixel 主题。',
  },
  {
    path: '/runs', view: 'RunsView',
    group: 'WORLD 1 · THE LOOP', code: '1-2', hud: 'RUNS · RUN', title: '运行',
    lead: '运行（Runs）层：一个任务变成一次智能体运行——你从仪表盘启动它、实时跟踪、引导或停止——智能体则向收件箱汇报。',
  },
  {
    path: '/dashboard', view: 'DashboardView',
    group: 'WORLD 1 · THE LOOP', code: '1-3', hud: 'OBSERVABILITY · WATCH', title: '仪表盘',
    lead: 'regin serve 会在 :8321 上打开本地 Web 仪表盘。接好 hooks 后，它就会填满你的真实会话。本页按大致的侧栏顺序，带你浏览真正会用到的界面。',
  },
  {
    path: '/guidance', view: 'GuidanceView',
    group: 'WORLD 1 · THE LOOP', code: '1-4', hud: 'GUIDANCE · COUNT', title: '引导',
    lead: '引导（Guidance）是运行之下的支撑层：智能体行动前被告知什么，偏离时由什么把它拉回来，以及它从过往会话中记住了什么。',
  },
  {
    path: '/architecture', view: 'ArchitectureView',
    group: 'REFERENCE', code: 'R-1', hud: 'ARCHITECTURE', title: '架构',
    lead: '一张“什么在哪里运行”的地图，按与本站其余部分相同的四层组织。完整内部细节见仓库中的 ARCHITECTURE.md。',
  },
  {
    path: '/configuration', view: 'ConfigurationView',
    group: 'REFERENCE', code: 'R-2', hud: 'CONFIGURATION', title: '配置',
    lead: 'regin 启动时读取的一切都来自一个类型化的设置模型（lib/settings.py，pydantic-settings）：涉及的文件、优先级链，以及每个可调的配置块。',
  },
  {
    path: '/cli', view: 'CliView',
    group: 'REFERENCE', code: 'R-3', hud: 'CLI REFERENCE', title: '命令行参考',
    lead: 'Web 仪表盘提供的每一项操作——以及它不提供的维护操作——都可以通过命令行完成。',
  },
  {
    path: '/topics', view: 'TopicsView',
    group: 'REFERENCE', code: 'R-4', hud: 'TOPIC WIKIS', title: '主题 Wiki',
    lead: '关于你仓库的长期知识，组织成一张可评审的主题图——每个主题带有关键文件、一篇叙述性 wiki 页面和指向相关主题的链接——在智能体需要时路由给它。',
  },
  {
    path: '/topics/routing', view: 'TopicsRoutingView', parent: '/topics',
    group: 'REFERENCE', code: 'R-4.1', hud: 'TOPIC ROUTING', title: '路由',
    summary: '2–6 个关键词如何解析到一个已批准的主题——以及为何模糊的查询会如实地解析为空。',
    lead: '少量任务关键词如何确定性地、无需任何模型调用地解析到一个已批准的主题，并把智能体所需的 refs、wiki 和相邻主题准确交给它。',
  },
  {
    path: '/topics/proposals', view: 'TopicsProposalsView', parent: '/topics',
    group: 'REFERENCE', code: 'R-4.2', hud: 'TOPIC PROPOSALS', title: '提案',
    summary: '智能体基于你的真实代码起草主题；你评审、迭代，并逐个主题应用。',
    lead: '主题由阅读你真实代码的智能体起草，只有经过人工评审后才会应用——中间的流水线确保没有任何东西能自行晋升进已批准的图。',
  },
  {
    path: '/topics/evolution', view: 'TopicsEvolutionView', parent: '/topics',
    group: 'REFERENCE', code: 'R-4.3', hud: 'DRIFT & EVOLUTION', title: '漂移与演进',
    summary: '内容漂移检测、wiki 债务，以及（默认关闭的）刷新过期页面的机制。',
    lead: '三月时正确、七月时已错的文档比没有文档更糟——智能体会信任它。regin 会检测代码何时脱离了 wiki 的描述，并把修复交给创建该页面的同一条评审流水线。',
  },
  {
    path: '/topics/memory', view: 'TopicsMemoryView', parent: '/topics',
    group: 'REFERENCE', code: 'R-4.4', hud: 'TOPICS × MEMORY', title: '主题 × 记忆',
    summary: '同一棵树归档跨会话经验，支撑由粗到细的召回，并从糟糕的路由中学习。',
    lead: '主题图与跨会话记忆是同一个系统：经验自动归档到主题下，智能体通过遍历树而非猜关键词来召回，糟糕的路由会反馈成更好的路由。',
  },
]

export const { levelLabel, pageFor, neighbours, worldMap } = docsNav(DOCS_PAGES)
