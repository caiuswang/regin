import difflib
from io import StringIO

MAX_DIFF_BYTES = 256 * 1024


def text_detail(diff: str) -> dict:
    if len(diff.encode()) > MAX_DIFF_BYTES:
        return {"state": "too_large"}
    added = removed = 0
    in_hunk = False
    for line in diff.split("\n"):
        if line.startswith("@@ "):
            in_hunk = True
        elif in_hunk:
            added += line.startswith("+")
            removed += line.startswith("-")
    return {"state": "text", "diff": diff, "added": added, "removed": removed}


def content_detail(before: bytes, after: bytes) -> dict:
    if b"\0" in before or b"\0" in after:
        return {"state": "binary"}
    try:
        old, new = (StringIO(data.decode(), newline="\n").readlines() for data in (before, after))
    except UnicodeDecodeError:
        return {"state": "binary"}
    lines = difflib.unified_diff(old, new)
    next(lines, None)
    next(lines, None)
    return text_detail("".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        for line in lines
    ))
