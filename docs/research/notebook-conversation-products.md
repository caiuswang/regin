# “对话 + 结构化面板”产品调研证据

## 调研口径

本调研只采用产品官方文档、官方帮助中心、官方产品页或官方指南。截图取证日期为 2026-11-06；截图来源类型按“官方文档图”“官方帮助中心图”或“官方产品页图”标注。截图均已作为 feature 215 附件保存，文中的 `attachment:N` 对应 feature 附件编号。

页面形态判定：证据支持“主栏连续对话 + 右侧结构化结果”的形态，没有推翻 feature 215 当前 spec 的证据，因此本轮不修订 spec。Heptabase 与 Miro 的自由画布只作为参考，不纳入本 feature 的页面范围。

## 必须覆盖的产品

### Tana（提案 / Outcomes）

![Tana 对话消息中的提案卡与接受操作](attachment:1)

| 项 | 证据 |
|---|---|
| 来源 URL | [AI chat](https://tana.inc/learn/features/chat)、[Proposals and actions](https://tana.inc/learn/features/proposals)；截图原图：[官方图片](https://eyl4fkc8ens6x2hl.public.blob.vercel-storage.com/tana/images/from-conversation-to-action-card-b30b9425.jpg) |
| 截取日期 | 2026-11-06 |
| 来源类型 | 官方产品更新图 / 官方功能文档 |
| 观察 | 对话回复内直接出现 proposal cards；提案可逐项 Keep、批量 Accept all 或 Discard，接受后仍留在产生它的消息上。Outcomes 面板区分待审核与已接受结果。 |
| 面板结论 | 右侧面板应是“决定账本 + 待审核队列”，候选卡与产生它的 prompt/span 共用一个状态；确认、拒绝、修改都回写同一候选，不复制第二份对话。 |

### Linear Agent

![Linear Agent 对话入口](attachment:2)

| 项 | 证据 |
|---|---|
| 来源 URL | [Linear Agent](https://linear.app/docs/linear-agent)；截图原图：[官方图片](https://webassets.linear.app/images/ornj730p/production/19a983865b607be8ebf6733f3ccfb6b69dc5aa1c-1438x1098.png) |
| 截取日期 | 2026-11-06 |
| 来源类型 | 官方文档图 |
| 观察 | 专用 chat 保持上下文、显示进度并推进到草稿与下一步；`@Linear` 也能在 issue、document、update 的评论中生成状态摘要、行动项和决定回顾，并把结果留在实体上。 |
| 面板结论 | 右侧面板应是讨论的“项目事实投影”，承载决定、风险、下一步、需求审核和结果链接；写入 feature 或 Pipeline 必须是人的显式动作，对话仍只在 session 主栏连续呈现。 |

### Heptabase

![Heptabase 白板与右侧 AI Chat 面板](attachment:3)

| 项 | 证据 |
|---|---|
| 来源 URL | [Work with AI](https://wiki.heptabase.com/work-with-ai)；截图原图：[官方图片](https://wiki.heptabase.com/assets/images/work-with-ai-01-b67160a9791547ce95e59e69725191ec.png) |
| 截取日期 | 2026-11-06 |
| 来源类型 | 官方 Wiki 图 |
| 观察 | 白板右上角打开 Chat；卡片、白板、PDF 等可作为上下文。重要 AI 消息可以拖回白板，继续编辑、标注、连线，并保留 PDF 页码或段落引用。 |
| 面板结论 | 采用“消息可转为结构化对象、对象保留来源引用”这两个原则；右侧栏只保留决定、需求、结果等有限卡片，不引入 Heptabase 式自由画布或第二个编辑器。 |

## 尽量覆盖的产品

### Taskade

![Taskade 项目表与右侧 AI Agent 对话](attachment:6)

| 项 | 证据 |
|---|---|
| 来源 URL | [Taskade AI Chat](https://help.taskade.com/en/articles/8958451-taskade-ai-chat)；截图原图：[官方帮助中心图片](https://downloads.intercomcdn.com/i/o/plyqw4hf/1240205353/c75657a8660ee2d173f67790b8e6/shared-ai-chat.png) |
| 截取日期 | 2026-11-06 |
| 来源类型 | 官方帮助中心图 |
| 观察 | AI Chat 位于 project 内，回答可 Copy 或 Copy to project；项目聊天、Agent、工具和自动化共同把结果写回项目。截图同时显示结构化项目表与右侧 Agent 对话。 |
| 面板结论 | 面板应突出“写回项目”的确认动作和写入目标，显示结果已落到哪个 feature、需求或决定；不重复显示完整 Agent chat。 |

### ClickUp Chat / Brain

![ClickUp Brain 对话进度](attachment:4)

| 项 | 证据 |
|---|---|
| 来源 URL | [Chat with Brain](https://help.clickup.com/hc/en-us/articles/28401383762455-Chat-with-Brain)、[Create or connect tasks from Chat messages](https://help.clickup.com/hc/en-us/articles/26425806391703-Create-or-connect-tasks-from-Chat-messages)；截图原图：[官方帮助中心图片](https://help.clickup.com/hc/article_attachments/40511107779607) |
| 截取日期 | 2026-11-06 |
| 来源类型 | 官方帮助中心图 |
| 观察 | Brain 在对话中显示 Thinking 与研究进度；官方 Chat 流程还支持从消息创建/关联 task，并在右侧 thread 查看 task details、status、assignee 和 location。 |
| 面板结论 | 右侧面板应支持候选决定、需求与工作项的关联及状态/负责人更新；span 详情覆盖面板后，关闭详情必须恢复原面板和对话宽度。 |

### Granola

![Granola 首页中的 Chat 入口与会议笔记列表](attachment:5)

| 项 | 证据 |
|---|---|
| 来源 URL | [Granola 101](https://docs.granola.ai/help-center/getting-started/granola-101)、[Granola](https://www.granola.ai/)；截图原图：[官方帮助中心图片](https://mintcdn.com/granola-c3940166/WYUNjk1Za7ZK9EoV/help-center/assets/hca_01JXZESY57CWM1FNEN9HPGKSMH/wFile_01K1ARYX6Q91228R6NFX48NXNG-db782622ef.png?fit=max&auto=format&n=WYUNjk1Za7ZK9EoV&q=85&s=34207a02c091cdc6e3b9017f9a6d8b51) |
| 截取日期 | 2026-11-06 |
| 来源类型 | 官方帮助中心图 |
| 观察 | Granola Chat 以会议笔记为上下文，查询细节、发现模式并生成 follow-up；官方产品页把 notes、action items、follow-ups 作为会议结束后的结构化结果。 |
| 面板结论 | 面板不能只显示 AI 总结；每条决定、需求或结果应保留来源引用、负责人、日期和后续动作，让对话成为证据流、面板成为可执行结果。 |

### Miro Sidekicks

| 项 | 证据 |
|---|---|
| 来源 URL | [Sidekicks](https://help.miro.com/hc/en-us/articles/30139627329042-Sidekicks)、[Sidekicks overview](https://help.miro.com/hc/en-us/articles/29902701849618-Sidekicks-overview) |
| 截取日期 | 2026-11-06 |
| 来源类型 | 官方帮助文档 |
| 截图状态 | 缺失：官方帮助页提供文字步骤和图标，没有可直接下载的产品界面截图；实际产品需要登录，未以示意图替代产品截图。 |
| 观察 | Sidekick 在 board 内打开，以 board objects 为上下文，可通过对话创建 Docs、Slides、Tables 等画布内容。 |
| 面板结论 | 可借鉴其“上下文助手 + 动作入口”，但本 feature 的决定、需求、验收卡才是权威结构，不能把状态散落到自由画布对象。 |

## 结论归纳

| 观察 | 对 feature 215 的约束 |
|---|---|
| 对话和结构化结果共存，但不复制对话 | 主栏保留 session feed；右栏只投影决定、需求、结果和其他 session。 |
| 结构化结果必须回到上下文 | 候选决定和结果卡保存来源 span 或消息引用，并可定位到对话证据。 |
| 写入权威结构前需要人审 | 保留待确认、确认、拒绝/修改状态；模型不能直接确认决定、保存需求或启动 Pipeline。 |
| 右栏不是自由画布 | 响应式面板保持窄且可审阅；span 详情打开时可覆盖，关闭后恢复。 |
