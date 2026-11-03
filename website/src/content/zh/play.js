// Level 0 "Play the loop" — Chinese copy; non-text data is shared with the English module.

export { PT, P_COLS, P_TIMELINE, P_LEDGER, ROBOT_PALETTE, ROBOT_FRAME_1, ROBOT_FRAME_2, BUG_ROWS, BUG_PALETTE } from '../play.js'

export const P_TASKS = [
  ['#356', '规格 · F139'], ['#357', '构建 · F139'], ['#358', 'S1 — 接缝'], ['#359', 'S2 — 像素基础'],
  ['#360', 'S3 — 概览'], ['#361', 'S4 — 任务'], ['#362', 'S5 — 功能'],
  ['#363', 'S6 — 对话框 + 隐藏关卡'], ['#364', 'S7 — 集成'],
]

export const P_NODES = [
  ['S1', '接缝'], ['S2', '像素基础'], ['S3', '概览'], ['S4', '任务'],
  ['S5', '功能'], ['S6', '对话框'], ['S7–S9', '集成 → 验证'],
]

export const P_DEFECTS = [
  '计数器里的数字粘在一起',
  '分诊栏挡住了循环统计',
  '分组标题不符合设计稿',
]

export const P_STAGES = [
  { label: '新建功能', kicker: 'STAGE 1 · SPEC', title: '功能是一行记录。', screen: 'PIPELINE · NEW FEATURE', cmd: 'regin feature new  →  regin feature spec 139', body: '规格写在这一行上：意图、设计图、Gherkin 验收测试和切片表。规格步骤本身就是一次任务运行，所以可以让智能体来起草。' },
  { label: '任务', kicker: 'STAGE 2 · SLICE', title: '切片变成任务。', screen: 'PIPELINE · TASKS · F139', cmd: 'regin task slice-check · tail · transcribe', body: 'slice-check 拒绝没有可证伪验收项的行；transcribe 把每一行转录为带依赖边的任务。只有上游为空的任务一开始就是就绪状态。' },
  { label: '任务图', kicker: 'STAGE 3 · RUN', title: '按依赖顺序运行。', screen: 'TASKS · GRAPH VIEW', cmd: '/tasks?feature_id=139&view=graph', body: '就绪的任务被装配并作为智能体运行启动。一个任务完成后，依赖它的任务随即释放——S2 完成后，S3、S4 和 S5 同时启动。' },
  { label: '缺陷', kicker: 'STAGE 4 · COUNT', title: '声明哪里不对。', screen: 'DEFECTS · F139', cmd: 'regin defects open  →  close --check', body: '发现的任何问题都是记在该功能名下的缺陷，由修复任务来修。关闭缺陷时要写明本该发现它的那项检查。点一只虫子，或者按下按钮。' },
  { label: '发布', kicker: 'STAGE 5 · SHIP', title: '完成是一项声明。', screen: 'FEATURE #139 · LEDGER', cmd: 'regin feature ship 139', body: '运行结束不等于功能发布——发布是操作者的行为。发布之后才声明的缺陷就是一次逃逸，会增加一轮。' },
]

export const ACTION_LABELS = ['+ 新建功能', '转录切片', '▶ 运行就绪任务', '修复下一个缺陷', '发布 #139']
