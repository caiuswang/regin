# Codex 审批和命令记录验收用例

对应 feature #218。规格由 `.venv/bin/python cli/regin.py feature spec 218` 读取。自动化浏览器用例见 [Playwright 规格](../../frontend/tests/f218-codex-approval.spec.js)。

## Terminal 准备

在仓库根目录确认 `codex --version` 和 `codex login status`。在单独的终端启动隔离的 regin 服务。

```sh
REGIN_E2E_SCRATCH=$(mktemp -d /tmp/regin-codex-acceptance.XXXXXX) \
  REGIN_E2E_API_PORT=18322 REGIN_AGENT_SDK__ENABLED=true \
  node frontend/scripts/e2e-server.mjs
```

用测试账号登录 `POST /api/auth/login`。后续请求携带 `Authorization: Bearer <token>`。工作目录另用 `mktemp -d` 创建，保证目录内没有 `.f218-codex-fixture`，以便启动真实 Codex。权限用例只操作临时目录中的测试文件，受管网络用例访问事先选定的测试服务。

C04 需要 Codex 提供 `request_permissions` 工具。可用 `codex features list` 检查测试配置，支持该开关的版本可在测试实例的 Codex 启动命令加上 `--enable request_permissions_tool`。记录开关状态和 CLI 版本。浏览器用例可在 `frontend` 下运行 `./node_modules/.bin/playwright test tests/f218-codex-approval.spec.js`。

| 操作 | 接口和输入 |
|---|---|
| 直接启动 | `POST /api/agent-runs`，提交 `provider: "codex"`、`cwd`、`prompt` 和 `permission_mode`，记录 `trace_id` |
| 任务启动 | `POST /api/tasks` 创建任务，`POST /api/tasks/<id>/arm` 选择同一配置，`POST /api/tasks/<id>/run` 启动 |
| 读取待处理请求 | `GET /api/agent-messages/blockers`，按 `trace_id` 筛选，记录 `approval.scope` 和 `approval.target` |
| 提交决定 | `POST /api/sessions/<trace_id>/bridge-decide`，传入 `behavior: "allow"` 或 `"deny"`，以及 `tool_use_id: <approval.target>` |
| 查看命令与实时状态 | `GET /api/sessions/<trace_id>/map` 列出命令 span，`GET /api/sessions/<trace_id>/spans/<span_id>/content` 查看命令详情，`GET /api/bridge/screen-states` 查看会话实时状态 |
| 中断、停止与接管 | 分别调用 `POST /api/agent-runs/<trace_id>/interrupt`、`POST /api/agent-runs/<trace_id>/stop`。确认旧运行已退出后，以 `resume: <trace_id>` 调用启动接口 |

## 用例

| ID | Given | When | Then |
|---|---|---|---|
| C01 命令审批 | 选择会请求审批的权限配置，准备一条只写入临时标记文件的命令 | 让 Codex 以需要批准的方式执行。选取提供相应选项的独立请求分别拒绝、批准 | 卡片显示实际命令和工作目录。拒绝后标记不存在，批准后才写入。重复提交旧目标返回 `delivered: false` |
| C02 文件修改审批 | 用 `plan` 权限模式准备两个独立的临时测试文件 | 明确要求 Codex 使用文件修改工具。收到文件修改审批后，分别拒绝和批准 | 请求关联拟改文件。只有批准的修改生效。包含会话级 `grantRoot` 的请求显示该范围，批准选项不可用 |
| C03 受管网络 | 目标环境启用了受管网络，测试服务可以查访问日志 | 要求 Codex 访问测试主机的无副作用地址。对独立请求分别拒绝和批准 | 卡片明确显示主机及协议。服务只收到获准的访问。若环境直接允许或阻断连接且未产生审批，记录为未覆盖 |
| C04 回合级权限 | 使用 `plan` 模式，有两个原本不可写的临时文件 | 要求 Codex 通过 `request_permissions` 仅申请其中一个文件的写权限。对独立请求分别拒绝和批准，随后在下一回合检查同一文件的写权限 | 拒绝不落盘。批准仅使本回合内卡片列出的文件可写。另一文件及下一回合仍需独立授权 |
| C05 启动路径与撤销 | 分别启动直接会话、任务运行和接管会话，共用同一测试配置 | 在每种入口产生未决请求，重复读取。对独立请求分别决定、中断或停止 | 未决请求在读取后保留，处置后从待处理列表移除，已撤销目标无法决定。接管恢复原线程 ID |
| C06 实时命令与历史 | 会话运行带引号和管道的命令，并让命令先输出一行、等待片刻再输出第二行 | 读取执行中和完成后的记录。另执行 `printf '%s\\n' 'f218-exit'; exit 9`，将成功命令原样再执行一次，然后重载会话 | 保留命令文本、工作目录和输出次序。失败退出码为 9。每次执行只有一张卡，相同命令的两次执行各保留一张 |
| C07 双入口与等待状态 | 同一命令审批同时出现在会话和待处理入口 | 用两个标签页打开会话，刷新其中一页，从另一页处理请求 | 未决时实时状态与命令卡都显示等待审批。刷新恢复请求，一处处理后，两处均撤下该请求 |
