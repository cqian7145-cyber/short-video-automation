"""Local fixture process used to exercise Flow failure handling without an account."""
import json
import sys
import time
from pathlib import Path

scenario, log_path = sys.argv[1:]
with Path(log_path).open("a", encoding="utf8") as log:
    log.write(scenario + "\n")
if scenario == "timeout":
    time.sleep(15)
elif scenario == "invalid":
    print("output is not JSON")
else:
    print(json.dumps({"media_id": "fixture-media", "quoted_credits": 4, "charged_credits": 3}))
    if scenario == "charged_without_file":
        raise SystemExit(7)
