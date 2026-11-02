"""Fixed-seed synthetic trace store for the sessions read-path benchmark.

Every row is a pure function of `(DatasetSpec, DATASET_VERSION)`: two builds
with the same spec are byte-for-byte the same population, which is what lets a
before/after p95 be compared at all. The shape mirrors what the live store
holds — turns rooted at a `prompt` closed by a `Stop` `turn` span, empty
launches, workflow / llm-stage origins, multi-repo and multi-feature sessions,
task-run attribution, runner/child aliases — plus the three edge populations
the spec names: one 10k-span session, shared ownership, and runs of sessions
sharing one `last_seen`.
"""

from __future__ import annotations

import hashlib
import json
import random
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

#: Bump whenever the generator's output changes; it keys the on-disk cache.
DATASET_VERSION = 1

_BASE = datetime(2026, 6, 1, 8, 0, 0)
_WORDS = ("archive", "trace", "feature", "migrate", "render", "session",
          "index", "pipeline", "defect", "verify", "kimi", "claude", "bench",
          "projection", "cursor", "facet", "schema", "alias", "worker")
_CHILD_NAMES = ("tool.Bash", "tool.Bash", "tool.Read", "tool.Edit",
                "assistant_response", "assistant.thinking", "rule.check")
REPOS = ("regin", "regin-ts", "claude-term", "atlas", "notes")
TAGS = ("bench-a", "bench-b")


@dataclass(frozen=True)
class DatasetSpec:
    sessions: int = 10_000
    spans: int = 1_000_000
    big_session_spans: int = 10_000
    features: int = 100
    seed: int = 198

    def cache_name(self, schema_sql: str) -> str:
        schema = hashlib.sha256(schema_sql.encode()).hexdigest()[:10]
        return (f"sessions-v{DATASET_VERSION}-s{self.seed}-n{self.sessions}"
                f"-p{self.spans}-b{self.big_session_spans}-{schema}.db")


SMALL = DatasetSpec(sessions=240, spans=12_000, big_session_spans=1_200,
                    features=12)


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}"


def _uuid(rng: random.Random) -> str:
    h = f"{rng.getrandbits(128):032x}"
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def _text(rng: random.Random, n: int) -> str:
    return " ".join(rng.choice(_WORDS) for _ in range(n))


class _Builder:
    def __init__(self, spec: DatasetSpec):
        self.spec = spec
        self.rng = random.Random(spec.seed)
        self.sessions: list[tuple] = []
        self.spans: list[tuple] = []
        self.span_pk = 0
        self.trace_ids: list[str] = []
        self.meta: dict = {"empty": [], "big": None, "shared": [],
                           "tie_groups": [], "aliases": []}

    def span_budget(self) -> list[int]:
        """Spans per session summing exactly to `spec.spans`."""
        s = self.spec
        n_empty = s.sessions // 10
        budgets = [4] * n_empty
        rest = s.sessions - n_empty - 1
        remaining = s.spans - 4 * n_empty - s.big_session_spans
        weights = [self.rng.uniform(0.3, 1.7) for _ in range(rest)]
        total_w = sum(weights)
        sized = [max(12, int(remaining * w / total_w)) for w in weights]
        sized[-1] += remaining - sum(sized)
        budgets += sized
        budgets.append(s.big_session_spans)
        order = list(range(len(budgets)))
        self.rng.shuffle(order)
        return [budgets[i] for i in order]

    def add_span(self, tid, sid, parent, name, at, attrs, source="hook"):
        self.span_pk += 1
        end = at + timedelta(milliseconds=self.rng.randint(5, 4000))
        self.spans.append((
            self.span_pk, tid, sid, parent, name, "internal", _ts(at), _ts(end),
            int((end - at).total_seconds() * 1000), json.dumps(attrs), "OK",
            _ts(at), source))
        return end

    def session_spans(self, tid: str, start: datetime, budget: int) -> datetime:
        at = start
        n = 0

        def nxt():
            nonlocal n
            n += 1
            return f"sp-{n:06d}"

        at = self.add_span(tid, nxt(), None, "session.start", at,
                           {"cwd": "/work/regin", "source": "startup"})
        at = self.add_span(tid, nxt(), None, "instructions.loaded", at,
                           {"file_path": "/work/regin/CLAUDE.md"})
        left = budget - 3
        if budget <= 4:
            at = self.add_span(tid, nxt(), None, "environment.git_status", at,
                               {"block": _text(self.rng, 30)})
            left = 0
        while left > 0:
            turn = min(left, self.rng.randint(6, 24))
            prompt_id = nxt()
            at = self.add_span(tid, prompt_id, None, "prompt", at,
                               {"text": _text(self.rng, 12), "chars": 80},
                               source="transcript")
            for _ in range(turn - 2):
                name = self.rng.choice(_CHILD_NAMES)
                attrs = {"tool_name": name.split(".")[-1],
                         "command_preview": _text(self.rng, 14)}
                if name == "assistant_response":
                    attrs = {"text": _text(self.rng, 40), "output_tokens": 120}
                at = self.add_span(tid, nxt(), prompt_id, name, at, attrs)
            if turn >= 2:
                at = self.add_span(tid, nxt(), None, "turn", at,
                                   {"hook_event": "Stop"})
            left -= turn
        return self.add_span(tid, nxt(), None, "session.end", at,
                             {"reason": "exit"})

    def _origin(self):
        roll = self.rng.random()
        for bound, origin in ((0.45, None), (0.85, "session"),
                              (0.93, "workflow")):
            if roll < bound:
                return origin
        return "llm-stage"

    def _session_row(self, i, tid, budget, start, last_seen):
        rng = self.rng
        ended = rng.random() < 0.95
        return (
            tid, f"Bench session {i} {_text(rng, 3)}", "auto",
            "ended" if ended else "active", last_seen if ended else None,
            rng.choice(("exit", "manual")) if ended else None,
            _ts(start), last_seen, budget, 0, 0, 0, 0, budget // 10,
            budget // 2, 1 if rng.random() < 0.03 else 0, None,
            "claude-opus-5", 1000 * budget, 50 * budget, 0, 0, 400 * budget,
            200_000, budget * 300, "claude", 300 * budget, 0.01 * budget,
            "/work/regin", self._origin(), 300 * budget, _ts(start))

    def build(self):
        budgets = self.span_budget()
        cursor_at = _BASE
        last_seen = None
        for i, budget in enumerate(budgets):
            tid = _uuid(self.rng)
            self.trace_ids.append(tid)
            cursor_at += timedelta(seconds=self.rng.randint(60, 1800))
            last = _ts(self.session_spans(tid, cursor_at, budget))
            if i % 10 == 9:
                last = last_seen
                self.meta["tie_groups"].append(self.trace_ids[-2:])
            last_seen = last
            if budget == 4:
                self.meta["empty"].append(tid)
            if budget == self.spec.big_session_spans:
                self.meta["big"] = tid
            self.sessions.append(
                self._session_row(i, tid, budget, cursor_at, last))
        self.sessions.sort(key=lambda r: r[0])

    def write(self, conn: sqlite3.Connection):
        conn.executemany(
            "INSERT INTO sessions (trace_id, title, title_source, status,"
            " ended_at, ended_reason, started_at, last_seen, span_count,"
            " skill_reads, file_edits, rule_checks, plan_enters, prompts,"
            " tool_calls, is_test, test_name, model, input_tokens,"
            " output_tokens, cache_read_tokens, cache_creation_tokens,"
            " peak_context_tokens, context_window_tokens, active_work_ms,"
            " agent_type, peak_main_context_tokens, cost_usd, cwd, origin,"
            " live_context_tokens, created_at)"
            " VALUES (" + ",".join("?" * 32) + ")", self.sessions)
        conn.executemany(
            "INSERT INTO session_spans (id, trace_id, span_id, parent_id, name,"
            " kind, start_time, end_time, duration_ms, attributes, status_code,"
            " created_at, source) VALUES (" + ",".join("?" * 13) + ")",
            self.spans)
        self._write_ownership(conn)

    def _picked(self, mod, rem):
        return [(i, t) for i, t in enumerate(self.trace_ids) if i % mod == rem]

    def _repo_rows(self):
        at = _ts(_BASE)
        rows = [(t, 1 + i % len(REPOS), 1, at)
                for i, t in enumerate(self.trace_ids) if i % 10]
        return rows + [(t, 1 + (i + 1) % len(REPOS), 0, at)
                       for i, t in self._picked(20, 3)]

    def _feature_rows(self):
        n, at = self.spec.features, _ts(_BASE)
        shared = self._picked(30, 0)
        self.meta["shared"] = [t for _, t in shared]
        return ([(t, 1 + i % n, 1, "declared", at) for i, t in self._picked(3, 0)]
                + [(t, 1 + (i + 7) % n, 0, "declared", at) for i, t in shared])

    def _alias_rows(self):
        at = _ts(_BASE)
        step = max(1, len(self.trace_ids) // 40)
        self.meta["aliases"] = [("sdk-" + t.replace("-", "")[:24], t)
                                for t in self.trace_ids[5::step]]
        return [(r, "done", c, at, at) for r, c in self.meta["aliases"]]

    def _write_ownership(self, conn):
        n, at = self.spec.features, _ts(_BASE)
        task_tids = self.trace_ids[1::17]
        inserts = (
            ("repos (id, name, path) VALUES (?,?,?)",
             [(i + 1, r, f"/work/{r}") for i, r in enumerate(REPOS)]),
            ("features (id, title, created_at) VALUES (?,?,?)",
             [(i + 1, f"Bench feature {i + 1}", at) for i in range(n)]),
            ("session_repos (trace_id, repo_id, is_primary, created_at)"
             " VALUES (?,?,?,?)", self._repo_rows()),
            ("session_tags (trace_id, tag, source, created_at)"
             " VALUES (?,?,?,?)",
             [(t, TAGS[i % 2], "manual", at) for i, t in self._picked(10, 4)]),
            ("session_features (trace_id, feature_id, is_primary, provenance,"
             " created_at) VALUES (?,?,?,?,?)", self._feature_rows()),
            ("agent_tasks (id, title, status, source, feature_id, created_at,"
             " updated_at) VALUES (?,?,?,?,?,?,?)",
             [(i + 1, f"Bench task {i}", "done", "bench", 1 + i % n, at, at)
              for i in range(len(task_tids))]),
            ("agent_task_runs (task_id, trace_id, attempt, status, started_at)"
             " VALUES (?,?,?,?,?)",
             [(i + 1, t, 1, "done", at) for i, t in enumerate(task_tids)]),
            ("agent_runs (trace_id, status, cli_session_id, created_at,"
             " updated_at) VALUES (?,?,?,?,?)", self._alias_rows()),
        )
        for sql, rows in inserts:
            conn.executemany("INSERT INTO " + sql, rows)
        conn.executemany(
            "INSERT INTO sessions (trace_id, title, status, started_at,"
            " last_seen, span_count, skill_reads, file_edits, rule_checks,"
            " plan_enters, prompts, tool_calls, is_test, created_at)"
            " SELECT ?, 'runner ' || title, status, started_at, last_seen,"
            " 0, 0, 0, 0, 0, 0, 0, is_test, created_at FROM sessions"
            " WHERE trace_id = ?", self.meta["aliases"])


def build(path: Path, spec: DatasetSpec, schema_sql: str) -> dict:
    """Write `spec`'s population into a fresh DB at `path`; return its meta
    (the trace ids each edge-case scenario needs)."""
    path.unlink(missing_ok=True)
    b = _Builder(spec)
    b.build()
    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(schema_sql)
        conn.execute("PRAGMA journal_mode=WAL")
        with conn:
            b.write(conn)
        conn.execute("ANALYZE")
        conn.execute("PRAGMA journal_mode=DELETE")
    finally:
        conn.close()
    meta = dict(b.meta, spec=spec.__dict__, version=DATASET_VERSION)
    path.with_suffix(".json").write_text(json.dumps(meta))
    return meta


def ensure(cache_dir: Path, spec: DatasetSpec, schema_sql: str) -> tuple[Path, dict]:
    """The cached build for `spec`, building it on first use."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / spec.cache_name(schema_sql)
    meta_path = path.with_suffix(".json")
    if path.exists() and meta_path.exists():
        return path, json.loads(meta_path.read_text())
    return path, build(path, spec, schema_sql)
