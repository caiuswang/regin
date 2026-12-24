import difflib
import re
import sys
from collections import deque
from io import StringIO
from itertools import islice

from lib.agent_codex.change_detail import MAX_DIFF_BYTES, text_detail

_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_NO_NEWLINE = "\\ No newline at end of file"
_END = sys.maxsize


def _coordinates(start, count):
    size = int(count) if count is not None else 1
    offset = int(start) - bool(size)
    if offset < 0 or offset + size >= _END:
        raise ValueError
    return offset, size


def _lines(rows):
    before, after = [], []
    while rows and not rows[0].startswith("@@ "):
        row = rows.popleft()
        if not row or row[0] not in " +-":
            raise ValueError
        line = row[1:] + "\n"
        if rows and rows[0] == _NO_NEWLINE:
            rows.popleft()
            line = row[1:]
        if row[0] != "+":
            before.append(line)
        if row[0] != "-":
            after.append(line)
    return before, after


def _hunks(diff, reverse):
    rows = deque(diff.split("\n"))
    if rows and rows[-1] == "":
        rows.pop()
    while rows:
        header = _HEADER.match(rows.popleft())
        if not header:
            raise ValueError
        old, removed = _coordinates(*header.groups()[:2])
        new, added = _coordinates(*header.groups()[2:])
        before, after = _lines(rows)
        if any(not line.endswith("\n") for lines in (before, after) for line in lines[:-1]):
            raise ValueError
        if (len(before), len(after)) != (removed, added):
            raise ValueError
        yield (new, old, after, before) if reverse else (old, new, before, after)


def _take(pending, count):
    while count:
        if not pending:
            raise ValueError
        piece = pending.popleft()
        if isinstance(piece, str):
            yield piece
            count -= 1
        else:
            if len(piece) > count:
                pending.appendleft(piece[count:])
                piece = piece[:count]
            yield piece
            count -= len(piece)


class _Document:
    def __init__(self, content=None):
        # Unobserved original lines retain their coordinates, even across inserts.
        self.live = deque([range(_END)])
        self.original = {}
        self.end = _END
        if content is not None:
            self.live = deque(StringIO(content.decode(), newline="\n"))
            self.end = 0

    def expect_empty(self):
        if self.live:
            tail = self.live[0]
            if len(self.live) != 1 or not isinstance(tail, range) or tail.stop != self.end:
                raise ValueError
            self.end = tail.start
            self.live.clear()

    def consume(self, lines):
        seen = iter(lines)
        for piece in _take(self.live, len(lines)):
            if isinstance(piece, range):
                self.original.update((index, next(seen)) for index in piece)
            elif piece != next(seen):
                raise ValueError

    def apply(self, detail, reverse=False):
        if detail.get("op") == ("delete" if reverse else "add"):
            self.expect_empty()
        self.apply_hunks(_hunks(detail["diff"], reverse))
        if detail.get("op") == ("add" if reverse else "delete"):
            self.expect_empty()

    def apply_hunks(self, hunks):
        result = deque()
        old_pos = new_pos = 0
        for old, new, before, after in hunks:
            gap = old - old_pos
            if gap < 0 or gap != new - new_pos:
                raise ValueError
            result.extend(_take(self.live, gap))
            self.consume(before)
            if any(lines and not lines[-1].endswith("\n") for lines in (before, after)):
                self.expect_empty()
            result.extend(after)
            old_pos, new_pos = old + len(before), new + len(after)
        result.extend(self.live)
        interior = islice(result, max(0, len(result) - 1))
        if any(isinstance(line, str) and not line.endswith("\n") for line in interior):
            raise ValueError
        self.live = result

    def render(self):
        old_pos = new_pos = 0
        after = []
        for piece in self.live:
            if isinstance(piece, str):
                after.append(piece)
                continue
            yield from self.segment(old_pos, new_pos, piece.start, after)
            old_pos = piece.stop
            new_pos += len(after) + len(piece)
            after = []
        yield from self.segment(old_pos, new_pos, self.end, after)

    def segment(self, old_pos, new_pos, end, after):
        before = [self.original[i] for i in range(old_pos, end)]
        lines = difflib.unified_diff(before, after)
        next(lines, None)
        next(lines, None)
        for line in lines:
            if line.startswith("@@ "):
                yield _shift_header(line, old_pos, new_pos)
            elif line.endswith("\n"):
                yield line
            else:
                yield f"{line}\n{_NO_NEWLINE}\n"


def _shift_header(line, old_pos, new_pos):
    old, removed, new, added = _HEADER.match(line).groups()
    left = str(int(old) + old_pos) + ("," + removed if removed else "")
    right = str(int(new) + new_pos) + ("," + added if added else "")
    return f"@@ -{left} +{right} @@\n"


def _render_detail(document):
    chunks = []
    size = 0
    for chunk in document.render():
        size += len(chunk.encode())
        if size > MAX_DIFF_BYTES:
            return {"state": "too_large"}
        chunks.append(chunk)
    return text_detail("".join(chunks))


def compose_details(details):
    document = _Document()
    try:
        for detail in details:
            if detail["state"] == "move_only":
                continue
            if detail["state"] != "text":
                return {"state": detail["state"]}
            document.apply(detail)
        return _render_detail(document)
    except ValueError:
        return {"state": "missing"}


def apply_details(content, details, *, reverse=False):
    try:
        document = _Document(content)
        for detail in reversed(list(details)) if reverse else details:
            if detail["state"] == "move_only":
                continue
            if detail["state"] != "text":
                return None
            document.apply(detail, reverse)
        return "".join(document.live).encode()
    except ValueError:
        return None


def validate_detail(detail):
    if detail["state"] == "text":
        try:
            _Document().apply(detail)
        except ValueError:
            return {"state": "missing"}
    return detail
