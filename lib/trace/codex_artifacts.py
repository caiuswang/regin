"""Codex media references, independent of the inference and tool ledger.

Inline payloads are a parser-only side channel for the artifact storage
consumer. A captured key identifies that payload; parsing does not persist it.
"""
from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import unquote, urlsplit

_IMAGE_KINDS = {'ImageView', 'imageView', 'ImageGeneration', 'imageGeneration'}
_OUTPUT_KINDS = {'function_call_output', 'custom_tool_call_output'}


def _dict(value):
    return value if isinstance(value, dict) else {}


def _text(value):
    return value if isinstance(value, str) and value else None


def _unavailable(reason):
    return {'type': 'unavailable', 'reason': reason}


def _split_url(value):
    try:
        return urlsplit(value)
    except ValueError:
        return None


def _local(path):
    if not _text(path):
        return _unavailable('缺少图片路径')
    parsed = _split_url(path)
    if parsed is None:
        return _unavailable('无效的本地图片地址')
    if parsed.scheme == 'file':
        if parsed.netloc not in ('', 'localhost'):
            return _unavailable('不支持非本机 file 地址')
        path = unquote(parsed.path)
    elif parsed.scheme:
        return _unavailable('不支持的本地图片地址')
    return {'type': 'local', 'path': path}


def image_mime(raw):
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if raw.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if raw.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif'
    if raw.startswith(b'RIFF') and raw[8:12] == b'WEBP':
        return 'image/webp'
    return None


def _inline(value, mime, key, parts):
    if not _text(value):
        return _unavailable('缺少图片数据')
    if value.startswith('data:'):
        header, sep, value = value.partition(',')
        if not sep or not header.endswith(';base64'):
            return _unavailable('不支持的图片 data URL')
        mime = header[5:-7]
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, TypeError):
        return _unavailable('无效的图片 base64')
    detected = image_mime(raw)
    if not detected or (mime and mime != detected):
        return _unavailable('不支持的图片类型或 MIME 不匹配')
    parts[key] = {'media_type': detected, 'data_b64': value}
    return {'type': 'captured', 'key': key, 'mime': detected}


def _url_or_data(value, mime, key, parts):
    if not _text(value):
        return _unavailable('缺少图片结果')
    parsed = _split_url(value)
    if parsed is None:
        return _unavailable('无效的图片地址')
    if parsed.scheme in ('http', 'https') and parsed.netloc:
        return {'type': 'remote', 'url': value}
    return _inline(value, mime, key, parts)


def _generated(item, key, parts):
    if item.get('status') == 'failed':
        return _unavailable(str(_generation_failure(item)))
    result = item.get('result')
    record = _dict(result)
    path = item.get('savedPath') or item.get('saved_path') or record.get('path')
    if path:
        return _local(path)
    mime = record.get('mimeType') or record.get('mime_type')
    value = record.get('url') or record.get('data') or result
    return _url_or_data(value, mime, key, parts)


def _blocks(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return []
    if isinstance(value, dict):
        value = value.get('content') or value.get('output')
    return value if isinstance(value, list) else []


def _media_blocks(value):
    return [b for b in _blocks(value)
            if isinstance(b, dict) and b.get('type') in ('image', 'input_image')]


def _block_locator(block, key, parts):
    if block.get('type') == 'input_image':
        return _url_or_data(block.get('image_url'), None, key, parts)
    return _inline(block.get('data'), block.get('mimeType'), key, parts)


def _source(rec):
    payload = _dict(rec.get('payload'))
    if rec.get('type') == 'event_msg' and payload.get('type') in ('item_started', 'item_completed'):
        item = _dict(payload.get('item'))
        if item.get('type') in _IMAGE_KINDS or item.get('type') == 'McpToolCall':
            return item, item.get('id'), payload.get('type') == 'item_completed'
    if rec.get('type') == 'response_item' and payload.get('type') in _OUTPUT_KINDS:
        return payload, payload.get('call_id') or payload.get('id'), True
    return {}, None, False


def _locators(item, make_key, parts):
    kind = item.get('type')
    if kind in ('ImageView', 'imageView'):
        return 'image_view', [_local(item.get('path'))]
    if kind in ('ImageGeneration', 'imageGeneration'):
        return 'image_generation', [_generated(item, make_key(0), parts)]
    value = item.get('result') if kind == 'McpToolCall' else item.get('output')
    return 'tool_result', [_block_locator(b, make_key(i), parts)
                           for i, b in enumerate(_media_blocks(value))]


def _record_failure(item, source_id, terminal, stamp, failures):
    if item.get('type') not in ('ImageGeneration', 'imageGeneration') or not terminal:
        return
    failures.pop(source_id, None)
    if item.get('status') == 'failed':
        failures[source_id] = {
            'locator': _unavailable(_generation_failure(item)),
            'status': 'failed', 'origin': 'image_generation', 'timestamp': stamp,
        }


def _apply_failures(artifacts, parts, failures):
    for key, artifact in artifacts.items():
        failure = failures.get(artifact['source_id'])
        if failure:
            artifact.update(failure)
            parts.pop(key, None)


def extract_artifacts(records, trace_id):
    from lib.trace.codex_transcript import entry_key
    artifacts, parts, completed = {}, {}, set()
    failures = {}
    for ordinal, rec in enumerate(records):
        item, source_id, terminal = _source(rec)
        if not item:
            continue
        source_id = source_id or entry_key(trace_id, f'artifact-entry:{ordinal}')
        if source_id in completed and not terminal:
            continue
        _record_failure(item, source_id, terminal, rec.get('timestamp'), failures)
        make_key = lambda block, sid=source_id: _artifact_key(trace_id, sid, block)
        origin, locators = _locators(item, make_key, parts)
        for block, locator in enumerate(locators):
            key = make_key(block)
            artifacts[key] = {
                'id': key, 'trace_id': trace_id, 'source_id': source_id,
                'origin': origin, 'kind': 'image', 'locator': locator,
                'timestamp': rec.get('timestamp'), 'block_index': block,
                'status': 'failed' if item.get('status') == 'failed' else ('completed' if terminal else 'started'),
            }
        if terminal:
            completed.add(source_id)
    _apply_failures(artifacts, parts, failures)
    return tuple(artifacts.values()), parts


def _artifact_key(trace_id, source_id, block):
    identity = json.dumps([trace_id, source_id, block], ensure_ascii=False)
    return 'artifact-' + hashlib.sha256(identity.encode()).hexdigest()[:32]


def _clean_media_block(block):
    if isinstance(block, dict) and block.get('type') in ('image', 'input_image'):
        return {'type': 'text', 'text': '[图片产物]'}
    return block


def _clean_blocks(value):
    if isinstance(value, list):
        return [_clean_media_block(block) for block in value]
    if isinstance(value, dict):
        key = 'content' if value.get('content') else 'output'
        if isinstance(value.get(key), list):
            return {**value, key: [_clean_media_block(block) for block in value[key]]}
    return value


def _generation_failure(item):
    failure = item.get('failure') or item.get('error') or '图片生成失败'
    if isinstance(failure, dict):
        failure = failure.get('message')
    if not _text(failure) or failure.startswith('data:image/'):
        return '图片生成失败'
    return failure


def sanitized_item(item):
    kind = item.get('type')
    if kind == 'McpToolCall':
        return {**item, 'result': sanitized_output(item.get('result'))}
    if kind in ('ImageGeneration', 'imageGeneration'):
        if item.get('status') == 'failed':
            return {**item, 'result': None, 'error': _generation_failure(item)}
        return {**item, 'result': '[图片产物]' if item.get('result') else None}
    return item


def sanitized_output(output):
    if isinstance(output, str):
        try:
            parsed = json.loads(output)
        except ValueError:
            return output
        cleaned = _clean_blocks(parsed)
        return json.dumps(cleaned, ensure_ascii=False) if cleaned != parsed else output
    return _clean_blocks(output)


def post_artifacts(usage, *, agent_id=None):
    """Re-post mutable locators independently of the terminal-tool seen cache."""
    from lib.hook_plugin import post_span
    from lib.trace.codex_transcript import _rec_iso
    for artifact in usage.artifacts:
        attributes = {'artifact': artifact, 'transcript_source': True}
        if agent_id:
            attributes['agent_id'] = agent_id
        stamp = _rec_iso(artifact.get('timestamp'))
        post_span(trace_id=artifact['trace_id'], span_id=artifact['id'],
                  name='artifact', attributes=attributes, start_time=stamp,
                  end_time=stamp, status_code='ERROR' if artifact['status'] == 'failed' else 'OK')
