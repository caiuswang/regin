"""Merge individual handler responses into a single HookResponse.

Precedence rules follow the Claude Code hooks spec and our registry contract:

  permission_decision:  deny  > defer > ask > allow
  decision (block):     any "block" wins
  continue_ == False:   any False wins (stop_reason from first to set it)
  suppress_output:      AND across handlers that set it (default True if
                        nothing set, since we don't want to spam stdout)
  additional_context:   joined in priority order with "\n---\n"
  updated_input:        last writer wins; warn if >1 writer
  exit_code:            max across handlers (2 dominates 0)
"""

from __future__ import annotations

import json
import sys
from typing import Iterable

from .core import HookResponse  # noqa: F401


_PERMISSION_RANK = {'allow': 0, 'ask': 1, 'defer': 2, 'deny': 3}


def _merge_last_writer_fields(out: HookResponse, r: HookResponse, counts: dict) -> None:
    """Last-writer-wins fields, plus collision counters for the warnings."""
    if r.session_title is not None:
        out.session_title = r.session_title
    if r.retry is not None:
        out.retry = r.retry
    if r.updated_mcp_tool_output is not None:
        counts['mcp_output'] += 1
        out.updated_mcp_tool_output = r.updated_mcp_tool_output
    if r.updated_input is not None:
        counts['updated_input'] += 1
        out.updated_input = r.updated_input


def _merge_permissions(out: HookResponse, r: HookResponse) -> None:
    """Permission-request (deny-sticky) and ranked permission decisions."""
    if r.permission_request_decision is not None:
        # deny wins over allow per spec: if a later handler allows but
        # an earlier handler denied, keep the deny.
        cur = out.permission_request_decision
        if cur is None or cur.behavior != 'deny':
            out.permission_request_decision = r.permission_request_decision

    if r.permission_decision is not None:
        cur = out.permission_decision
        if cur is None or _PERMISSION_RANK[r.permission_decision] > _PERMISSION_RANK[cur]:
            out.permission_decision = r.permission_decision
            out.permission_reason = r.permission_reason
        elif _PERMISSION_RANK[r.permission_decision] == _PERMISSION_RANK.get(cur, -1):
            if r.permission_reason:
                out.permission_reason = (
                    (out.permission_reason + '\n\n' + r.permission_reason)
                    if out.permission_reason else r.permission_reason
                )


def _merge_block_and_continue(out: HookResponse, r: HookResponse) -> None:
    """Block decision (any wins) and continue_ (any False wins)."""
    if r.decision == 'block':
        out.decision = 'block'
        out.decision_reason = (
            (out.decision_reason + '\n\n' + r.decision_reason)
            if (out.decision_reason and r.decision_reason)
            else (r.decision_reason or out.decision_reason)
        )

    if r.continue_ is False:
        out.continue_ = False
        if out.stop_reason is None:
            out.stop_reason = r.stop_reason


def _merge_output_text(out: HookResponse, r: HookResponse, contexts: list[str]) -> None:
    """suppress_output (AND), system_message (joined), additional_context."""
    if r.suppress_output is not None:
        if out.suppress_output is None:
            out.suppress_output = r.suppress_output
        else:
            out.suppress_output = bool(out.suppress_output and r.suppress_output)

    if r.system_message:
        out.system_message = (
            (out.system_message + '\n' + r.system_message)
            if out.system_message else r.system_message
        )

    if r.additional_context:
        contexts.append(r.additional_context.strip())


def _warn_collisions(counts: dict) -> None:
    """Warn when more than one handler wrote a last-writer-wins field."""
    if counts['updated_input'] > 1:
        sys.stderr.write(
            f'[hook_manager] warning: {counts["updated_input"]} handlers set '
            f'updated_input; last writer kept.\n'
        )
    if counts['mcp_output'] > 1:
        sys.stderr.write(
            f'[hook_manager] warning: {counts["mcp_output"]} handlers set '
            f'updated_mcp_tool_output; last writer kept.\n'
        )


def merge_responses(responses: Iterable[HookResponse]) -> HookResponse:
    """Reduce an ordered iterable of responses to a single response.

    Order matters for `additional_context` concatenation and for which
    handler's `updated_input` is kept when multiple set it (last wins).
    """
    out = HookResponse()
    contexts: list[str] = []
    counts = {'updated_input': 0, 'mcp_output': 0}

    for r in responses:
        if r is None:
            continue
        _merge_last_writer_fields(out, r, counts)
        _merge_permissions(out, r)
        _merge_block_and_continue(out, r)
        _merge_output_text(out, r, contexts)
        out.exit_code = max(out.exit_code, r.exit_code or 0)

    if contexts:
        out.additional_context = '\n---\n'.join(contexts)

    _warn_collisions(counts)

    return out


# Events whose harness response schema does not accept suppressOutput.
# PreToolUse/PostToolUse/PostToolUseFailure have strict permission/block
# shapes; PermissionRequest/PermissionDenied use structured decision objects.
_SUPPRESS_OUTPUT_BLOCKED = frozenset({
    'PreToolUse',
    'PostToolUse',
    'PostToolUseFailure',
    'PermissionRequest',
    'PermissionDenied',
})


def _top_level_fields(event: str, merged: HookResponse) -> dict:
    """Serialize the top-level (non hookSpecificOutput) response fields."""
    out: dict = {}
    if merged.continue_ is not None:
        out['continue'] = merged.continue_
    if merged.stop_reason:
        out['stopReason'] = merged.stop_reason
    if event not in _SUPPRESS_OUTPUT_BLOCKED:
        if merged.suppress_output is not None:
            out['suppressOutput'] = merged.suppress_output
        else:
            out['suppressOutput'] = True
    if merged.system_message:
        out['systemMessage'] = merged.system_message
    if merged.decision == 'block':
        out['decision'] = 'block'
        if merged.decision_reason:
            out['reason'] = merged.decision_reason
    return out


def _permission_request_decision_obj(prd) -> dict:
    """Build the PermissionRequest `decision` nested object."""
    decision_obj: dict = {'behavior': prd.behavior}
    if prd.updated_input is not None:
        decision_obj['updatedInput'] = prd.updated_input
    if prd.updated_permissions is not None:
        decision_obj['updatedPermissions'] = prd.updated_permissions
    if prd.message is not None:
        decision_obj['message'] = prd.message
    if prd.interrupt is not None:
        decision_obj['interrupt'] = prd.interrupt
    return decision_obj


def _event_scoped_specific_fields(event: str, merged: HookResponse, specific: dict) -> bool:
    """Event-scoped hookSpecificOutput fields — only emit when the event
    actually supports them per spec; otherwise we'd send junk. Returns whether
    any field was set."""
    touched = False
    if merged.session_title is not None and event == 'UserPromptSubmit':
        specific['sessionTitle'] = merged.session_title
        touched = True
    if merged.retry is not None and event == 'PermissionDenied':
        specific['retry'] = merged.retry
        touched = True
    if merged.updated_mcp_tool_output is not None and event == 'PostToolUse':
        specific['updatedMCPToolOutput'] = merged.updated_mcp_tool_output
        touched = True

    # PermissionRequest has a uniquely rich output shape: `decision` as a
    # nested object with behavior/updatedInput/updatedPermissions/message/
    # interrupt. Only emit on PermissionRequest per spec.
    prd = merged.permission_request_decision
    if prd is not None and event == 'PermissionRequest':
        specific['decision'] = _permission_request_decision_obj(prd)
        touched = True
    return touched


def _hook_specific_output(event: str, merged: HookResponse) -> tuple[dict, bool]:
    """Build the hookSpecificOutput payload; the bool flags whether any
    event-scoped field was set (i.e. whether to emit the block at all)."""
    specific: dict = {'hookEventName': event}
    touched = False
    if merged.additional_context:
        specific['additionalContext'] = merged.additional_context
        touched = True
    if merged.permission_decision is not None:
        specific['permissionDecision'] = merged.permission_decision
        if merged.permission_reason:
            specific['permissionDecisionReason'] = merged.permission_reason
        touched = True
    if merged.updated_input is not None:
        specific['updatedInput'] = merged.updated_input
        touched = True

    if _event_scoped_specific_fields(event, merged, specific):
        touched = True

    return specific, touched


def response_to_json(event: str, merged: HookResponse) -> dict:
    """Serialize the merged response to the JSON shape Claude Code expects."""
    out = _top_level_fields(event, merged)
    specific, touched = _hook_specific_output(event, merged)
    if touched:
        out['hookSpecificOutput'] = specific
    return out


# ── Kimi Code output contract ──────────────────────────────────────────
#
# Kimi Code understands a far smaller hook-output surface than Claude. Per
# https://www.kimi.com/code/docs/en/kimi-code-cli/customization/hooks.html the
# ONLY JSON it parses is a permission decision on a blockable tool event:
#
#     {"hookSpecificOutput": {"permissionDecision": "deny",
#                             "permissionDecisionReason": "..."}}
#
# Every other stdout byte is treated as plain text — shown to the user and, on
# exit-0 prompt/session events, appended to the model's context. Claude-only
# fields (suppressOutput, systemMessage, decision/reason, additionalContext)
# have no meaning here: emitting them makes Kimi render raw JSON like
# `{"suppressOutput": true}` in its UI (the bug this contract avoids).

# Events on which Kimi appends an exit-0 hook's stdout to the model context.
# We use this to inject `additional_context` as PLAIN TEXT, since Kimi has no
# `additionalContext` JSON field the way Claude does.
#
# The set is this narrow because Kimi Code 0.29.1 only reads hook stdout back
# on the prompt path (`runPromptSubmitHook`); every other event's stdout is
# piped and discarded, so listing e.g. PostToolUse here would emit bytes no
# model ever sees. Handlers with PostToolUse feedback park it instead and
# replay it on the next prompt (`rule_check.handle_prompt`).
_KIMI_CONTEXT_EVENTS = frozenset({'UserPromptSubmit', 'SessionStart'})


def kimi_response_text(event: str, merged: HookResponse) -> str:
    """Serialize a merged response to Kimi Code's hook-output contract.

    Returns the exact bytes to write to stdout, or '' when there is nothing
    actionable (so the runner can stay completely silent rather than printing
    a Claude-shaped object Kimi would display verbatim).
    """
    if event == 'PreToolUse' and merged.permission_decision in ('allow', 'deny'):
        specific = {'hookEventName': event,
                    'permissionDecision': merged.permission_decision}
        if merged.permission_reason:
            specific['permissionDecisionReason'] = merged.permission_reason
        return json.dumps({'hookSpecificOutput': specific}, ensure_ascii=False)
    if merged.additional_context and event in _KIMI_CONTEXT_EVENTS:
        # Plain text — Kimi appends exit-0 stdout to the prompt/session context.
        return merged.additional_context
    return ''


def kimi_block_reason(merged: HookResponse) -> str:
    """Plain-text reason Kimi shows when a hook blocks via exit code 2.

    Kimi has no JSON `decision`/`reason` field — a block is communicated by
    exiting 2 with the reason on stderr. Empty string means no reason to emit.

    `additional_context` rides along: on a blockable event the reason is the
    only string Kimi puts in front of the model, so dropping it there would
    discard the rule-violation body the handler produced.
    """
    reason = merged.decision_reason or merged.stop_reason or ''
    context = (merged.additional_context or '').strip()
    if not context:
        return reason
    return f'{reason}\n\n{context}' if reason else context


# ── Antigravity (`agy`) strict protojson output contract ───────────────

_AGY_INJECT_EVENTS = frozenset({'SessionStart', 'PreInvocation', 'UserPromptSubmit'})


def _agy_decision_obj(decision: str, reason: str) -> dict:
    out: dict = {'decision': decision}
    if reason:
        out['reason'] = reason
    return out


def _agy_pre_tool_use(merged: HookResponse) -> dict:
    if merged.permission_decision == 'deny' or merged.decision == 'block':
        reason = merged.permission_reason or merged.decision_reason or merged.stop_reason or ''
        return _agy_decision_obj('deny', reason)
    if merged.permission_decision == 'ask':
        reason = merged.permission_reason or merged.decision_reason or ''
        return _agy_decision_obj('ask', reason)
    if merged.updated_input is not None:
        return {'decision': 'allow', 'overwrite': merged.updated_input}
    return {}


def _agy_inject_event(merged: HookResponse) -> dict:
    if merged.decision == 'block':
        reason = merged.decision_reason or merged.stop_reason or merged.permission_reason or ''
        return {
            'injectSteps': [{'errorMessage': {'userMessage': reason}}],
            'terminationBehavior': 'terminate',
        }
    if merged.additional_context:
        return {
            'injectSteps': [{'systemMessage': {'systemMessage': merged.additional_context}}],
        }
    return {}


def _agy_stop(merged: HookResponse, raw: dict | None) -> dict:
    if raw and raw.get('continuation_active'):
        return {}
    if merged.decision == 'block':
        out: dict = {'decision': 'continue'}
        reason = merged.decision_reason or merged.stop_reason or ''
        if reason:
            out['reason'] = reason
        return out
    return {}


def agy_response_to_json(
    event: str,
    merged: HookResponse,
    raw: dict | None = None,
) -> dict:
    """Serialize a merged response to Antigravity's strict protojson contract.

    Never emits Claude-only fields (`suppressOutput`, `hookSpecificOutput`).
    PostToolUse / PostToolUseFailure and unrecognized events always return `{}`.
    """
    if event == 'PreToolUse':
        return _agy_pre_tool_use(merged)
    if event in _AGY_INJECT_EVENTS:
        return _agy_inject_event(merged)
    if event == 'Stop':
        return _agy_stop(merged, raw)
    return {}
