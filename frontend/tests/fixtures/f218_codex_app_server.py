import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests" / "tasks"))
os.environ["FAKE_CODEX_LOG"] = str(Path.cwd() / "wire.jsonl")
os.environ["FAKE_CODEX_THREAD"] = str(uuid4())

import fake_codex_run_server as server  # noqa: E402


class ApprovalFixture(server.Fake):
    def after_turn_start(self):
        self.request("commandExecution", "7", "same-item",
                     command="printf '%s' 'a b' | wc -c", cwd="/workspace",
                     reason="Execute outside the workspace sandbox")
        self.request("commandExecution", 7, "same-item",
                     networkApprovalContext={"host": "example.test", "protocol": "https"},
                     availableDecisions=["accept", "acceptForSession"],
                     reason="Connect to the documentation host")
        self.request("fileChange", "edit", "file", grantRoot="/workspace",
                     reason="Update the output file")
        self.request("permissions", 9, "permissions", cwd="/workspace",
                     permissions={"network": {"enabled": True}, "fileSystem": {
                         "read": ["/workspace/in"],
                         "entries": [{"access": "write", "path": {
                             "type": "glob_pattern", "pattern": "/workspace/out/*.txt"}}],
                         "globScanMaxDepth": 3,
                     }}, reason="Read input and write output")

    def request(self, method, request_id, item_id, **details):
        server.send({"jsonrpc": "2.0", "id": request_id,
                     "method": f"item/{method}/requestApproval",
                     "params": {"threadId": server.THREAD, "turnId": self.active,
                                "itemId": item_id, **details}})

    def on_response(self, msg):
        if msg["id"] == "7":
            server.notify("item/started", {
                "threadId": server.THREAD, "turnId": self.active,
                "item": {"id": "file", "type": "fileChange",
                         "changes": [{"path": "/workspace/output.txt"}]},
            })
        if msg["id"] == "edit":
            server.notify("serverRequest/resolved", {
                "threadId": server.THREAD, "requestId": 7,
            })


class CommandFixture(ApprovalFixture):
    command = "printf '%s' 'a b' | wc -c"

    def after_turn_start(self):
        self.item("job-b", "started", cwd="/other")
        self.item("job-a", "started", command=self.command, cwd="/workspace")
        self.request("commandExecution", "approve", "job-a", reason="Execute the pipeline")
        self.delta("job-a", "interim-a")
        self.delta("job-b", "first-b\n")
        self.delta("job-a", "-part-two")
        self.delta("job-b", "second-b")

    def item(self, item_id, event, **fields):
        server.notify(f"item/{event}", {
            "threadId": server.THREAD, "turnId": self.active,
            "item": {"type": "commandExecution", "id": item_id, **fields},
        })

    def delta(self, item_id, text):
        server.notify("item/commandExecution/outputDelta", {
            "threadId": server.THREAD, "turnId": self.active, "itemId": item_id, "delta": text,
        })

    def after(self, msg):
        if msg.get("method") != "turn/steer":
            return
        if msg["params"]["input"][0]["text"] == "Stream another chunk":
            self.delta("job-b", "-live")
            return
        self.item("job-a", "completed", status="completed", exitCode=0,
                  aggregatedOutput="final-a\n")
        self.item("job-b", "completed", status="failed", exitCode=9, aggregatedOutput=None)
        self.delta("job-a", "late output")
        self.item("job-b", "started", command="late start")
        self.finish()


class UserInputFixture(server.Fake):
    def after_turn_start(self):
        server.send({"jsonrpc": "2.0", "id": "question", "method": "item/tool/requestUserInput",
                     "params": {"threadId": server.THREAD, "turnId": self.active,
                                "itemId": "input-item", "questions": [
                         {"id": "mode", "question": "Which mode?", "options": [
                             {"label": "Fast"}, {"label": "Thorough"}]},
                         {"id": "note", "question": "Which private note?", "options": None,
                          "isSecret": True},
                     ]}})

    def on_response(self, msg):
        if msg["id"] == "question":
            self.finish()


if __name__ == "__main__":
    fixture = Path(".f218-codex-fixture").read_text()
    server.Fake = {"command": CommandFixture, "input": UserInputFixture}.get(fixture, ApprovalFixture)
    server.main()
