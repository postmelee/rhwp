"""Verify the Native job's real binary, filter and per-test outcome on the fork."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import shlex

LIBS = {"rhwp", "rhwp_contracts", "rhwp_ooxml_chart", "rhwp_password_crypto"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(plan, lines):
    by_case = {entry["case"]: entry for entry in plan}
    expected = Counter((e["case"], e["target"], name) for e in plan for name in e["tests"])
    expected_harness = Counter((e["case"], target) for e in plan for target in
                               (LIBS if e["case"] == "skia --lib" else [e["target"]]))
    actual, harness = Counter(), Counter()
    cases = ["skia --lib"]
    case = cases[0]
    programs, summaries, pending = [], [], []
    def finalize_case():
        require(not pending and len(programs) == len(summaries), f"Unfinished harness in {case}")
        for binary, names in zip(programs, summaries):
            harness[(case,binary)] += 1
            actual.update((case,binary,name) for name in names)
        programs.clear()
        summaries.clear()
    for raw in lines:
        line = re.sub(r"\x1b\[[;\d]*m", "", raw.rstrip())
        mapping = re.match(r"^\[RustTestSuite\] (\w+) -> (\w+)(?:::(\w+))?$", line)
        if mapping:
            finalize_case()
            case, suite, module = mapping.groups()
            e = by_case[case]
            require(suite == e["target"] and e["filter"] == ([module+"::"] if module else []),
                    f"Changed target or module filter for {case}")
            cases.append(case)
            continue
        running = re.match(r"^\s*Running `(.+)`$", line)
        if running:
            argv = shlex.split(running[1])
            m = re.fullmatch(r"(.+)-[0-9a-f]{16}", Path(argv[0]).name)
            if m and "/release-test/deps/" in argv[0]:
                target = m[1]
                require(argv[1:] == by_case[case]["filter"], f"Unexpected argv: {argv}")
                programs.append(target)
            continue
        result = re.fullmatch(r"test (\S+) \.\.\. (ok|FAILED|ignored.*)", line)
        if result:
            require(result[2] == "ok", f"Unexpected result: {line}")
            pending.append(result[1])
        summary = re.match(r"test result: ok\. (\d+) passed; (\d+) failed; (\d+) ignored;", line)
        if summary:
            require(tuple(map(int,summary.groups())) == (len(pending),0,0),
                    f"Harness count mismatch: {line}")
            summaries.append(pending.copy())
            pending.clear()
    finalize_case()
    require(cases == list(by_case), "Missing or reordered case execution")
    require(harness == expected_harness, f"Changed harnesses: {harness - expected_harness}, {expected_harness - harness}")
    require(actual == expected, f"Changed test IDs: {actual - expected}, {expected - actual}")
    return {"harnesses": sum(harness.values()), "tests": sum(actual.values())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("log", type=Path)
    parser.add_argument("--expected", type=Path, default=Path(__file__).with_name("expect.json"))
    args=parser.parse_args()
    with args.log.open() as log:
        print(json.dumps(verify(json.loads(args.expected.read_text()), log)))
