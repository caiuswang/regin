// The prototype's CONTENT block lists (Regin Docs.dc.html), verbatim. Hash
// links (#/x) are written as the site's history routes (/x).
import { C, H, L, M, N, P, S, T } from '../blocks.js'
import { COMMAND_GROUPS } from './cli.js'
import { DOCS_PAGES } from './docs.js'
import arm from '../../assets/shots/pixel/arm.webp'
import handlers from '../../assets/shots/pixel/handlers.webp'
import inbox from '../../assets/shots/pixel/inbox.webp'
import install from '../../assets/shots/pixel/install.webp'
import live from '../../assets/shots/pixel/live.webp'
import memory from '../../assets/shots/pixel/memory.webp'
import overview from '../../assets/shots/pixel/overview.webp'
import patterns from '../../assets/shots/pixel/patterns.webp'
import rules from '../../assets/shots/pixel/rules.webp'
import sessions from '../../assets/shots/pixel/sessions.webp'
import topics from '../../assets/shots/pixel/topics.webp'

export const GETTING_STARTED = [
  ['快速开始', [
    P('安装脚本会创建 Python venv、构建前端、初始化数据库、发现仓库，并提示你创建用户账户。'),
    C('git clone https://github.com/caiuswang/regin\ncd regin\n./scripts/setup.sh /path/to/your/source-repos\n\n.venv/bin/python cli/regin.py serve\n# Open http://localhost:8321 and log in'),
  ], 's-quick-start'],
  ['Windows 安装', [
    P('在 PowerShell 或 cmd 中运行 `setup.cmd`，而不是 `setup.sh`：在 PowerShell 里 `./scripts/setup.sh` 不会执行，Windows 会用与 `.sh` 关联的应用打开该文件。需要 Python ≥ 3.11（通过 `py` 启动器查找；设置 `$env:PYTHON` 可指定版本）、Node 和 Git。'),
    C('git clone https://github.com/caiuswang/regin\ncd regin\n.\\scripts\\setup.cmd C:\\path\\to\\your\\source-repos\n\n# then, in a new terminal (setup adds regin to your user PATH)\nregin serve'),
    N('WARN', '**Windows on ARM：请安装 x64 版 Python，而不是 ARM64 版。** `cryptography`、`tiktoken`、`brotli` 和 `claude-agent-sdk` 都没有发布 Windows ARM64 wheel，pip 会尝试从源码编译并失败。x64 版本在仿真层下运行；两者都安装时，安装脚本会自动选择它。如果之前的尝试留下了 ARM64 的 `.venv`，删除后重新运行即可。'),
    P('实时会话终端和 agent bridge 依赖 tmux，而 tmux 没有原生 Windows 版本，因此安装脚本不会提供这两项。升级命令：`git pull; .\\scripts\\setup.cmd`。'),
  ], 's-windows'],
  ['启用 hooks', [
    N('WARN', '**仅启动仪表盘还不够。** `setup.sh` 和 `regin serve` 都不会把 regin 接入你的 agent：在安装 hooks 之前，不会捕获任何 trace，规则不会触发，记忆不会注入，`send_to_user` 消息也无处可去。'),
    P('regin 通过同一个分发器 `python -m hook_manager <Event>` 处理所有 Claude Code 事件，它注册在 provider 的配置文件（`~/.claude/settings.json`）中。在运行中的仪表盘里，于 **Settings → Hook Installers** 安装一次即可：'),
    S(install, 'Settings → Hook Installers：Claude Code 卡片，显示 settings.json 路径和已安装的 Hook Manager 分发器。', '为 Claude Code 安装 Hook Manager。它会把分发器写入卡片上显示的 settings.json；可选的 Debug Hook 只记录原始负载。'),
    P('更喜欢命令行？`.venv/bin/python cli/regin.py hooks install --provider claude` 会写入同样的配置；`regin hooks status` 显示已安装与预期的对比，`regin hooks repair` 会重写任何已漂移的条目。新的 Claude 会话会自动加载这些 hooks。'),
  ], 's-activate-the-hooks'],
  ['手动安装', [
    H('1. 安装依赖'),
    C('python3 -m venv .venv\n.venv/bin/pip install -e .\ncd frontend && npm install && npx vite build && cd ..'),
    H('2. 初始化数据库'),
    C('.venv/bin/python cli/regin.py init --force\n.venv/bin/python cli/regin.py rebuild'),
    P('`init --force` 是真正的本地重置：它会重建 SQLite 数据库，删除已部署的 skill 目录，清空实验、标签、账户和部署记录，并轮换 JWT 密钥。'),
    H('3. 配置本地设置'),
    P('创建 `config/settings.local.json`（仅本机生效，已被 gitignore），然后在 `/repos` 页面或通过 `regin add-repo /path/to/repo` 注册仓库。'),
    C('{\n  "mode": "standalone",\n  "active_provider": "claude"\n}'),
    H('4. 创建账户并启动服务'),
    C('.venv/bin/python cli/regin.py users init-db\n.venv/bin/python cli/regin.py users create <username> <password> --display-name "Your Name"\n.venv/bin/python cli/regin.py serve'),
    N('WARN', '**在第一个用户创建之前，不要把 `regin serve` 暴露到网络上。** 它默认绑定 127.0.0.1。第一个注册的用户会成为管理员：如果在任何账户存在之前就暴露端口，任何能访问它的人都可以成为管理员。'),
    P('管理员创建后，可用 `--host 0.0.0.0 --port 8321` 绑定所有网卡。若要超出可信局域网使用，请在前面加一层反向代理，因为 `regin serve` 运行的是 Flask 的开发服务器。'),
    H('5. 把 hooks 接入你的 agent'),
    P('最后完成上文的 **启用 hooks** 步骤，否则什么都不会被捕获或强制执行。'),
  ], 's-manual-setup'],
  ['服务模式', [
    P('**Standalone**（默认）把一切保存在本地 SQLite 中：单用户，无需 MySQL。**Shared** 是团队模式：账户和审计日志迁移到所有成员共同连接的 MySQL 实例。'),
    C('{\n  "mode": "shared",\n  "database_url": "mysql://user:password@host:3306/regin"\n}'),
    P('切换模式不会删除任何数据：模式、仓库、标签、实验和规则触发记录始终保存在本地 SQLite 中。切换后可能需要重新创建管理员用户。'),
  ], 's-server-modes'],
  ['账户与角色', [
    P('第一个创建的用户自动获得 `admin`。管理员可在 `/account` 或通过 `regin users` 管理角色。'),
    T(['角色', '查看', '编辑模式 / SKILL / 规则 / 设置', '管理用户'], '90px 70px minmax(200px,2fr) 110px', [['admin', '全部', '全部', '是'], ['editor', '全部', '全部', '否'], ['viewer', '全部', '仅本人资料', '否']], '540px'),
  ], 's-accounts-roles'],
  ['共享状态与本地状态', [
    P('每台机器运行各自的实例。模式、规则引擎源文件和标签定义保存在你的 XDG 数据目录中，而不是仓库里。用 `REGIN_DATA_DIR` 可整体迁移这棵目录树。'),
    T(['层', '内容', '位置'], 'minmax(140px,1fr) minmax(180px,1.4fr) minmax(200px,1.6fr)', [
      ['Git（共享）', '团队设置', 'config/settings.json'],
      ['XDG 数据目录', '模式、规则引擎源文件与索引、标签定义', '~/.local/share/regin/'],
      ['认证 / 审计', '用户账户、角色、审计日志', 'shared 模式用 MySQL；standalone 模式用 SQLite'],
      ['SQLite（本地）', '模式索引、仓库、实验、规则触发记录、trace', 'db/*.db（通过 regin rebuild 重建）'],
      ['本地文件', '本机特定路径、JWT 密钥', 'config/settings.local.json, config/jwt_secret.txt'],
    ], '600px', [2]),
    P('下一步：浏览[仪表盘导览](/dashboard)，在[配置](/configuration)中调整实例，或查看 [CLI 参考](/cli)。'),
  ], 's-shared-vs-local-state'],
]

export const RUNS = [
  ['先装配，再启动', [
    P('任务先被**装配（arm）**上 provider、模型和启动方式，然后启动。*channel* 方式在 `regin serve` 下通过类型化连接运行它（Claude Code 走 Agent SDK，Kimi 和 CodeBuddy 走 ACP）；*pane* 方式在 regin 自己的 tmux 服务器中的一个 tmux pane 里运行，服务器重启后依然存活。'),
    S(arm, '装配任务对话框：工作目录、git worktree 选项、agent、模型、推理强度、权限模式、skill 和启动方式。', '装配任务：在哪里运行、用哪个 agent 和模型、开场加载哪些 skill，以及启动方式。'),
    P('运行（Run）以 agent 的 `regin task finish` 报告为结束标志：一个回合结束并不代表工作完成。运行结束后，依赖它的任务会被释放。'),
  ], 's-arm-then-launch'],
  ['提供方（Providers）', [
    T(['AGENT', '启动方式', '限制'], '120px 160px minmax(240px,1fr)', [
      ['Claude Code', 'Agent SDK，或 tmux pane', '完整支持：可在浏览器中回答提问和权限请求；排队中的提示词在运行前可编辑。'],
      ['Kimi Code', 'ACP，或 tmux pane', '实验性。运行无人值守，引导（steer）的实现是先取消再重新提示。'],
      ['Codex、generic', '—', '已有用于 trace 的适配器；不能装配为任务运行。'],
    ], '560px'),
  ], 's-providers'],
  ['跟随与引导', [
    P('`/live` 跟随一个正在运行的会话：它的状态、最近的步骤、它正在等待回答的问题，并提供引导（steer）和停止（Stop）。由于 regin 拥有 channel 运行的进程，`AskUserQuestion` 或受控的工具调用会被挂起，并在浏览器中作答。你自己启动的会话可以通过 **agent bridge** 引导，它默认关闭（见[配置](/configuration)）。'),
    S(live, 'Live 视图跟随一个运行中的会话，带有取消回合、停止 agent 和引导输入框。', '/live 正在跟随截取此图的那次运行：取消回合、停止 agent，下方是引导输入框。'),
  ], 's-follow-and-steer'],
  ['接收回报', [
    P('Agent 通过 `send_to_user` 汇报进度、结果、阻塞和经验教训。消息进入 `/inbox`，带有实时未读角标；高严重度消息可推送到 webhook、Telegram 或 Lark。CLI：`regin messages`、`regin bridge`、`regin events`。'),
  ], 's-hearing-back'],
  ['移动端卡片', [
    N('WARN', '实验性。`/live` 会渲染一张手机尺寸的卡片，让你离开工位时也能回答权限请求。可能仍有粗糙之处，也可能出现不兼容的变更。'),
  ], 's-mobile-card'],
]

export const DASHBOARD = [
  ['流水线', [
    N('TIP', '首次运行时是空的？在你[安装 hooks](/getting-started) 之前这是正常的：仪表盘只展示 hooks 捕获到的内容。'),
    P('一天从这里开始。**Pipeline** 把概览、功能和任务放在同一条标签栏后，并按项目限定范围。它默认使用 *Pixel* 主题。[流水线页面](/pipeline)会端到端地跟随一个功能走完全程。'),
    S(overview, '限定在 regin 项目范围内的流水线概览。', '限定在 regin 项目范围内的概览。'),
  ], 's-pipeline'],
  ['会话 trace', [
    P('hooks 捕获的每个会话都会进入 **Trace**：可搜索，可按仓库、标签、日期和状态筛选。每一行汇总 span、编辑、上下文用量以及总耗时与活跃时间；打开一行即可逐回合回放，并查看每个工具的开销。可用 `regin grade run` 事后为会话评分。'),
    S(sessions, 'Trace 会话列表，带筛选器以及每个会话的 span、编辑、上下文和时间。', '会话列表，筛选为今天。'),
  ], 's-session-traces'],
  ['实时引导', [
    P('在会话*运行过程中*观察它：当前回合、实时落地的工具调用、实时上下文用量表。启用 [agent bridge](/configuration) 后，输入框会把引导消息直接发送到正在运行的回合中。'),
    S(live, '回合进行中的 Live 视图，带引导输入框。', '/live 正在跟随截取本导览的会话。'),
  ], 's-live-steering'],
  ['收件箱与消息', [
    P('Agent 通过 `send_to_user` 推送的一切（进度、结果、警告、阻塞、经验教训），覆盖所有会话，可按类型筛选。这是每个会话做了什么决定、为什么这样决定的持久记录。'),
    S(inbox, '收件箱：带计数的类型筛选器，以及来自各会话的消息卡片。', '来自所有会话的消息：有类型、可搜索，并链接回所属会话。'),
  ], 's-inbox-messages'],
  ['Agent 记忆', [
    P('跨会话的经验库。经验按有用程度排序，离线去重，并在后续提示词中被召回。Recall 标签页可以预览某个任务会拉取哪些内容。'),
    S(memory, '记忆页面：分类和经验卡片网格。', '1,077 条活跃记忆：这个存储在 regin init 后依然保留，并供给后续会话。'),
  ], 's-agent-memory'],
  ['规则', [
    P('引擎强制执行的每条规则，附带引擎、触发器、严重度和部署状态。这些关卡在 `PostToolUse` 时触发，是 harness 中的反馈部分。内置引擎：GritQL、Radon 和 bundle 引擎。'),
    S(rules, '规则页面，带引擎标签和规则表。', '五个引擎上的 43 条规则，按模式分组。'),
  ], 's-rules'],
  ['模式与 skill', [
    P('前馈部分：操作指南（**模式（Patterns）**），可提升为带版本的 **Skill** 包，只在触发条件匹配时才会出现。拖入一个 skill 文件夹即可导入；推送即可部署。'),
    S(patterns, '模式页面，带导入拖放区和模式表。', '从源仓库同步的模式，附带 skill 部署状态和作用范围。'),
  ], 's-patterns-skills'],
  ['主题 Wiki', [
    P('每个仓库都有一张已批准**主题（topics）**的图，每个主题对应一个 wiki 页面，另外还有提案运行和引用健康检查。在任务执行时，相关切片会按关键词路由给 agent。详见[主题 Wiki](/topics)。'),
    S(topics, '主题工作区：已批准主题、提案运行和失效引用。', '一个仓库 wiki 图上的 50 个已批准主题。'),
  ], 's-topic-wikis'],
]

export const GUIDANCE = [
  ['模式与 skill', [
    P('针对反复出现的实现形态的本地操作指南，部署到 provider 的 skills 目录。当某个模式证明了自己的价值，`regin pattern promote` 会把它打包成带版本的 skill。仪表盘：`/patterns`、`/skills`。[工作原理](/architecture)。'),
  ], 's-patterns-skills'],
  ['规则引擎', [
    P('GritQL、Radon 和 bundle 检查器运行在 agent 的 `PostToolUse` hook 中，因此违规会在引起它的那次编辑的同一回合内被报告：规则是一个会反推回来的 hook，而不是 agent 必须记住的文字说明。仪表盘：`/rules`；CLI：`regin rules`、`regin hooks`。'),
    C('PostToolUse ▸ rule-check:\n2 violation(s) in SiteHeader.vue\n- focus_visible_styling_coverage (warn)\n- prefer_button_primitive (warn)\nFix these before claiming the edit is complete.'),
  ], 's-rule-engines'],
  ['Agent 记忆', [
    P('过往会话中的经验会被排序、合并，过时后被取代，并在与任务匹配时被召回。仪表盘：`/memory`；CLI：`regin memory`。'),
    S(memory, '记忆浏览器：经验、陷阱、事实和流程。', '2026-10-09 的线上存储：1,077 条活跃记忆。'),
  ], 's-agent-memory'],
  ['主题 Wiki', [
    P('以经过评审的图来组织每个仓库的知识：agent 对照真实代码起草主题，由你批准；路由器只把任务涉及的主题交给 agent；漂移检测会标记过时的页面。CLI：`regin topics`、`regin wiki`。[主题 Wiki →](/topics)'),
  ], 's-topic-wikis'],
]

export const ARCHITECTURE = [
  ['工作原理', [
    P('一个闭环：规格（Spec）→ 运行（Run）→ 观察（Watch）→ 计数（Count）。**工作台（Workbench）**管理功能和任务，**运行（Runs）**负责启动和引导 agent，**可观测（Observability）**记录它们做了什么，**引导（Guidance）**位于每次运行之下。已声明的缺陷回流到工作台，闭合整个循环。在下方选择一条流程即可点亮它经过的组件，或点击某个组件查看它的作用。'),
    M(),
    N('WARN', '可观测、规则关卡和记忆注入都运行在 `hook_manager` *内部*，而 mods 是 Claude Code 插件：两者在 `regin hooks install` 完成接入之前都处于休眠状态，见[启用 hooks](/getting-started)。从仪表盘发起的任务运行无论如何都会被捕获。'),
  ], 's-how-it-works'],
  ['按层划分的模块', [
    T(['层', '模块', '用途'], '110px 190px minmax(240px,1fr)', [
      ['工作台', 'lib/features/', '功能行、规格、只追加的事件日志、Spec/Build 步骤、台账。'],
      ['工作台', 'lib/defects/', '缺陷、分诊、归咎于某次发布的逃逸缺陷、以检查结果关闭。'],
      ['工作台', 'lib/tasks/', '任务、依赖边、slice-check / tail / transcribe、装配、释放依赖方。'],
      ['工作台', 'lib/pipeline/', '同一项目范围下的标签页计数、按项目汇总。'],
      ['工作台', 'lib/workspaces/', 'workspace 是一个根目录；其中的仓库构成视图或运行所限定的项目。'],
      ['运行', 'lib/agent_sdk/', '通过 Agent SDK 运行 Claude 任务：启动、回合、引导、停止。'],
      ['运行', 'lib/agent_acp/', '通过 ACP 运行 Kimi 和 CodeBuddy 任务。'],
      ['运行', 'lib/agent_bridge/', '把消息投递到实时会话中：优先经由其 mod 通道，否则经由其 tmux pane。'],
      ['运行', 'lib/regin_mcp/', '单个 MCP 服务器：send_to_user，以及功能、任务和缺陷工具。'],
      ['运行', 'lib/agent_messages/', 'send_to_user：收件箱、写入记忆的经验、推送通道。'],
      ['可观测', 'lib/agent_events/', '与产生方无关的事件：hooks 和 SDK 投射到同一种 span 形态。'],
      ['可观测', 'lib/trace/', 'span 摄入、读取时合并、回合与 token 汇总、span 关卡。'],
      ['可观测', 'lib/grader/', '事后的会话评分细则。'],
      ['可观测', 'regin-plugin/', 'Mods（Claude Code 插件）：子 agent 血缘、权限裁决、速率限制、运行阶段、收件箱横条。'],
      ['引导', 'lib/patterns/ + lib/skills/', '提升为已部署 skill 的操作指南。'],
      ['引导', 'lib/rule_engines/', '在 PostToolUse 中运行的 GritQL、Radon 和 bundle 引擎。'],
      ['引导', 'lib/memory/', '经验：捕获、召回、反思、取代。'],
      ['引导', 'lib/topics/', '主题图：路由、提案、漂移、wiki。'],
      ['共享', 'hook_manager/', '每种 hook 事件一个入口；运行所有处理器并合并结果。'],
      ['共享', 'lib/providers/', '适配器（Claude、Kimi、Codex、generic）。'],
      ['共享', 'web/ + frontend/', 'Flask JSON API 与 Vue 3 SPA。'],
    ], '580px', [1]),
  ], 's-modules-by-layer'],
  ['统一的捕获词汇', [
    P('两个产生方为 trace 提供数据。**hook 路径**观察由你驱动的会话：`hook_manager` 处理器把每个 hook 事件转换为 agent 事件。**SDK 路径**驱动由 regin 启动的会话。两者都经由同一个写入器投射为 span，因此任务运行和手动驱动的会话在同一个查看器中渲染。**Mods** 把 hook 不携带的信息（哪次调用派生了子 agent、权限请求背后的裁决和规则）补充到同一批 span 上。'),
    P('span 是只追加的。去重、重新挂接父节点和排序都在读取时完成，从不改写已有行：迟到或重复的事件无法破坏已存储的内容。'),
  ], 's-one-capture-vocabulary'],
  ['计数来自事件', [
    P('功能的阶段和完成所需轮数（rounds-to-done）不是计数器，而是对其事件日志的查询，而事件日志只由声明写入：发布、重开、放弃、开始构建、把缺陷归咎于某次发布。不会从提交、分支名或时间推断任何东西。参见[流水线](/pipeline)。'),
  ], 's-counts-come-from-events'],
  ['引导层', [
    H('模式与 skill：在 agent 行动之前'),
    P('建议性质：它们影响 agent *倾向于*怎么做。`regin pattern promote` 把模式打包为带版本的 skill，只在其触发条件匹配时出现。'),
    H('规则引擎：在它行动之时'),
    P('强制执行的部分，位于 `PostToolUse`。**GritQL**（结构化查询）、**Radon**（复杂度）和 **bundle 引擎**（YAML 规则包，例如本网站所用的 Vue/CSS 规范）。'),
    H('Agent 记忆：跨越会话'),
    P('经验保存在独立的 SQLite 数据库中，位于任何提示词之外，按使用情况排序，离线合并，过时后被取代。'),
  ], 's-the-guidance-layer'],
  ['数据库', [
    P('三个存储：本地 SQLite（`db/regin.db`：功能、任务、缺陷、仓库、模式、trace）、认证/审计（standalone 时为同一文件，shared 时为 MySQL），以及 agent 记忆（独立的 SQLite 文件，不受 init/rebuild 影响）。迁移通过 Alembic 发布：`regin migrate`。'),
  ], 's-databases'],
]

export const CONFIGURATION = [
  ['文件与优先级', [
    N('WARN', '只有在 regin 接入你的 agent 之后，设置才有意义。仪表盘是空的？先[安装 hook 分发器](/getting-started)。'),
    P('两个 JSON 文件加上环境变量，按优先级从高到低合并：'),
    C('REGIN_* environment variable\n  > config/settings.local.json   (machine-local, gitignored)\n  > config/settings.json          (shared, git-tracked)\n  > field default                 (REGIN_DATA_DIR / XDG_DATA_HOME / ~)'),
    P('团队级设置放在 `config/settings.json`；本机路径、模式、provider 和密钥放在 `config/settings.local.json`。`/settings` 页面可同时编辑两者，并把每个键写入正确的文件。'),
    N('TIP', '在 Web 界面中编辑的设置立即生效：`save_settings()` 会原地刷新进程级单例。'),
  ], 's-files-precedence'],
  ['核心设置', [
    T(['键', '默认值', '作用'], 'minmax(170px,1fr) minmax(120px,0.8fr) minmax(220px,2fr)', [
      ['web_port', '8321', 'Web 仪表盘端口。'],
      ['mode', 'standalone', 'standalone（本地 SQLite）或 shared（MySQL）。'],
      ['database_url', '—', 'MySQL URL；仅用于 shared 模式。'],
      ['active_provider', 'claude', 'claude、codex、generic 或 kimi。'],
      ['repo_paths', '[]', '已注册的仓库。通过 /repos 或 regin add-repo 管理。'],
      ['skills_dir', '~/.claude/skills', 'Claude Code skill 的部署目录。'],
      ['patterns_dir', '~/.local/share/regin/patterns', '模式的存储位置。'],
      ['rule_engines', '[]', '要加载的引擎（grit | bundle | radon）。为空表示不强制执行。'],
      ['bundle_autoload', 'true', '自动发现 regin-bundle.yaml 规则包。'],
      ['capture_assistant_response', 'true', '把每个 assistant 回合持久化到 trace 中。'],
      ['experimental_providers', 'false', '在界面中显示 codex / generic provider。'],
    ], '600px', [0, 1]),
  ], 's-core-settings'],
  ['环境变量', [
    P('任何键都可以通过 `REGIN_<KEY>` 设置；以下是你最常用到的：'),
    T(['变量', '作用'], 'minmax(190px,1fr) minmax(240px,2fr)', [
      ['REGIN_DATA_DIR', '一次性迁移整个用户本地数据目录树。'],
      ['REGIN_PATTERNS_DIR', '单独覆盖模式目录。'],
      ['REGIN_GRIT_DIR', '覆盖 GritQL 规则目录。'],
      ['REGIN_TAGS_PATH', '覆盖标签定义 YAML 的路径。'],
      ['REGIN_LOG_DIR', '覆盖活动日志目录。'],
      ['REGIN_DATABASE_URL', 'shared 模式的 MySQL URL。'],
      ['REGIN_BRIDGE', '按 shell 选择启用 agent-bridge pane 注册。'],
    ], '460px'),
  ], 's-environment-variables'],
  ['Hook 处理器', [
    P('分发器路由的每个处理器（trace 捕获、规则关卡、记忆注入、收件箱）都可在 **Settings → Hook Handlers** 中按 provider 开关。这些开关保存在 `~/.claude/hook-manager-config.json` 中，而不是 `settings.json`。'),
    S(handlers, 'Settings → Hook Handlers：带类型标记和 Enabled 开关的处理器列表。', '每个处理器都有一个类型（gate、trace、enrich、notify）和独立的开关。在下一次 hook 触发时生效。'),
  ], 's-hook-handlers'],
  ['Agent 记忆', [
    P('`agent_memory`：跨会话经验库，使用独立的 SQLite 数据库。默认开启。'),
    T(['键', '默认值', '作用'], '160px 140px minmax(220px,1fr)', [
      ['enabled', 'true', '总开关。'], ['auto_inject', 'true', '通过 UserPromptSubmit 注入召回的经验。'], ['inject_top_k', '3', '每个提示词最多注入的记忆数。'], ['scope_policy', 'per-repo-tagged', 'global、per-repo 或 per-repo-tagged。'], ['dense_enabled', 'true', '向量召回；不可用时降级为 FTS。'], ['forget_after_days', '45', '退役从未被召回的情景记忆。0 表示禁用。'],
    ], '560px', [0, 1]),
  ], 's-agent-memory'],
  ['Agent bridge 桥接', [
    P('`agent_bridge`：HTTP → 受保护的 tmux 按键注入，投递到实时会话。默认关闭。'),
    T(['键', '默认值', '作用'], '200px 80px minmax(220px,1fr)', [
      ['enabled', 'false', '还需要 REGIN_BRIDGE=1、在 tmux 中运行 claude，以及 editor 登录。'], ['token', '""', 'Bearer token，仅供无界面的 /api/bridge/* 调用方使用。'], ['rate_limit_per_minute', '30', '每个会话的投递上限。'], ['max_text_len', '4000', '消息会被清理并截断到此长度。'],
    ], '560px', [0, 1]),
    N('WARN', 'bridge 的 `token` 等同于 SSH 权限。请把整个 `agent_bridge` 配置块放在已被 gitignore 的 `config/settings.local.json` 中。'),
  ], 's-agent-bridge'],
  ['其他配置块', [
    T(['配置块', '调节内容'], '170px minmax(260px,1fr)', [
      ['agent_messages', '收件箱推送通道（webhook、Telegram、Lark），各有独立的严重度关卡；保留策略。'],
      ['grader', '两个维度的事后评分：正确性和过程。评审 agent、自动升级、失败时提炼。'],
      ['topic_evolution', '漂移检测和刷新提案。全部默认关闭。'],
      ['trace_retention', '可选启用的后台清理，删除已被取代的待定 span。'],
    ], '460px'),
    P('最完整、始终最新的来源是 `lib/settings.py` 中的 `Settings` 模型。'),
  ], 's-other-blocks'],
]

// The command-group rows stay in content/cli.js, which a test holds to the
// real `regin --help` (the prototype's own list is a snapshot of it).
export const CLI = [
  ['调用命令行（CLI）', [
    P('在仓库根目录通过项目 venv 运行，系统解释器缺少 regin 的依赖：'),
    C('.venv/bin/python cli/regin.py <command>\n\n# examples\n.venv/bin/python cli/regin.py doctor\n.venv/bin/python cli/regin.py serve'),
    N('TIP', '下文列表使用简写 `regin`；除非你已设置别名，否则请替换为 `.venv/bin/python cli/regin.py`。'),
  ], 's-invoking-the-cli'],
  ['核心命令', [
    T(['命令', '作用'], 'minmax(190px,1fr) minmax(260px,2.2fr)', [
      ['regin init', '初始化数据库和目录。--force 执行真正的本地重置。'],
      ['regin doctor', '检查工具、provider 能力和 agent-bridge 前置条件。'],
      ['regin discover', '注册同级的源码仓库。'],
      ['regin add-repo <path>', '注册一个 git 工作树。'],
      ['regin remove-repo <name>', '取消注册一个仓库。'],
      ['regin prune-repos', '删除路径不存在或位于 $TMPDIR 下的记录。'],
      ['regin session-id', '打印当前 agent 会话 id。'],
      ['regin search <keyword>', '搜索模式。'],
      ['regin rebuild', '从 git 跟踪的文件重建本地数据库。'],
      ['regin migrate', '把已有数据库同步到当前 schema。'],
      ['regin serve', '在 :8321 启动仪表盘。--port、--host 0.0.0.0。'],
    ], '500px'),
  ], 's-core-commands'],
  ['分组子命令', [
    P('对任意命令组加 `--help` 即可查看完整列表和参数。'),
    T(['命令组', '子命令', '用途'], '130px minmax(200px,1.3fr) minmax(200px,1.2fr)', COMMAND_GROUPS.map((r) => [r.group, r.sub, r.desc]), '640px', [0, 1]),
  ], 's-grouped-subcommands'],
  ['故障排查', [
    T(['症状', '解决方法'], 'minmax(200px,1fr) minmax(240px,1.4fr)', [
      ['“Database not initialized”', '先 regin init，再 regin rebuild。'],
      ['重建数据库后无法登录', '账户是本地的：regin users create <name> <pass> --role admin。'],
      ['忘记管理员密码', 'regin users reset-password <name> <newpass>。'],
      ['端口已被占用', 'regin serve --port 8322。'],
      ['仪表盘为空：没有 trace，规则从不触发', 'hook 分发器尚未接入。前往 Settings → Hook Installers。'],
    ], '480px', []),
  ], 's-troubleshooting'],
]

const TOPIC_SUBPAGES = DOCS_PAGES.filter((page) => page.parent === '/topics')

export const TOPICS = [
  ['为什么需要主题', [
    P('编码 agent 在每个会话开始时，除了提示词之外对你的仓库一无所知。倾倒全部文档会把上下文浪费在 95% 不相关的内容上；什么都不写又迫使它每次重新摸索你的架构。主题是折中之道：按任务大小裁剪的知识，只在任务触及时才交付。'),
  ], 's-why-topics'],
  ['主题是什么', [
    C('{\n  "id": "session-trace-design",\n  "label": "Session trace design",\n  "aliases": ["trace spans", "span ingest"],\n  "intent": "How sessions become queryable spans",\n  "refs": [\n    { "path": "lib/trace/ingest.py", "role": "entrypoint" },\n    { "path": "lib/trace/merge.py",  "role": "implementation" },\n    { "path": "db/schema.sql",       "role": "schema" }\n  ],\n  "edges": [{ "target": "trace-span-capture", "type": "related" }]\n}\n# + .regin/topics/wiki/session-trace-design.md'),
    L(['**带角色的引用（refs）**：真正重要的文件，按新人应阅读的顺序排列。', '**一个 wiki 页面**：各部分如何配合、不变量、陷阱；之后会对照代码检查。', '**别名与意图**：路由器用来匹配任务关键词的词汇。', '**边（edges）**：指向相关主题的链接，让上下文每次只有意识地扩展一跳。']),
  ], 's-what-a-topic-is'],
  ['图存放在哪里', [
    L(['`.regin/topics/topic.json`：已批准的图，受 git 跟踪。未经评审，任何东西都不会写入它。', '`.regin/topics/topic.local.json`：本机覆盖层，存放尚未提升的主题。', '`.regin/topics/wiki/<id>.md`：每个主题一个页面，另有一个自动生成的 `index.md`。']),
    P('提交这张图后，队友克隆的仓库就会路由到相同的知识；`regin topics install-hook` 会在拉取和合并后保持快照同步。'),
  ], 's-where-the-graph-lives'],
  ['生命周期', [
    L(['agent 探索仓库并**提议**草稿主题；你逐个评审、迭代并应用。', '在任务执行时，**路由器**把 2–6 个关键词解析为一个已批准的主题（确定性的，不调用模型），并交出引用、wiki 和相邻主题。含糊的查询会如实地解析为空。', '随着代码演进，**漂移检测**会标记文件已变化的页面；刷新提案让它们重新对齐。', '跨会话的**记忆经验**会自动归档到主题节点下，因此这张图同时也是过往会话所学内容的索引。'], true),
  ], 's-the-lifecycle'],
  // G1: the prototype draws no sub-pages, so the section's own index is built
  // from the registry's one-line summaries.
  ['本节内容', [
    L(TOPIC_SUBPAGES.map((page) => `[${page.code} ${page.title}](${page.path}) — ${page.summary}`)),
  ], 's-in-this-section'],
]
