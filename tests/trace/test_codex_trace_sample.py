"""从指定 Codex 父线程提取的记录形状，正文、路径及身份均已替换。"""

import json
from collections import Counter

from lib.providers import registry
from lib.trace.trace_service.queries import fetch_session_projection
from tests.trace.test_codex_transcript import _import, _install, _usage_totals

SID = '10000000-0000-4000-8000-000000000001'
CHILD = '10000000-0000-4000-8000-000000000002'


def _check_conversation(spans):
    def values(name, field):
        return [s['attributes'][field] for s in spans if s['name'] == name]

    assert values('prompt', 'text') == ['检查样本']
    assert values('prompt', 'prompt_id') == ['turn-sample']
    assert values('assistant_response', 'text') == ['开始检查', '检查结束']
    assert values('assistant.thinking', 'thinking_text') == ['公开摘要']
    encoded = json.dumps(spans, ensure_ascii=False)
    for omitted in ('配置占位', '工具声明占位', '开发者上下文占位', '运行环境占位',
                    '私有推理占位', '命令包装器占位', '信件密文占位', 'gAAAAA'):
        assert omitted not in encoded


def _check_tools(tools):
    command = tools['command']
    assert (command['command'], command['stdout']) == ('echo sample', 'sample\n')
    assert tools['lookup']['tool_name'] == 'mcp__example__lookup'
    assert '找到记录' in tools['lookup']['output']
    notice = tools['notice']
    assert (notice['user_message_title'], notice['user_message']) == ('进度', '第一段\n\n第二段')
    assert 'delivered' in notice['output']


def _check_collaboration(spans, tools):
    starts = [s['attributes'] for s in spans if s['name'] == 'subagent.start']
    stops = [s['attributes'] for s in spans if s['name'] == 'subagent.stop']
    assert [s['agent_id'] for s in starts] == [CHILD]
    assert [s['agent_id'] for s in stops] == [CHILD]
    assert starts[0]['launch_tool_use_id'] == 'spawn'
    assert tools['spawn']['collaboration_operation'] == 'spawn_agent'
    assert tools['spawn']['collaboration_message_encrypted']
    assert tools['spawn']['agent_ids'] == [CHILD]
    assert tools['send']['collaboration_message'] == '继续检查'
    assert tools['wait']['status'] == 'completed'
    assert CHILD in tools['wait']['output']
    for key in ('letter-mixed', 'letter-final'):
        assert tools[key]['collaboration_sender'] == '/root/worker'
        assert tools[key]['collaboration_recipients'] == ['/root']
    assert tools['letter-mixed']['collaboration_message_encrypted']
    assert '检查完毕' in tools['letter-final']['collaboration_message']


def test_codex_trace_sample_coverage(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('REGIN_TURN_TRACE_STATE_DIR', str(tmp_path / 'seen'))
    monkeypatch.setattr(registry, '_provider_overrides', lambda pid: {})
    _install(tmp_path / '.codex/sessions', 'message_coverage.jsonl', SID, '2026/01/01')
    _import(SID)

    spans, _ = fetch_session_projection(SID)
    _check_conversation(spans)
    tool_attrs = [s['attributes'] for s in spans if s['name'].startswith('tool.')]
    ids = ['command', 'lookup', 'notice', 'spawn', 'send', 'wait', 'letter-mixed', 'letter-final']
    assert Counter(a['tool_use_id'] for a in tool_attrs) == Counter(ids)
    tools = {a['tool_use_id']: a for a in tool_attrs}
    _check_tools(tools)
    _check_collaboration(spans, tools)
    usage = _usage_totals(SID)
    assert (usage['n'], usage['i'] + usage['c'], usage['o']) == (2, 30, 12)
