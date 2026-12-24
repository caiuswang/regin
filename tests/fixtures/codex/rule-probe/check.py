import json
import sys
from pathlib import Path

payload = json.load(sys.stdin)
count = Path(payload["file_path"]).read_text().count("PROBE_BAD")
print(json.dumps({"matches": count, "details": ["Probe marker"] if count else []}))
