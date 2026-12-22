"""A stand-in for `codex app-server` driving one thread, for the task-run tests.

Every client message is appended to `$FAKE_CODEX_LOG` as JSON, with the
proxy/bridge environment it was started under on the first line. Turn
behaviour comes from the environment:

- default: `turn/start` answers, then `turn/started` + `turn/completed`;
- `FAKE_CODEX_HOLD_TURN=1`: the turn stays open until a `turn/steer` lands in
  it (or `turn/interrupt`), then completes;
- `FAKE_CODEX_APPROVAL=1`: the turn sends `item/commandExecution/requestApproval`
  and completes once the client answers it.
"""

import json
import os
import sys

LOG = os.environ["FAKE_CODEX_LOG"]
THREAD = os.environ.get("FAKE_CODEX_THREAD", "thread-fake-1")
SKILL_PATH = os.environ.get("FAKE_CODEX_SKILL_PATH")


def log(entry):
    with open(LOG, "a") as fh:
        fh.write(json.dumps(entry) + "\n")


def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def notify(method, params):
    send({"jsonrpc": "2.0", "method": method, "params": params})


def complete(turn_id, status="completed"):
    notify("turn/completed", {"threadId": THREAD,
                              "turn": {"id": turn_id, "status": status, "items": []}})


class Fake:
    def __init__(self):
        self.turns = 0
        self.active = None

    def handle(self, msg):
        method, params = msg.get("method"), msg.get("params") or {}
        if method is None:
            return self.on_response(msg)
        if "id" not in msg:
            return None
        if method == "test/emit":
            for event in params["messages"]:
                send(event)
        if method == "test/exit":
            raise SystemExit
        result = self.answer(method, params)
        if isinstance(result, str):
            send({"jsonrpc": "2.0", "id": msg["id"],
                  "error": {"code": -32600, "message": result}})
        else:
            send({"jsonrpc": "2.0", "id": msg["id"], "result": result})
        if method == "turn/start":
            self.after_turn_start()
        return None

    def answer(self, method, params):
        if method == "test/emit":
            return {}
        if method == "initialize":
            return {"userAgent": "fake-codex"}
        if method in ("thread/start", "thread/resume"):
            return {"thread": {"id": params.get("threadId") or THREAD},
                    "model": params.get("model") or "gpt-fake",
                    "serviceTier": params.get("serviceTier"),
                    "approvalPolicy": params.get("approvalPolicy"),
                    "sandbox": params.get("sandbox"), "cwd": params.get("cwd")}
        if method == "skills/list":
            if os.environ.get("FAKE_CODEX_SKILL_ERROR"):
                return "catalog failed"
            rows = os.environ.get("FAKE_CODEX_SKILLS")
            skills = json.loads(rows) if rows is not None else [
                {"name": "demo", "path": SKILL_PATH, "description": "",
                 "enabled": True, "scope": "user"}]
            return {"data": [{"cwd": params["cwds"][0], "errors": [], "skills": skills}]}
        if method == "turn/start":
            self.turns += 1
            self.active = f"turn-{self.turns}"
            return {"turn": {"id": self.active, "status": "inProgress", "items": []}}
        if method == "turn/steer":
            if self.active is None or params.get("expectedTurnId") != self.active:
                return "no active turn to steer"
            if os.environ.get("FAKE_CODEX_STALE_STEER") and self.turns == 1:
                self.finish()
                return "no active turn to steer"
            return {"turnId": self.active}
        if method == "turn/interrupt":
            return {}
        return f"unknown method {method}"

    def after_turn_start(self):
        notify("turn/started", {"threadId": THREAD,
                                "turn": {"id": self.active, "status": "inProgress"}})
        if os.environ.get("FAKE_CODEX_APPROVAL"):
            send({"jsonrpc": "2.0", "id": "approval-1",
                  "method": "item/commandExecution/requestApproval",
                  "params": {"threadId": THREAD, "turnId": self.active,
                             "itemId": "exec-approve-1", "startedAtMs": 0,
                             "command": "rm -rf build", "cwd": "/tmp",
                             "reason": "outside the sandbox"}})
            return
        if os.environ.get("FAKE_CODEX_HOLD_TURN"):
            return
        if os.environ.get("FAKE_CODEX_STALE_STEER") and self.turns == 1:
            return
        self.finish()

    def finish(self, status="completed"):
        turn, self.active = self.active, None
        complete(turn, status)

    def on_response(self, msg):
        if self.active is not None and msg.get("id") == "approval-1":
            self.finish()

    def after(self, msg):
        method = msg.get("method")
        if method == "turn/steer" and self.active is not None:
            self.finish()
        elif method == "turn/interrupt" and self.active is not None:
            self.finish("interrupted")


def main():
    if sys.argv[1:] != ["app-server"]:
        sys.exit(f"fake codex: unexpected argv {sys.argv[1:]}")
    log({"env": {k: os.environ.get(k) for k in ("HTTPS_PROXY", "REGIN_BRIDGE")},
         "cwd": os.getcwd()})
    fake = Fake()
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        log(msg)
        fake.handle(msg)
        fake.after(msg)


if __name__ == "__main__":
    main()
