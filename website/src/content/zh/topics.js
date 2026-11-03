// The four Topics sub-pages (F154 G1). The prototype does not draw them, so
// their text is the pre-pixel views' text, re-cut into DocBlock sections.
import { C, N, P, T } from '../blocks.js'

const COMMAND = ['命令', '作用']
const COMMAND_GRID = 'minmax(220px,1fr) minmax(240px,1.6fr)'

export const ROUTING = [
  ['匹配器', [
    P('路由是[主题图](/topics)的读取路径。它是关键词路由器，不是语义搜索：给定一个查询，它要么找到一个能*解释*为何匹配的主题——精确到触发匹配的关键词——要么如实返回空。没有向量嵌入，没有推理开销，也不会把巧合匹配包装成相关性。'),
    P('五种策略按优先级依次执行，先命中者胜出。四种精确策略都会先扫描全部主题，模糊兜底才轮得到，因此某个主题上的别名精确匹配永远压过另一个主题上的宽松子串匹配。'),
    T(['#', '策略', '匹配条件'], '40px minmax(170px,1fr) minmax(240px,2fr)', [
      ['1', '别名 / 标签——精确', '整个查询等于某个主题的 id、标签或别名。'],
      ['2', '引用路径——精确', '查询等于某个主题的一个引用文件路径。'],
      ['3', '引用路径——子串', '查询出现在某个引用路径中（merge.py、blueprints/topics）。'],
      ['4', '标签 / 意图——子串', '查询出现在主题的 id + 标签 + 意图 + 别名文本中。'],
      ['5', '模糊多关键词', '针对自然语言的兜底：至少 2 个不同的信息性关键词必须落在同一主题上。'],
    ], '520px'),
    P('未命中时返回 `status: "unmatched"`，refs 为空。这是有意为之：对于没有主题词汇的自然语言，没有上下文比错误的上下文更有用。'),
  ], 's-the-matcher'],
  ['关键词加权', [
    P('模糊兜底按*信息量*而非原始命中数为关键词重叠打分——一个罕见的领域术语胜过三个碰巧命中的常用词。共三层叠加：'),
    T(['层', '纠正的问题'], 'minmax(170px,1fr) minmax(260px,2.2fr)', [
      ['英语稀有度先验', '每个 token 按其在通用英语中的稀有程度加权（wordfreq Zipf 刻度）。“the” 之类的填充词权重为零；自造标识符得分最高。自我维护——无需整理停用词表。'],
      ['仓库自适应乘数', '在英语中罕见、但在你仓库自己的路由提示中随处可见的词（“memory”、“topics”）会按查询日志上的文档频率因子缩减，缓存在 query_df.json 中。'],
      ['按图饱和过滤', '出现在超过三分之一主题中的关键词无法区分主题，打分前即被丢弃——无论它在英语中多么罕见。'],
    ], '480px', []),
    P('胜出者仍需至少两个不同的信息性关键词，且身份文本命中（标签、意图、别名）总是高于引用路径命中。每条路由都有可追问的依据——仪表盘的路由试验场会显示触发的是哪种策略，模糊路由还会列出背后的确切关键词——因此出人意料的路由可以被解释，而不是被一笑置之。'),
  ], 's-keyword-weighting'],
  ['智能体收到什么', [
    C('$ regin topics route "span ingest"\n{\n  "status": "approved",\n  "topic":  { "id": "session-trace-design", ... },\n  "refs":   [ ...ordered by role: overview → entrypoint → schema → tests ],\n  "wiki_pages": [ { "path": ".regin/topics/wiki/session-trace-design.md", ... } ],\n  "related":    [ { "id": "trace-span-capture", ... } ]\n}'),
    P('refs 按角色排序返回——概览和架构在入口之前，入口在实现之前——智能体的阅读顺序就像你带一位新同事上手。wiki 页面在字符预算内内联返回，被截断时会标注。相关主题附带各自的 refs 和 wiki 路径，刻意只隔一跳。'),
  ], 's-what-the-agent-receives'],
  ['topic-router 技能', [
    P('路由器只有被智能体真正调用才有用，所以 regin 会生成一个 `topic-router` 技能并随其余技能一起部署。它传授的纪律是：把任务提炼成 2–6 个稳定关键词（名词、文件名、功能名——而不是整句话），用它们路由，先读 wiki、再按角色顺序读 refs，路由结果看起来较弱时用更窄的关键词重试一次。'),
    N('TIP', '路由只服务于**已批准**的图。草稿提案永远不会被路由；提升一个提案是显式的评审步骤，而不是智能体觉得它有用时的副作用。'),
  ], 's-the-topic-router-skill'],
  ['命令行（CLI）', [
    T(COMMAND, COMMAND_GRID, [
      ['regin topics route "<keywords>"', '以 JSON 打印完整的路由信封（status、topic、refs、wiki、related）。'],
      ['regin topics route "<keywords>" --wiki', '以内容优先的方式打印路由到的主题的 wiki markdown——专为通过 head 管道读取的智能体设计。'],
      ['regin topics router-skill', '打印生成的 topic-router 技能，它教智能体掌握关键词纪律。'],
      ['regin topics rebuild-query-df', '基于路由提示语料重新计算仓库自适应的词频缓存。'],
      ['regin topics scan', '从当前工作树刷新已批准主题的 refs——即匹配器读取的输入。'],
    ], '500px'),
    P('下一节：主题从何而来——[提案流水线](/topics/proposals)。'),
  ], 's-cli'],
]

export const PROPOSALS = [
  ['漏斗', [
    C('topic request ("map the trace subsystem")\n   ↓\nexternal agent explores the repo        # its own Read / Glob / Grep —\n   ↓                                    # no pre-baked evidence pack\ndraft topics + one wiki page each\n   ↓  regin topics proposal-finish      # the agent signals completion itself\nvalidated & persisted → pending_review\n   ↓\nreview: comment · regenerate · restore\n   ↓\n/diff → /apply, one topic at a time → .regin/topics/topic.json'),
    P('这条流水线中的一切写入的都是*提案*产物。已批准的图只有一条路径会触及——最后经评审后的 apply——而且运行器会为图结构生成指纹，拒绝任何修改过它的草稿运行。'),
  ], 's-the-funnel'],
  ['起草', [
    P('起草智能体是一个真正会用工具的智能体（你配置的 `claude` 或 `codex`），用它自己的工具探索仓库。regin 交给它现有的主题列表和分桶列表——让它扩展图而不是重复造——再加上你的请求和完成命令；其余一切都从代码本身学习。每个提议的主题都带有自己的 wiki 页面；没有 wiki 的草稿无法通过校验，引用了工作树中不存在路径的草稿也一样。'),
    P('长草稿不必与超时赛跑：智能体在最后一步自行运行 `regin topics proposal-finish` 来宣告完成，它在智能体自己的进程中摄取输出，并把这次运行关联到真实的会话 trace。运行可以中途停止，因服务器重启而搁浅的运行会被回收并标记为失败，而不是永远挂起。'),
  ], 's-drafting'],
  ['评审迭代', [
    P('完成的草稿以收件箱卡片的形式出现，并在 `pending_review` 中等待。评审是迭代式的，而不是简单的接受/拒绝：'),
    T(['操作', '作用'], 'minmax(170px,1fr) minmax(260px,2.2fr)', [
      ['反馈线程', '锚定到某个主题、摘要或 wiki 区段的评论；未关闭的线程会被回放进下一次重新起草的提示。'],
      ['重新生成', '以先前草稿和全部未关闭反馈为上下文，重新运行起草智能体。'],
      ['限定范围重新生成', '只重新起草 refs 发生漂移的主题；其余每个 wiki 页面保持逐字节不变——由服务端拼接强制保证，而不是依赖智能体听话。'],
      ['恢复', '当重新起草让情况变差时，把某个历史修订复制为最新版本。'],
      ['智能体评审意见', '评审智能体打开草稿中 refs 的当前版本，并以普通线程的形式提交 ACCEPT / REGENERATE / DISMISS 建议。'],
    ], '480px', []),
    N('TIP', '评审界面由人和智能体共用：智能体评审意见就是一条普通反馈线程，因此会出现在同一侧栏中，并与你的评论一起进入下一次重新起草。'),
  ], 's-review-iteration'],
  ['两条状态轴', [
    P('提案运行跟踪两件相互独立的事——*过程*是否结束，以及*内容*是否已批准——正是把它们放在不同的轴上，才避免了后台任务悄悄撤销已评审草稿的批准：'),
    T(['轴', '状态', '归属'], '130px minmax(220px,1.6fr) minmax(180px,1fr)', [
      ['运行生命周期', 'queued → running → completed | failed | cancelled | timed_out | waiting_for_permission', '运行器、后台任务、停止和回收路径。'],
      ['评审状态', 'draft → pending_review → changes_requested → ready_to_apply → partially_applied → applied', '仅限保存和应用路径——运行状态的写入永远无法覆盖它。'],
    ], '560px', [1]),
  ], 's-two-status-axes'],
  ['应用', [
    P('应用在服务端按主题逐个进行。你预览的 diff 会在应用时用同样的输入重新计算——客户端从不提交 diff，因此过期的预览无法提交过期的图。提案未标记为就绪时，应用拒绝执行；它会报告所选选项将悄悄丢弃的一切（孤立边、失效 refs、重复别名）；并且任何操作都不会引入*新的*图错误：其他地方既有的腐坏只会成为警告，而不是硬性阻断。'),
    P('它还有倒车档：降级会把一个已批准主题退回其来源提案以便重新起草，被裁剪的边会被记录下来，以便之后的应用将其恢复。'),
    P('下一节：已批准页面如何保持真实——[漂移与演进](/topics/evolution)。'),
  ], 's-applying'],
]

export const EVOLUTION = [
  ['wiki 为何会腐坏', [
    P('每个主题都列出了它所解释的文件。wiki 获批后这些文件仍在变化：函数挪了位置，模块改了名，一次重构掏空了页面所描述的机制。wiki 对此一无所知。漂移检测让过期变得*可见*——在页面获批时为每个主题的 refs 生成指纹，并按需比对——于是新鲜度不再依赖某个人记得去检查。'),
  ], 's-why-wikis-rot'],
  ['机制', [
    T(COMMAND, COMMAND_GRID, [
      ['regin topics digest-refs', '为每个主题的引用文件生成指纹——即漂移基线。'],
      ['regin topics evolve', '对照基线检测内容漂移并生成刷新提案。受 evolution_enabled 控制。'],
      ['regin topics wiki-debt', '报告 wiki 缺失或已漂移的主题，可限定到某个 git diff——变更落地后的收尾检查。'],
      ['regin topics drift', '跟随 git 重命名更新主题 refs 和记忆路径。仅在启用 mechanical_autoapply 时写入。'],
      ['regin topics cascade-stale', '把过期主题级联到其关联的记忆：在重新验证之前，它们的可信度降为 unknown。'],
      ['regin topics wiki-stats', '每个 wiki 的召回计数——有曝光却无阅读，是裁剪或刷新的信号。'],
      ['regin topics backfill-tiers', '把 wiki 从未提及的 refs 标记为 tier=reference，使其不再产生漂移债务。默认 dry-run。'],
    ], '500px'),
    P('`wiki-debt` 值得接入你的工作流：限定到某个 diff（`--changed-since <base>`）时，它能在一秒内回答“我的改动有没有让哪个主题的 wiki 失效？”——这是功能落地后自然的收尾检查。'),
  ], 's-the-mechanisms'],
  ['刷新提案', [
    P('检测从不编辑页面。漂移的主题会得到一个*刷新提案*——与任何新主题一样的可评审草稿，走同一条流水线。重新起草是限定范围的：只有漂移的主题会从代码重新推导，服务端拼接保证所有未触及的 wiki 页面逐字节不变，无论起草智能体返回什么。严重漂移的主题还可以级联到其[关联的记忆](/topics/memory)，在重新验证之前把它们的可信度降为 unknown。'),
    N('WARN', '**本页的一切默认关闭。**检测命令始终只读；写入路径——自动应用重命名、自动启动刷新智能体——各自有独立开关，即便开启，草稿也只会以 `pending_review` 状态落地。没有任何东西会自行应用到已批准的图上。'),
  ], 's-refresh-proposals'],
  ['设置', [
    P('[配置](/configuration#s-other-blocks)中的 `topic_evolution` 块：'),
    T(['键', '默认值', '效果'], '200px 80px minmax(220px,1fr)', [
      ['evolution_enabled', 'false', '启用漂移/级联机制。'],
      ['mechanical_autoapply', 'false', '允许 ref 重命名无需评审即写入本地覆盖层（永远不会写入已批准的 topic.json）。'],
      ['auto_spawn_agents', 'false', '为刷新提案自动启动外部起草智能体。'],
    ], '560px', [0, 1]),
    P('下一节：主题图与跨会话记忆如何相互增强——[主题 × 记忆](/topics/memory)。'),
  ], 's-settings'],
]

export const MEMORY = [
  ['经验自动归档', [
    P('regin 的[智能体记忆](/architecture#s-the-guidance-layer)存储会话学到了什么；主题图存储仓库是如何组织的。把两者关联起来，各自补上所缺——记忆获得可浏览的结构，主题获得附着在其所描述代码上的鲜活经验。'),
    P('当会话记录一条经验——一个坑、一个根因、一个决策及其理由——regin 会把它归类到主题分类体系的某个节点下。你为代码知识而评审的这张图，同时也是过往会话在该领域所学一切的索引：浏览一个主题，来之不易的经验就摆在它的 wiki 和 refs 旁边。未归档的记忆是一条可见的整理队列，而不是悄无声息的流失。'),
  ], 's-lessons-file-themselves'],
  ['树形导航', [
    P('关键词召回回答的是“帮我找和这个查询相似的记忆”。树形导航回答的是另一个问题——“这个仓库对*那个子系统*知道些什么？”——借助三个只读工具，智能体由粗到细地逐层遍历：'),
    C('index_root()               → the top-level buckets, each with a\n                             one-line blurb + memory count\nindex_expand("webui")      → that bucket\'s children, as cards —\n                             prune subtrees by reading blurbs\nindex_fetch("webui-styling")\n  ## wiki                  → the topic\'s wiki path\n  ## source refs           → files by role\n  ## memories              → lesson titles + ids, importance-ranked\n                             (addresses only — open what you choose)'),
    P('每一步返回的都是地址而不是正文，因此文档繁多的主题也无法淹没智能体的上下文；它只打开看起来切题的 wiki 或那两条经验。零记忆的分桶同样是诚实的回答：一个真实的知识空白，而不是一次失败的搜索。'),
  ], 's-tree-navigation'],
  ['会学习的路由', [
    P('注入会话的每条主题横幅都会被记录，闭环取决于它是否真的有帮助：'),
    T(['信号', '驱动什么'], 'minmax(160px,1fr) minmax(260px,2.4fr)', [
      ['相关性判定', '会话评分器对照会话实际所做之事，评判每条注入的主题横幅：satisfied、needs_revision 或 fail。'],
      ['反复失败', '横幅屡屡失败的主题会被提议抑制——是否屏蔽由人决定，绝不自动执行。'],
      ['带符号范例', '每次判定还会把提示的嵌入存为 ±1 范例，因此一个主题可以对与其失败案例相似的查询被抑制，同时对其余查询照常路由。'],
    ], '480px', []),
    P('仪表盘中的记忆视图呈现整个闭环——按主题的判定汇总、评判日志，以及一个路由试验场，可在智能体运行之前探查任意查询会解析到什么。'),
    P('本部分到此结束。返回[概览](/topics)，或在[架构](/architecture)中查看各部分如何组合。'),
  ], 's-routes-that-learn'],
]
