"""Fork-only measurement. Observe accesses under existing tracked directories."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import threading

root = Path.cwd()
output = Path(os.environ["RUNNER_TEMP"]) / "evidence"
output.mkdir(exist_ok=True)
import sys
phase=sys.argv[1]
tracked = {os.fsdecode(p) for p in subprocess.check_output(["git", "ls-files", "-z"]).split(b"\0") if p}
present = {p for p in tracked if os.path.lexists(p)}
parents = {str(p) for file in present for p in Path(file).parents}
lib = ctypes.CDLL(None, use_errno=True)
fd = lib.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
if fd < 0:
    raise OSError(ctypes.get_errno(), "inotify_init1")
watches = {}
for parent in parents:
    wd = lib.inotify_add_watch(fd, os.fsencode(parent), 0x01 | 0x20)
    if wd < 0:
        raise OSError(ctypes.get_errno(), parent)
    watches[wd] = Path(parent)
access, opened = set(), set()
errors = []
done = threading.Event()

def collect():
    try:
        while True:
            if not select.select([fd], [], [], 0.1)[0]:
                if done.is_set():
                    break
                continue
            data = os.read(fd, 1024 * 1024)
            pos = 0
            while pos < len(data):
                wd, mask, _, length = struct.unpack_from("iIII", data, pos)
                pos += 16
                name = os.fsdecode(data[pos:pos+length].split(b"\0", 1)[0])
                pos += length
                if mask & 0x4000:
                    raise RuntimeError("inotify queue overflow")
                if wd in watches and name:
                    path = str(watches[wd] / name)
                    if path in tracked:
                        if mask & 1:
                            access.add(path)
                        if mask & 0x20:
                            opened.add(path)
    except Exception as exc:
        errors.append(str(exc))

observer = threading.Thread(target=collect)
observer.start()
with (output / (phase+".log")).open("w") as log:
    proc=subprocess.Popen(["/bin/bash","--noprofile","--norc","-eo","pipefail",sys.argv[2]],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    for line in proc.stdout:
        log.write(line)
        print(line,end="")
    rc=proc.wait()
done.set()
observer.join()
os.close(fd)
if observer.is_alive() or errors:
    raise RuntimeError(errors)
lines = (output / (phase+".log")).read_text().splitlines()
lines = [re.sub(r"\x1b\[[0-9;:]*[A-Za-z]","",line) for line in lines]
statuses = sorted([m.groups() for line in lines if (m := re.match(r"^\s*(PASS|SKIP|FAIL|LEAK|TIMEOUT)\s+\[[^\]]*\]\s+(?:\([^)]*\)\s+)?(\S+)\s+(.+?)\s*$", line))])
summary = next((line.strip() for line in reversed(lines) if "Summary [" in line), "")
print(summary, flush=True)
def manifest(paths):
    return {p: hashlib.file_digest(open(p, "rb"), "sha256").hexdigest() for p in sorted(paths)}
# Hosted Python 3.12. Hash after closing watches to avoid observing our own reads.
results = dict(head=subprocess.check_output(["git","rev-parse","HEAD"], text=True).strip(),

               complete=True, watches=len(watches), present=len(present), excluded=sorted(tracked-present), access=manifest(access),
               opened=manifest(opened), statuses=statuses, summary=summary, verdict=rc)
if phase=="test":
    listing=json.loads(Path("nextest-list.json").read_text())
    expected=sorted([("SKIP" if case["ignored"] else "PASS", suite_id, name)
                     for suite_id,suite in listing["rust-suites"].items()
                     for name,case in suite["testcases"].items()])
    if expected != statuses:
        raise RuntimeError(f"listing/status mismatch: expected {len(expected)}, got {len(statuses)}; samples {sorted(set(expected)-set(statuses))[:2]}")
    results["matches_listing"]=True
    results["count_outputs"]=Path(os.environ["GITHUB_OUTPUT"]).read_text().splitlines()
(output / (phase+".json")).write_text(json.dumps(results))
if rc or (phase=="test" and (not summary or not statuses)):
    print("\n".join(lines[-30:]))
    raise SystemExit(1)

