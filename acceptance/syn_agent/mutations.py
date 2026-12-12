"""Run isolated semantic mutants through complete canonical project cases.

Only an expected contract failure kills a mutant. Unexpected exceptions,
collection errors, timeouts and generic infrastructure failures are inconclusive.
Raw diagnostics stay in the operator-selected directory outside the checkout.
"""

import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "agents/syn_coding"
# These are the product inputs frozen and fingerprinted for this campaign.
ASSETS = [ROOT / path for path in ("agents/syn_coding/agent.syn", "agents/syn_coding/stdio_agent.py",
    "agents/syn_coding/configure.py", "agents/syn_coding/carry.py", "agents/syn_coding/model.json")]


def execute(seed, destination):
    root = destination / seed["id"]
    root.mkdir()
    package = root / "package"
    shutil.copytree(PACKAGE, package, ignore=shutil.ignore_patterns("__pycache__"))
    source = package / seed["path"]
    original = source.read_text()
    if original.count(seed["before"]) != 1:
        return {"id": seed["id"], "status": "INCONCLUSIVE", "reason": "mutation anchor not unique"}
    source.write_text(original.replace(seed["before"], seed["after"], 1))
    start = time.monotonic()
    try:
        with (root / "pytest.log").open("w") as log:
            process = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                "--basetemp=" + str(root / "runs"), "--junitxml=" + str(root / "result.xml"), seed["case"]],
                cwd=ROOT, env={**os.environ, "SYN_AGENT_PACKAGE": str(package),
                    "PYTHONDONTWRITEBYTECODE": "1", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
                stdout=log, stderr=subprocess.STDOUT, timeout=1600)
        tree = ET.parse(root / "result.xml")
        cases = tree.findall(".//testcase")
        failures = [item for case in cases for item in case.findall("failure")]
        errors = [item for case in cases for item in case.findall("error")]
        skipped = [item for case in cases for item in case.findall("skipped")]
        # JUnit abbreviates multiline exception messages. Read only the actual
        # exception lines from the traceback, not assertion text in source
        # excerpts, which could falsely count an unrelated failure as a kill.
        actual = {id(f): f.get("message", "") + "\n" + "\n".join(
            line for line in (f.text or "").splitlines() if line.startswith("E ")) for f in failures}
        matches = [f for f in failures if any(expected in actual[id(f)] for expected in seed["failure"])]
        if process.returncode == 0 and cases and not failures and not errors and not skipped:
            status, reason = "SURVIVED", "observable contract still passed"
        elif process.returncode == 1 and len(cases) == 1 and len(matches) == len(failures) == 1 and not errors and not skipped:
            status, reason = "KILLED", "intended contract failure"
        else:
            status, reason = "INCONCLUSIVE", "unexpected failure; inspect retained diagnostics"
        return {"id": seed["id"], "status": status, "reason": reason,
            "seconds": round(time.monotonic() - start, 3), "case": seed["case"],
            "mutation_sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
    except (subprocess.TimeoutExpired, OSError, ET.ParseError) as error:
        return {"id": seed["id"], "status": "INCONCLUSIVE", "reason": type(error).__name__}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--case", action="append")
    args = parser.parse_args()
    destination = args.root.resolve()
    if destination.is_relative_to(ROOT) or not 1 <= args.jobs <= 4:
        raise ValueError("use an external, new evidence directory and 1-4 jobs")
    destination.mkdir(parents=True, exist_ok=False)
    catalog = Path(__file__).with_name("mutations.json")
    seeds = json.loads(catalog.read_text())["cases"]
    if args.case:
        seeds = [s for s in seeds if s["id"] in args.case]
        if len(seeds) != len(set(args.case)):
            raise ValueError("unknown mutation case")
    report = {"schema": "syn-agent.mutation-evidence/v1",
        "method": "complete project CLI route; isolated admitted agent copies; expected contract failures only",
        "source_hashes": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in ASSETS},
        "catalog_sha256": hashlib.sha256(catalog.read_bytes()).hexdigest(), "results": []}
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(execute, seed, destination) for seed in seeds]
        for future in concurrent.futures.as_completed(futures):
            result = future.result()
            report["results"].append(result)
            (destination / "report.json").write_text(json.dumps(report, indent=2))
            print(json.dumps(result), flush=True)
    return 0 if all(row["status"] == "KILLED" for row in report["results"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
