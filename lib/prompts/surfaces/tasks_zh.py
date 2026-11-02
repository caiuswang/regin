"""简体中文 built-in bodies and variable descriptions for every ``task-run-*``
surface. Each body carries exactly the ``{{variables}}`` of its English
original (tests/prompts/test_prompt_locale.py holds them to that), and the
literal commands, flags and tags stay as they are — the agent runs them.
"""

from __future__ import annotations

from lib.prompts.locale import ZH_CN
from lib.prompts.registry import register_localization
from lib.prompts.surfaces import tasks as t

_REFUSED_WHILE_QUEUED = (
    "当还有一条操作者消息排队等你处理时，该命令会被拒绝：先结束本轮，让那条消息作为"
    "下一轮到达，处理完再重新运行该命令。"
)

_ZH: dict[str, tuple[str, dict[str, str]]] = {
    t.LAUNCH_SURFACE_ID: (
        "{{invocation}}{{body}}{{tracker}}{{followup}}{{feature}}{{spec}}"
        "{{references}}{{finish}}{{language}}",
        {
            "invocation": "任务预设了技能时的 `/<技能> <参数>` 调用行（另有预设技能时再加一行列出），否则为空。",
            "body": "任务记录下来的想法（正文；无正文时用标题），截断到 PROMPT_MAX。",
            "tracker": "渲染后的 `task-run-tracker` 块。原生 feature 时为空。",
            "followup": "渲染后的 `task-run-followup` 块。没有未解决的讨论串时为空。",
            "feature": "渲染后的 `task-run-feature` 块。任务不属于任何 feature 时为空。",
            "spec": "渲染后的 `task-run-spec` 块。仅当任务是某 feature 的 spec 步骤时出现。",
            "references": "渲染后的 `task-run-references` 块。任务正文和 feature spec 都未引用任何内容时为空。",
            "finish": "渲染后的 `task-run-finish` 块。始终存在。",
            "language": "渲染后的 `task-run-language` 块。项目和全局默认都未指定输出语言时为空。",
        },
    ),
    t.LANGUAGE_SURFACE_ID: (
        """<language>
所有写给人看的内容都用{{language}}书写：你的回复、send_to_user 消息、你写的任何 spec 或报告、任务评论，以及 finish 命令的 `--reason`。代码、标识符、命令、文件路径和引用的输出保持原样。
</language>""",
        {"language": "操作者填写的输出语言，原样使用。"},
    ),
    t.REFERENCES_SURFACE_ID: (
        """<references>
任务及其 feature 的 spec 所引用的内容，在本次运行启动时查询所得：下面的标题和状态是最新的，而链接里写的标签可能已过时。这些是指针，不是副本——在依赖其中任何一条之前，先用该行的命令读取它。
{{lines}}
</references>""",
        {"lines": "每个不同的引用一行 `- …`，先正文后 spec，按首次出现顺序；最多 20 条，之后为 `… and N more references`。"},
    ),
    t.TRACKER_SURFACE_ID: (
        """<tracker>
这项工作在 {{tracker_name}} 中以 {{external_ref}} 跟踪。该 issue——连同可能修订或推翻描述的评论——才是需求的权威来源；regin 保存的标题和详情只是快照，可能已经过时。
  {{external_url}}
开始之前先阅读该 issue 及其评论。工作落地后，在那里记录：说明改了什么，并把 issue 状态改为相应状态。务必在运行下面的 finish 命令之前完成——regin 会在那一刻重新读取 issue，之后再改的状态不会反映到 feature 上。
</tracker>""",
        {
            "tracker_name": "该 issue 跟踪集成的显示名称。",
            "external_ref": "该 issue 在跟踪系统中的编号。",
            "external_url": "该 issue 的链接。",
        },
    ),
    t.FOLLOWUP_SURFACE_ID: (
        """<followup>
这个任务上留下的、还没有人解决的评论。它们写在任务页面上，可能是在之前某次尝试之后写的；之所以还在，是因为讨论还没结束——请把它们当作需求的一部分，而不是已经处理过的历史。后面的评论会修正前面的。在有人解决该讨论串之前，它们会在每次运行时重复送达。
{{comments}}{{omitted}}在评论所在处回答它们，而不只是写在最终报告里。对每个讨论串，说明你做了什么，然后关闭它：

  {{comment_cmd}}

如果你是在反问而不是给出结论，就去掉 `--resolve`。未解决的讨论串会在之后每次运行时再次送达，所以保持它打开，就是把问题交给下一次运行。
</followup>""",
        {
            "comments": "能放下的评论渲染结果，从旧到新，每条一行 `[作者] 正文`。",
            "omitted": "说明为放下而丢弃了多少条较早评论的提示。没有丢弃时为空。",
            "comment_cmd": "字面的 `regin task comment` 命令，讨论串和回复用占位符表示。",
        },
    ),
    t.FEATURE_SURFACE_ID: (
        """<feature>
本次运行属于 feature {{feature_named}} 的一个会话；regin 会自动归属。如果你发现这个 feature 有什么做错了，用这个 id 登记缺陷：`regin defects open "<what>" --feature {{feature_id}} --session <session id>`。发布 feature 是操作者的事，不是你的。
这个 feature 的 spec 就是本任务所切出的描述，而本次运行正是在证明它是对是错。如果你做完时发现 spec 已经与代码矛盾——某个决定被推翻、某个约束被证明不成立、某部分被有意不做——就重写它，而不是让下一次运行继承过时的文本。不带 `--file` 运行下面的命令可读取当前 spec；把修订写入一个文件，再传入该文件路径：

  {{spec_cmd}}

按设计现状原地修订；不要附加本次运行的变更记录。如果工作只是照 spec 原样完成，就不要动它。你新增的 Scenario 需要把测试名写进交付它的那个构建切片的 Tests 列——该命令会打印切片时会出现的问题；保持为 0。{{images}}
</feature>""",
        {
            "feature_named": "提示词中对该 feature 的称呼。",
            "feature_id": "该 feature 的数字 id。",
            "spec_cmd": "字面的 `regin feature spec` 写入命令，已填入该 feature 的 id，spec 文件用占位符表示。",
            "images": "如何获取该 feature 的附件。没有附件时为空。",
        },
    ),
    t.FEATURE_IMAGES_SURFACE_ID: (
        """该 feature 有以下附件；spec 以 `![](image:N)` 引用图片，以 `[名称](attachment:N)` 引用其他文件：
{{attachments}}
它们没有附在本提示词中——工作需要时再获取；该命令会以原文件名写出文件并打印路径，你再去读取它：

  {{attachment_cmd}}""",
        {
            "attachments": "每个附件一行 `  N 文件名`。",
            "attachment_cmd": "字面的 `regin feature attachment` 命令，已填入该 feature 的 id，附件编号用 `<N>` 表示。",
        },
    ),
    t.TASK_ATTACHMENTS_SURFACE_ID: (
        """本任务附带的文件（未随本提示词发送）：
{{attachments}}
工作需要时再获取——该命令会以原文件名写出文件并打印路径：

  {{attachment_cmd}}""",
        {
            "attachments": "每个文件一行 `  N 文件名 (大小)`。",
            "attachment_cmd": "字面的 `regin task attachment` 命令，已填入该任务的 id，附件编号用 `<N>` 表示。",
        },
    ),
    t.SPEC_SURFACE_ID: (
        """<spec>
本次运行是 feature {{feature_named}} 的 spec 步骤。它的交付物是写在 feature 行上的 spec——仅此而已。把 spec 写入一个文件，再传入该文件路径（不带 `--file` 时该命令会打印当前 spec）：

  {{spec_cmd}}

不要改任何代码，也不要开始构建：读你需要读的，写出 spec（意图、形态、规则、可检验的验收项），然后结束。任何构建步骤运行之前都要由操作者批准 spec，所以最后运行下面的 finish 命令，而不是接着去实现它。
</spec>""",
        {
            "feature_named": "提示词中对该 feature 的称呼。",
            "spec_cmd": "字面的 `regin feature spec` 写入命令，已填入该 feature 的 id，spec 文件用占位符表示。",
        },
    ),
    t.FINISH_SURFACE_ID: (
        """<finish>
这项工作由一个 regin 任务启动。运行下面的命令是唯一能把任务标记为完成、并释放依赖它的一切的操作；{{session_end}}
{{order}}
   {{finish_cmd}} --reason '<what you did, and why>'
reason 不是走形式：regin 会把它作为你的报告贴在任务上，它是不读完整个会话的人能看到的关于本次运行的唯一说明。写清你实际做了什么、做了哪些决定、有意留下了什么——几句话即可，不要贴记录。
如果你没能完成，用 `--status failed --reason '<what is blocking it>'` 运行同一条命令。这份报告会作为一个未关闭的讨论串送达下一次尝试，所以要写给接手的人看。
</finish>""",
        {
            "session_end": "报告被接受后会话会怎样——自动关闭版本或保持打开版本。",
            "order": "完成之前必须先做的事——外部跟踪版本或原生版本。",
            "finish_cmd": "字面的 `regin task finish <task id> --run <run id>` 命令。",
        },
    ),
    t.FINISH_SESSION_CLOSES_SURFACE_ID: (
        "你的会话会在该命令被接受的那一轮结束时关闭，所以等工作完成、没有别的要说时再运行它。"
        + _REFUSED_WHILE_QUEUED,
        {},
    ),
    t.FINISH_SESSION_STAYS_SURFACE_ID: (
        "运行之后你的会话仍保持打开，所以工作一完成就运行它，不要等着被叫停。"
        + _REFUSED_WHILE_QUEUED,
        {},
    ),
    t.FOLLOWUP_OMITTED_SURFACE_ID: (
        "（为放下内容省略了 {{dropped}} 条较早的评论{{plural}}；保留的是最近的那些。）",
        {
            "dropped": "被丢弃的较早评论条数。",
            "plural": "英文复数后缀 `s`；恰好丢弃一条或非英文 locale 时为空。保留此占位使中英变量集一致。",
        },
    ),
    t.FINISH_BASE_UNNAMED_SURFACE_ID: ("本次运行所基于的分支", {}),
    t.FINISH_ORDER_LINKED_SURFACE_ID: (
        "运行之前：先在关联的 issue 上记录工作并改动其状态——regin 会在该命令落地时重新读取"
        "该 issue，之后再改的状态不会反映到任务上。",
        {},
    ),
    t.FINISH_ORDER_NATIVE_SURFACE_ID: (
        "运行之前：把本次运行的工作合并回 {{target}}——这次合并是报告完成的前提，不是可选"
        "步骤，因为依赖本任务的一切都会被释放到那个分支上，只能看到已经合入的内容。",
        {"target": "指定的基础分支；运行未指定基础分支时为一个泛指短语。"},
    ),
    t.FINISH_ORDER_DEFECTS_SURFACE_ID: (
        "本任务是为修复 {{defects}} 而切出的。完成任务并不会关闭缺陷，而且只要它修复的缺陷"
        "仍有未关闭的，`task finish` 就会拒绝以 done 完成。修复验证之后，逐个关闭它们，并写明"
        "本可以发现该缺陷的检查：\n{{close_cmds}}\n如果没有修好，就让它保持打开，改用 "
        "`--status failed` 完成。",
        {
            "defects": "未关闭的缺陷，形如 `defect #N` / `defects #N, #M`。",
            "close_cmds": "每个缺陷一条字面的 `regin defects close <id> --check …` 命令，缩进，每行一条。",
        },
    ),
}

for _surface_id, (_body, _descriptions) in _ZH.items():
    register_localization(_surface_id, ZH_CN, body=_body,
                          variable_descriptions=_descriptions)
