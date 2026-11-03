// Grounded in `regin --help` and each group's own --help. COMMAND_GROUPS lists
// every group command `regin --help` prints, in the four-layer order; a test
// holds it to the real CLI.

export const COMMAND_GROUPS = [
  { group: 'regin feature', sub: 'new · spec · stage · ledger · attribute · unattribute · image · ship · reopen · abandon · refresh', desc: '工作台（Workbench）：功能在流水线中处于哪一步，以及它花了多少成本。' },
  { group: 'regin archive', sub: 'pack · restore · ls · verify · rm', desc: '工作台：把已归档功能的附件和会话详情移入经过校验的包，以及移回。' },
  { group: 'regin task', sub: 'add · list · show · comment · finish · delete · slice-check · tail · transcribe · commands', desc: '工作台：录入和查看任务；把规格的切片表切分为任务；报告运行已完成。' },
  { group: 'regin workspace', sub: 'add · list · remove', desc: '工作台：一个根目录，其成员是其下已注册的仓库。' },
  { group: 'regin defects', sub: 'open · list · rounds · attribute · edit · merge · fix-item · image · close · reopen', desc: '工作台：缺陷台账——功能哪里做错了，哪些问题漏了出去。' },
  { group: 'regin messages', sub: 'list · read · stats · prune', desc: '运行（Runs）：查看和清理 send_to_user 收件箱。' },
  { group: 'regin bridge', sub: 'listen', desc: '运行：智能体桥接——会话接收引导消息的通道。' },
  { group: 'regin session', sub: 'context', desc: '运行：会话压缩时必须保留的内容——它的功能、任务和完成命令。' },
  { group: 'regin usage', sub: 'measure', desc: '运行：依据会话的用量测量发出速率限制告警，每个时间窗口和阈值只发一次。' },
  { group: 'regin events', sub: 'list', desc: '运行：查看已声明的通知事件总线。' },
  { group: 'regin stats', sub: 'time · session · sessions · daily · by', desc: '可观测（Observability）：基于真实会话的工程时间分析——构建时间花在哪里，某个会话为何慢。' },
  { group: 'regin trace', sub: 'dump · span · prune · reap-pending · backfill-* · resolve-repos · ingest-workflows', desc: '可观测：会话 trace 维护与回填。' },
  { group: 'regin grade', sub: 'run · show · list · reflect · pareto', desc: '可观测：事后的会话评分细则打分。' },
  { group: 'regin logs', sub: 'list · tail · grep · prune · path', desc: '可观测：查看和管理 regin 自身的活动日志。' },
  { group: 'regin gate', sub: 'recall-ran · task-recall-ran · pipeline-ran', desc: '可观测：基于 trace 的通过/失败门禁，用于没有其他机制强制执行的步骤。' },
  { group: 'regin goal', sub: 'preflight · feedback', desc: '引导（Guidance）：用于 goal-verified 运行的循环工程辅助工具。' },
  { group: 'regin pattern', sub: 'promote · import · import-dir · embed · route · enable-rules · rules-doctor', desc: '引导：模式生命周期——导入、提升为带版本的技能包、路由查询。' },
  { group: 'regin skills', sub: 'list · check · pull · push · undeploy', desc: '引导：将打包的技能与当前提供方的技能目录同步。' },
  { group: 'regin rules', sub: 'check · run · list · index · deploy · disable · enable · list-disabled · bundles · trust · untrust', desc: '引导：规则引擎管理与一次性规则运行。' },
  { group: 'regin hooks', sub: 'status · install · remove · adopt · repair', desc: '引导：检查、安装和修复 regin 的智能体 hook 接线。' },
  { group: 'regin mcp', sub: 'register', desc: '引导：向智能体提供方注册 regin 的 MCP 服务器（memory、regin）。' },
  { group: 'regin schema', sub: 'list · bootstrap · validate · diff', desc: '引导：PostToolUse 负载 schema。' },
  { group: 'regin memory', sub: 'recall · read · list · remember · supersede · forget · reflect · index-root · index-expand · index-fetch · export-tree · …', desc: '引导：查看和整理跨会话智能体记忆库。' },
  { group: 'regin topics', sub: 'bootstrap · scan · list · promote · drift · evolve · propose · proposal-* · wiki-debt · route · audit · …', desc: '引导：按仓库划分的主题图——提案、漂移检测、wiki 债务。' },
  { group: 'regin wiki', sub: 'index', desc: '引导：基于已接受主题 wiki 页面的稠密索引。' },
  { group: 'regin users', sub: 'init-db · list · create · reset-password · set-role · delete', desc: '账户管理。创建的第一个用户自动获得 admin 角色。' },
]
