import re
import shlex

from lib.agent_codex.change_detail import content_detail
from lib.agent_codex.workspace import _run, session_root
from lib.settings import settings
from lib.trace.codex_transcript import _command_text


_SUMMARY = re.compile(
    r"^\[(?:\S+|detached HEAD)(?: \(root-commit\))? ([0-9a-f]{4,64})\] (.+)\n \d+ files? changed\b",
    re.M,
)
_OPS = {b"A": "add", b"D": "delete", b"M": "update"}


# 整段脚本只有一个退出码。只有其余步骤的输出格式均可辨认时，才可把回执归给中间的提交。
_OPERAND = r"[A-Za-z0-9_./-]+"
_GIT = rf"git(?: -C {_OPERAND})? "
_GATE_STEP = re.compile(
    rf"(?P<repo>/{_OPERAND})/\.venv/bin/python (?P=repo)/cli/regin\.py gate recall-ran --session [0-9a-f-]+"
)
_WORKFLOW_STEP = re.compile(
    rf"{_GIT}(?:diff (?:--cached )?--check|add --(?: {_OPERAND})+"
    rf"|merge --no-edit (?!-){_OPERAND}|merge-base --is-ancestor (?!-){_OPERAND} (?!-){_OPERAND}"
    rf"|rev-parse --short (?!-){_OPERAND})"
)
_LITERAL_COMMIT = re.compile(r"""git commit (?:-m|--message) (?:'([^']+)'|"([^"\\`$!]+)"|([\w.-]+))""")


def _commit_args(words):
    while words and re.match(r"^\w+=", words[0]):
        words = words[1:]
    if not words or words[0].split("/")[-1] != "git":
        return None
    args = words[1:]
    while args[:1] in (["-C"], ["-c"]):
        args = args[2:]
    if args[:1] == ["commit"]:
        return args[1:]


def _commands(command):
    lexer = shlex.shlex(command, posix=True, punctuation_chars="();&|\n")
    lexer.whitespace_split = True
    lexer.whitespace = " \t\r"
    words = []
    for token in lexer:
        if re.fullmatch(r"[();&|\n]+", token):
            yield words, token.strip("\n") or "\n"
            words = []
        else:
            words.append(token)
    yield words, ""


def _matches_message(args, subject):
    for flag, message in zip(args, args[1:]):
        if flag in ("-m", "--message"):
            if message.startswith("$(cat <<"):
                message = message.partition("\n")[2]
            return message.partition("\n")[0].strip() == subject
    return True


def _silent_or_preview(args):
    for arg in args:
        if arg == "--":
            break
        if arg in ("--quiet", "--dry-run", "--short", "--long", "--branch", "--null"):
            return True
        if arg.startswith("--porcelain") or re.match(r"^-[a-zA-Z]*[qz]", arg):
            return True
    return False


def _simple_prefix(commands):
    # 复合命令只有一个退出码。限于可辨认的准备步骤，避免把跳过的分支与其他命令的输出配对。
    for words, op in commands:
        if op not in (";", "\n", "&&", "|", "()"):
            return False
        if op == "()":
            if words == ["git"]:
                return False
            continue
        if not _setup_command(words):
            return False
    return True


def _setup_command(words):
    if not words or words[0] in ("export", "set", "cd", "cmp", "git", "}"):
        return True
    if words[0] == "{" and words[-1] == "$@":
        return True
    return all(re.match(r"^\w+=", word) for word in words)


def _verifiable(commands, index):
    prefix = commands[:index]
    if not _simple_prefix(prefix):
        return False
    if prefix and prefix[-1][1] == "&&":
        return all(op in ("", "&&") for _, op in commands[index:])
    if commands[index][1] in ("", "&&"):
        return True
    return commands[index][1] in (";", "\n") and any(words == ["set", "-e"] for words, _ in prefix)


def _commits(command):
    commands = list(_commands(command.strip()))
    commits = []
    for index, (words, _) in enumerate(commands):
        args = _commit_args(words)
        if args is None:
            if words[:2] in (["then", "git"], ["do", "git"]) and "commit" in words:
                return None
            continue
        if _silent_or_preview(args) or not _verifiable(commands, index):
            return None
        commits.append(args)
    return commits


def _known_gate(step):
    match = _GATE_STEP.fullmatch(step)
    return match and match["repo"] in (str(settings.project_root), str(settings.main_worktree))


def _workflow_commit(command):
    subject = None
    for step in re.split(r"&&|\n", command.strip()):
        step = step.strip(" \t")
        if _WORKFLOW_STEP.fullmatch(step) or _known_gate(step):
            continue
        match = _LITERAL_COMMIT.fullmatch(step)
        if subject is not None or not match:
            return None
        subject = next(value for value in match.groups() if value is not None)
    return [["-m", subject]] if subject else None


def receipts(item) -> list[tuple[str, str]] | None:
    """空列表表示无提交命令，None 表示有提交命令但无法核验回执。"""
    command = _command_text(item.get("command"))
    if item.get("exit_code") != 0 or not command or "commit" not in command:
        return []
    try:
        commits = _commits(command)
        if commits is None:
            commits = _workflow_commit(command)
    except ValueError:
        return None if "git commit" in command else []
    return _pair(commits, item.get("aggregated_output")) if commits else commits


def _pair(commits, output):
    summaries = _SUMMARY.findall(output) if isinstance(output, str) else []
    if len(commits) != len(summaries):
        return None
    for args, (_, subject) in zip(commits, summaries):
        if not _matches_message(args, subject):
            return None
    return summaries


def _resolve(root, prefix, subject):
    candidates = _run(root, "rev-parse", "--disambiguate=" + prefix).splitlines()
    if len(candidates) != 1:
        raise ValueError
    sha = candidates[0].decode()
    data = _run(root, "cat-file", "commit", sha)
    header, _, message = data.partition(b"\n\n")
    parents = re.findall(rb"^parent ([0-9a-f]+)$", header, re.M)
    if len(parents) > 1 or message.split(b"\n", 1)[0] != subject.rstrip().encode():
        raise ValueError
    return sha, parents[0].decode() if parents else "--root"


def commit_changes(thread, prefix, subject):
    root = session_root(thread)
    if not root:
        raise OSError
    sha, base = _resolve(root, prefix, subject)
    raw = _run(root, "diff-tree", "--no-commit-id", "--no-ext-diff", "--no-textconv",
               "--no-renames", "--relative", "--no-abbrev", "--raw", "-r", "-z", base, sha, "--", ".")
    changes = {}
    fields = iter(raw.split(b"\0")[:-1])
    for meta, path in zip(fields, fields, strict=True):
        old, new, before, after, status = meta.split()
        if status not in _OPS or {old[1:], new} & {b"120000", b"160000"}:
            continue
        changes[path.decode()] = {"type": _OPS[status], "blobs": (root, before, after)}
    return sha, changes


def read_blob(root, oid):
    return _run(root, "cat-file", "blob", oid.decode()) if oid.strip(b"0") else b""


def commit_detail(root, before, after):
    try:
        return content_detail(read_blob(root, before), read_blob(root, after))
    except OSError:
        return {"state": "missing"}
