"""Fork-only #9913 experiment. Share a PR's optimized pkg with its peer workflow."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path.cwd()
FILES = {"LICENSE", "README.md", "package.json", "rhwp.d.ts", "rhwp.js",
         "rhwp_bg.wasm", "rhwp_bg.wasm.d.ts"}
REPOSITORY = "postmelee/rhwp"
# Both tools are pinned by the measured, independent release/standard build.
TOOLS = {"wasm-opt": "621b5a984f16d0323ea7aa8b389ac9ccda0950ddee5de0e99292970129f571ed",
         "wasm-bindgen": "f36dbe1938e78a79ce34d0ab3700907555161e293954f6f35bf6785a2f0cf916"}

def run(*args):
    return subprocess.check_output(args, text=True, timeout=65).strip()

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def api(path):
    return json.loads(run("gh", "api", f"repos/{REPOSITORY}/{path}"))

def identity():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    pr = event["pull_request"]
    if os.environ["GITHUB_REPOSITORY"] != REPOSITORY or os.environ["GITHUB_EVENT_NAME"] != "pull_request":
        raise ValueError("Unexpected experiment repository or event")
    if pr["base"]["ref"] != "task/9913-share-bench-base":
        raise ValueError("Unexpected experiment base")
    sha = run("git", "rev-parse", "HEAD")
    if sha != os.environ["GITHUB_SHA"]:
        raise ValueError("Checkout does not match the PR merge SHA")
    return dict(repository=REPOSITORY, pr=pr["number"], head_repo=pr["head"]["repo"]["full_name"],
                branch=pr["head"]["ref"], head=pr["head"]["sha"], base=pr["base"]["sha"],
                merge=sha, tree=run("git", "rev-parse", "HEAD^{tree}"))

def publish(ident):
    pkg = ROOT / "pkg"
    names = {p.name for p in pkg.iterdir() if p.name != ".gitignore"}
    if names != FILES or any(not (pkg / n).is_file() or (pkg / n).is_symlink() for n in names):
        raise ValueError(f"Unexpected package inventory: {names}")
    directory = Path(os.environ["RUNNER_TEMP"]) / "wasm-handoff"
    directory.mkdir()
    shutil.copytree(pkg, directory / "pkg", ignore=shutil.ignore_patterns(".gitignore"))
    for name in ("build.json", "build.log", "summary.md"):
        shutil.copyfile(ROOT / "output/frontend-canvas-build" / name, directory / name)
    metadata = dict(identity=ident, run=int(os.environ["GITHUB_RUN_ID"]),
                    attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]),
                    files={n: digest(pkg / n) for n in names})
    (directory / "handoff.json").write_text(json.dumps(metadata))

def accept(directory, ident, producer):
    meta = json.loads((directory / "handoff.json").read_text())
    build = json.loads((directory / "build.json").read_text())
    pkg = directory / "pkg"
    if meta["identity"] != ident or [meta["run"], meta["attempt"]] != [producer["id"], 1]:
        raise ValueError("Producer or PR identity differs")
    if set(p.name for p in pkg.iterdir()) != FILES or set(meta["files"]) != FILES:
        raise ValueError("Unexpected package inventory")
    for n in FILES:
        if not (pkg / n).is_file() or (pkg / n).is_symlink() or digest(pkg / n) != meta["files"][n]:
            raise ValueError(f"Package digest differs: {n}")
    if build["source_sha"] != ident["merge"] or build["source_dirty"] or not build["success"] or build["profile"] != "release":
        raise ValueError("Build identity differs")
    if build["build_configuration"]["build_mode"] != "standard":
        raise ValueError("Build mode differs")
    if build["rustc"] != run("rustc", "--version") or build["wasm_pack"] != run("wasm-pack", "--version"):
        raise ValueError("Toolchain differs")
    if any(build["tools"][name]["sha256"] != sha for name, sha in TOOLS.items()):
        raise ValueError("WASM optimizer or binding generator differs")
    for key, source in [("cargo_lock_sha256","Cargo.lock"), ("cargo_manifest_sha256","Cargo.toml"),
                        ("wrapper_sha256","scripts/wasm-pack-locked.sh")]:
        if build[key] != digest(Path(source)):
            raise ValueError(f"Build input differs: {source}")
    if any(meta["files"][n] != build["artifacts"][n]["sha256"] for n in ("rhwp.js","rhwp_bg.wasm")):
        raise ValueError("Build manifest disagrees with package")
    if (ROOT / "pkg").exists():
        raise ValueError("Existing pkg prevents reuse")
    out = ROOT / "output/render-diff-build"
    out.mkdir(parents=True, exist_ok=True)
    for name in ("build.json", "build.log", "summary.md"):
        shutil.copyfile(directory / name, out / name)
    shutil.copyfile(directory / "handoff.json", out / "handoff.json")
    shutil.copytree(pkg, ROOT / "pkg")

def consume(ident):
    if os.environ["GITHUB_RUN_ATTEMPT"] != "1":
        return False
    runs = api(f"actions/runs?event=pull_request&head_sha={ident['head']}&per_page=100")
    peers = [r for r in runs["workflow_runs"] if r["head_repository"] and
             r["head_repository"]["full_name"] == ident["head_repo"] and r["head_branch"] == ident["branch"]
             and r["run_attempt"] == 1 and r["path"] == ".github/workflows/ci.yml"
             and (not r["pull_requests"] or any(p["number"] == ident["pr"] for p in r["pull_requests"]))]
    if len(peers) != 1:
        return False
    peer = peers[0]
    artifact = f"wasm-handoff-{ident['pr']}-{ident['merge']}-1"
    deadline = time.monotonic() + 1200
    while time.monotonic() < deadline:
        matches = api(f"actions/runs/{peer['id']}/artifacts?name={artifact}")["artifacts"]
        if len(matches) == 1 and not matches[0]["expired"]:
            with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"]) as temp:
                run("gh","run","download",str(peer["id"]),"-R",REPOSITORY,"-n",artifact,"-D",temp)
                accept(Path(temp), ident, peer)
            print(f"Consumed {artifact} from run {peer['id']}", flush=True)
            return True
        jobs = api(f"actions/runs/{peer['id']}/jobs?per_page=100")["jobs"]
        frontend = next((j for j in jobs if j["name"] == "Frontend package gates"), None)
        if frontend and frontend["status"] == "completed":
            # A finished producer without a published bundle cannot satisfy this consumer.
            return False
        state = api(f"actions/runs/{peer['id']}")
        if state["status"] == "completed" or state["run_attempt"] != 1:
            return False
        time.sleep(20)
    return False

if __name__ == "__main__":
    ident = identity()
    if sys.argv[1] == "publish":
        publish(ident)
    else:
        reused = False
        try:
            reused = consume(ident)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            print(f"Local build fallback: {exc}")
        with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
            print(f"reused={str(reused).lower()}", file=stream)
