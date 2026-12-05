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


if __name__ == "__main__":
    server.Fake = ApprovalFixture
    server.main()
