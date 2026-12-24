from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime
from queue import Empty, SimpleQueue

from lib.activity_log import get_activity_logger
from lib.notifications import hub
from lib.trace.codex_command import input_attrs, output_attrs, terminal_status
from lib.trace.codex_transcript import entry_key

log = get_activity_logger("agent_codex")
OUTPUT_DELTA = "item/commandExecution/outputDelta"


@dataclass
class Command:
    turn_id: str
    item_id: str
    started: datetime
    command: str | None = None
    cwd: str | None = None
    output: str | None = None
    dropped: int = 0
    exit_code: int | None = None
    status: str = "inProgress"
    ended: datetime | None = None
    result_received: bool = False
    issued: bool = False

    def update_input(self, item: dict) -> None:
        if isinstance(item.get("command"), str) and item["command"]:
            self.command = item["command"]
        if isinstance(item.get("cwd"), str) and item["cwd"]:
            self.cwd = item["cwd"]

    def append(self, delta: str) -> None:
        if self.dropped:
            self.dropped += len(delta.encode())
            return
        attrs = output_attrs((self.output or "") + delta, self.dropped)
        self.output, self.dropped = attrs["stdout"], attrs.get("stdout_truncated_bytes", 0)

    def complete(self, item: dict) -> None:
        self.update_input(item)
        if isinstance(output := item.get("aggregatedOutput"), str):
            self.output, self.dropped = None, 0
            self.append(output)
        code = item.get("exitCode")
        self.exit_code = code if type(code) is int else None
        status = terminal_status(item.get("status"))
        self.result_received = status != "unknown"
        self.finish(status)

    def finish(self, status: str) -> None:
        self.status, self.ended = status, datetime.now()

    def activity_update(self) -> dict:
        return {"sessionUpdate": "tool_call", "toolCallId": f"{self.turn_id}\x00{self.item_id}",
                "title": self.command[:200] if self.command else "Shell · Command unknown",
                "status": "in_progress" if self.ended is None else "completed"}

    def span(self, thread_id: str) -> tuple[dict, dict]:
        key = entry_key(thread_id, f"{self.turn_id}\x00{self.item_id}")
        attrs = {**input_attrs(self.command, self.cwd), **output_attrs(self.output, self.dropped),
                 "tool_name": "Bash", "tool_use_id": self.item_id,
                 "codex_command_thread_id": thread_id, "codex_command_turn_id": self.turn_id,
                 "source_prompt_id": self.turn_id,
                 "codex_command_live": True, "codex_command_started": self.issued, "codex_command_result": self.result_received,
                 "status": self.status, "exitCode": self.exit_code}
        code = "OK" if self.status == "completed" else "ERROR"
        return ({"trace_id": thread_id, "span_id": f"codex-command-{key}", "name": "tool.Bash",
                 "start_time": self.started.isoformat(),
                 "end_time": self.ended.isoformat() if self.ended else None,
                 "duration_ms": int((self.ended - self.started).total_seconds() * 1000)
                 if self.ended else 0,
                 "status_code": code if self.ended else "PENDING", "attributes": attrs}, attrs)


class CommandExecutions:
    def __init__(self, thread_id: str, activity) -> None:
        self._thread_id = thread_id
        self._activity = activity
        self._items: dict[tuple[str, str], Command] = {}
        self._ended_turns: set[str] = set()
        self._writes: SimpleQueue = SimpleQueue()
        self._worker: threading.Thread | None = None

    def item(self, turn_id: str, item: dict, *, completed: bool) -> None:
        key = turn_id, item["id"]
        command = self._items.get(key)
        if not completed and (turn_id in self._ended_turns or (command and command.ended)):
            return
        if command is None:
            command = self._items[key] = Command(*key, started=datetime.now())
        if completed:
            command.complete(item)
        else:
            command.issued = True
            command.update_input(item)
        self._publish(command)

    def delta(self, params: dict) -> None:
        turn_id, item_id = params.get("turnId"), params.get("itemId")
        if not isinstance(turn_id, str) or not isinstance(item_id, str):
            return
        command = self._items.get((turn_id, item_id))
        delta = params.get("delta")
        if command is not None and command.ended is None and isinstance(delta, str) and delta:
            command.append(delta)
            self._publish(command)

    def end_turn(self, turn_id: str, status: str | None) -> None:
        self._ended_turns.add(turn_id)
        self._settle("interrupted" if status == "interrupted" else "unknown", turn_id)

    def disconnect(self) -> None:
        self._settle("unknown")
        if self._worker is not None:
            self._writes.put(None)

    def _settle(self, status: str, turn_id: str | None = None) -> None:
        for command in self._items.values():
            if command.ended is None and (turn_id is None or turn_id == command.turn_id):
                command.finish(status)
                self._publish(command)

    def _publish(self, command: Command) -> None:
        self._activity.apply(command.activity_update())
        self._writes.put(command.span(self._thread_id))
        if self._worker is None:
            self._worker = threading.Thread(target=self._write_spans, daemon=True,
                                            name="codex-command-trace")
            self._worker.start()

    def _write_spans(self) -> None:
        from lib.trace.trace_service import ingest_session_spans, projection_cache

        while (first := self._writes.get()) is not None:
            batch, stopped = self._drain(first)
            try:
                ingest_session_spans(list(batch.values()))
                hub.broadcast_event(hub.TRACE_SPANS_EVENT, {
                    "trace_id": self._thread_id, "span_ids": list(batch),
                    "epoch": projection_cache.epoch([self._thread_id]),
                }, topic=f"trace:{self._thread_id}")
            except Exception:
                log.error("codex_command_trace_failed", trace_id=self._thread_id, exc_info=True)
            if stopped:
                return

    def _drain(self, first: tuple[dict, dict]) -> tuple[dict, bool]:
        batch = {first[0]["span_id"]: first}
        for _ in range(127):
            try:
                entry = self._writes.get_nowait()
            except Empty:
                break
            if entry is None:
                return batch, True
            batch[entry[0]["span_id"]] = entry
        return batch, False
