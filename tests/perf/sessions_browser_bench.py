"""Browser first-readable and expand timings on the fixed sessions dataset.

    (cd frontend && npx vite build)
    python -m tests.perf.sessions_browser_bench --out browser.json [--runs 30]
                                                [--archive-fraction 0.9]

Serves the same scratch copy `sessions_bench` measures through the real Flask
app (built SPA included) on a loopback port, and drives
`frontend/scripts/sessions-browser-bench.mjs` against it. A bench-only
`POST /__bench/cold` route lets the browser script reset the projection cache
and pooled connections before each cold sample — the same reset the server
bench uses. Like the server bench, this is a dedicated run on a quiet machine,
not part of the ordinary suite.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
from pathlib import Path

from tests.perf import sessions_bench as bench
from tests.perf import sessions_dataset as dataset

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "frontend" / "scripts" / "sessions-browser-bench.mjs"


def _serve(app):
    from werkzeug.serving import make_server
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def run(spec: dataset.DatasetSpec, runs: int, archive_fraction: float = 0.0) -> dict:
    if not (ROOT / "web" / "static" / "dist" / "index.html").exists():
        raise SystemExit("web/static/dist is empty — run `npx vite build` in frontend/")
    src, work, meta, archived = bench.prepare(spec, archive_fraction=archive_fraction)
    app, _ = bench._client(work)
    bench._install_probes(app)

    @app.post("/__bench/cold")
    def _bench_cold():
        bench._cold_reset()
        return "", 204

    from lib.auth import create_token
    server = _serve(app)
    try:
        out = subprocess.run(
            ["node", str(SCRIPT), "--base", f"http://127.0.0.1:{server.server_port}",
             "--token", create_token(1, "bench", "admin"), "--big", meta["big"],
             "--runs", str(runs)],
            cwd=ROOT / "frontend", capture_output=True, text=True, check=False)
    finally:
        server.shutdown()
    sys.stderr.write(out.stderr)
    if out.returncode:
        raise SystemExit(f"browser bench failed ({out.returncode})")
    environment = bench._environment(spec, src)
    environment["browser"] = "chromium (playwright), 1440x900, fresh context per cold sample"
    if archived:
        environment["archive"] = archived
    return {"environment": environment, "runs": runs,
            "scenarios": json.loads(out.stdout.strip().splitlines()[-1])}


def _main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--runs", type=int, default=30)
    ap.add_argument("--small", action="store_true")
    ap.add_argument("--archive-fraction", type=float, default=0.0)
    args = ap.parse_args(argv)
    spec = dataset.SMALL if args.small else dataset.DatasetSpec()
    result = run(spec, args.runs, args.archive_fraction)
    Path(args.out).write_text(json.dumps(result, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
