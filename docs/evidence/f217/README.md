# F217 分支拆分证据

| 文件 | 含义 |
|---|---|
| [sources.json](sources.json) | 拆分基线、保全引用、Discussion 引用和远程实时查询结果 |
| [refs.jsonl](refs.jsonl) | 拆分前每个本地分支、远程跟踪引用与远程实时引用的 OID、工作树、归属和基线差异 |
| [commits.jsonl](commits.jsonl) | 以上引用中无法从拆分基线到达的每个提交，包括合并提交。每行记录父 OID、主题、可达引用及首父差异路径 |
| [discussion-sources.json](discussion-sources.json) | 来源提交、移植结果、等价补丁及保留证据 |
| [worktrees.txt](worktrees.txt) | 拆分前 `git worktree list --porcelain` 的输出，包括已占用、分离和待清理的工作树 |

`includedBy` 非空时，该引用的顶点是记录 OID 的祖先。远程跟踪引用和通过
`git ls-remote --heads` 验证的远程引用各自成行，后者以远程名和冒号开头。
远程查询错误和缺少提交对象的情况会分别进入 `sources.json` 与 `refs.jsonl`。
快照也保留了工作树状态和旧引用，以便追溯重写前的历史。

`exclusivePaths` 是按文件路径识别的 Discussion 专属候选。`sharedPaths` 提供同一提交内其余路径，
供选择性移植时复核。编号、提交主题和文件路径都无法给出唯一归属的历史标为「待确认」，
每行保留可查询的 OID、父提交、原始主题和文件路径。

| 暂缓范围 | 原引用与依赖证据 | 后续整理起点 |
|---|---|---|
| Notebook 流程原型 | `prototype/f212-flow` 中的 Notebook 工作区、功能页和写作流程；共享笔记与看板代码依赖扩展运行时 | 继续使用原原型分支 |
| 独有的流程、主题记忆、运行与追踪改动 | `refs.jsonl` 的编号分支与 `commits.jsonl` 的首父差异及 `areas`；共享 API、数据定义和 UI 以差异为准 | 从各行原引用单独核实补丁和依赖 |
| 发布及研究分支 | Copilot 部署修复的远程引用、`research/w1-defect-root-causes` 与 `research/w2-planner-prior-art`；分别依赖 CI 配置或研究资料 | 保留现有远程和研究分支 |
| 快照及混合来源历史 | `archive/`、`backup/` 及基于旧历史的工作树；同一提交可被多个引用包含 | 从记录的 OID 比较补丁后另定边界 |

用 [盘点脚本](../../../scripts/f217_split_evidence.py) 可从新的本地快照重做
盘点。查询远程引用使用只读命令。集成 OID 通过 Git note 随对应的主体提交保存，
在主体提交上运行 `git notes --ref=f217-split show <主体 OID>` 可查对应的分支 OID、
来源映射和验证结果。初次拆分的记录附在 `7db49bda`。
