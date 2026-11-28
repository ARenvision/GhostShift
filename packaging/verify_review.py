"""Exercise the actual native executable, outside its source checkout.

The Windows workflow runs this on a second runner without installing application
dependencies. Native library paths must point inside the frozen bundle. Linux
source/bundle runs are useful preflight evidence but never count as Windows proof.
"""
from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        url = a.get("src") if tag == "script" else a.get("href") if tag == "link" else None
        if url and not urllib.parse.urlparse(url).scheme:
            self.urls.append(url)


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def wait_for(call, timeout=120):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        try:
            result = call()
            if result:
                return result
        except (OSError, ValueError, KeyError) as exc:
            last = exc
        time.sleep(0.2)
    raise AssertionError("Timed out waiting for packaged application: " + str(last))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--browser-script", type=Path)
    parser.add_argument("--node", default="node")
    parser.add_argument("--source", action="store_true", help="local launcher preflight only; never a release gate")
    args = parser.parse_args()
    exe = args.exe.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    report = {"status": "running", "executable_sha256": hashlib.file_digest(exe.open("rb"), "sha256").hexdigest(), "platform": sys.platform, "source_preflight": args.source, "checks": []}
    report_path = output / "verification.json"
    process = None
    logs = []
    with tempfile.TemporaryDirectory(prefix="ghostshift-package-review-") as temp:
        root = Path(temp)
        data = root / "review data"
        work = root / "empty working directory"
        work.mkdir()
        # Keep the running executable away from all development source files.
        run_exe = exe
        if not args.source:
            destination = root / "downloaded app"
            destination.mkdir()
            run_exe = destination / exe.name
            shutil.copy2(exe, run_exe)
        env = dict(os.environ)
        for name in ["PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "CONDA_PREFIX"]:
            env.pop(name, None)
        env["PYTHONNOUSERSITE"] = "1"
        env["OMP_NUM_THREADS"] = env["OPENBLAS_NUM_THREADS"] = env["MKL_NUM_THREADS"] = "1"
        if os.name == "nt":
            # The app gets no Python/Node executable search path from the runner.
            system = Path(os.environ["SystemRoot"])
            env["PATH"] = str(system / "System32") + os.pathsep + str(system)
        else:
            env["PATH"] = "/usr/bin:/bin"

        def launch(label):
            nonlocal process
            state_path = data / "launcher.json"
            old_pid = json.loads(state_path.read_text(encoding="utf-8")).get("pid") if state_path.exists() else None
            log = (output / (label + ".log")).open("w", encoding="utf-8")
            logs.append(log)
            command = ([sys.executable, str(run_exe)] if args.source else [str(run_exe)]) + ["--data-dir", str(data), "--no-browser", "--port", "0"]
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            process = subprocess.Popen(command, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)

            def ready():
                if process.poll() is not None:
                    raise RuntimeError(f"Launcher exited {process.returncode}; see {label}.log")
                state = json.loads((data / "launcher.json").read_text(encoding="utf-8"))
                return state if state.get("ready") and state.get("pid") and state["pid"] != old_pid else None

            state = wait_for(ready)
            return f"http://127.0.0.1:{state['port']}"

        def stop():
            nonlocal process
            if process is not None and process.poll() is None:
                try:
                    process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
                    process.wait(timeout=20)
                except (OSError, subprocess.TimeoutExpired):
                    process.terminate()
                    process.wait(timeout=10)
            process = None

        base = ""

        def call(route, body=None):
            encoded = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(base + route, data=encoded, headers={"Content-Type": "application/json"} if encoded is not None else {}, method="POST" if body is not None else "GET")
            with urllib.request.urlopen(req, timeout=45) as response:
                return json.load(response)

        def checked(label):
            report["checks"].append(label)
            print("PASS " + label, flush=True)

        try:
            base = launch("first-launch")
            require(call("/api/health")["status"] == "ok", "Health failed")
            desktop = call("/api/desktop-status")
            require(desktop["review_app"] == "GhostShiftReview", "Wrong app responded")
            require(desktop["frozen"] or args.source, "Release executable is not frozen")
            if not args.source:
                assets = Path(desktop["assets"]).resolve()
                for name, library in desktop["libraries"].items():
                    require(Path(library["file"]).resolve().is_relative_to(assets), name + " loaded outside the bundle")
            report["build"] = desktop["build"]
            report["library_versions"] = {name: lib["version"] for name, lib in desktop["libraries"].items()}
            checked("native launch from an empty folder with application Python/Node paths removed")
            with urllib.request.urlopen(base + "/", timeout=10) as response:
                html = response.read().decode("utf-8")
            assets = Assets()
            assets.feed(html)
            require(assets.urls, "No frontend assets in bundled index")
            for asset in assets.urls:
                with urllib.request.urlopen(urllib.parse.urljoin(base + "/", asset), timeout=10) as response:
                    require(response.status == 200 and len(response.read()) > 0, "Missing asset " + asset)
            checked("compiled interface and linked assets served by bundled API")
            history = call("/api/history?window=20")
            require(history["used_count"] == 6, "Expected six generated sample runs on first launch")
            require(all(r["origin"] == "generated" for r in history["runs"]), "Sample origin labels missing")
            checked("first-launch migrations and six labeled generated runs")
            plan = call("/api/plans", {"window_length": 10, "basis": "baseline"})
            forecasts = {item["method"]: item for item in plan["forecasts"]}
            require(forecasts["baseline"]["status"] == "available", "Baseline is unavailable")
            require(forecasts["neural"]["status"] == "available", "Neural library fit failed in review package: " + str(forecasts["neural"]))
            require(all(len(forecasts[name]["values"]) == 5 for name in ("baseline", "neural")), "Missing forecast outcomes")
            run_id, plan_id = plan["run_id"], plan["plan_id"]
            call(f"/api/plans/{plan_id}/changes", {"basis": "baseline"})
            checked("create/save plan and real Baseline/Neural forecast fits")
            require(call(f"/api/runs/{run_id}/start", {})["state"] == "running", "Start failed")
            require(call(f"/api/runs/{run_id}/pause", {})["state"] == "paused", "Pause failed")
            # The server rejects workspace switching during an active run.
            try:
                call("/api/workspace/fresh", {})
                raise AssertionError("Start fresh changed an active workspace")
            except urllib.error.HTTPError as exc:
                require(exc.code == 409, "Unexpected workspace block response")
            require(call(f"/api/runs/{run_id}/resume", {})["state"] == "running", "Resume failed")
            require(call(f"/api/runs/{run_id}/finish", {})["state"] == "completed", "Finish failed")
            summary = call(f"/api/runs/{run_id}/summary")
            staffing = call(f"/api/runs/{run_id}/staffing")
            require(summary["t_finish_ticks"] > 0 and "min_workers" in staffing, "Results/staffing missing")
            require(call("/api/history?window=20")["used_count"] == 7, "Completion missing from history")
            checked("start/pause/resume/finish, active-run reset block, Results, staffing and History")
            # A second opening must reuse the existing process/workspace.
            second_command = ([sys.executable, str(run_exe)] if args.source else [str(run_exe)]) + ["--data-dir", str(data), "--no-browser"]
            second = subprocess.run(second_command, cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=40)
            require(second.returncode == 0 and "already running" in second.stdout, "Double opening did not reuse the existing instance")
            checked("second opening reuses the running review workspace")
            stop()
            base = launch("restart")
            require(call("/api/history?window=20")["used_count"] == 7, "History changed or sample runs were reseeded after restart")
            require(call(f"/api/runs/{run_id}/summary") == summary, "Saved result changed after restart")
            checked("history and exact saved result survive process restart without reseeding")
            if args.browser_script:
                browser_command = [args.node, str(args.browser_script.resolve()), base, str(output)]
                subprocess.run(browser_command, check=True, timeout=240)
                checked("real browser plan/run/results/history/guide workflow against packaged server")
            # Save a planned run as well as completed history, then check archive/restore.
            saved = call("/api/plans", {"window_length": 10, "basis": "baseline"})
            before = call("/api/workspace")["current"]
            fresh = call("/api/workspace/fresh", {})
            require(fresh["current"]["runs"] == 0, "Start fresh did not empty current runs")
            archives = call("/api/workspace")["archives"]
            require(archives, "Start fresh did not create an archive")
            restored = call("/api/workspace/restore", {"archive_id": archives[0]["archive_id"]})
            require(restored["current"] == before, "Restore did not restore exact workspace counts")
            require(call(f"/api/runs/{saved['run_id']}")["state"] == "planned", "Saved plan was lost during restore")
            call(f"/api/runs/{saved['run_id']}/cancel", {})
            checked("Start fresh archives and Restore preserves saved plans and completed runs")
            stop()
            base = launch("after-restore")
            require(call(f"/api/runs/{run_id}/summary") == summary, "Original result lost after restore/restart")
            checked("restored workspace survives another restart")
            # Occupying the preferred port must not prevent launch or attach to another app.
            stop()
            with socket.socket() as occupied:
                occupied.bind(("127.0.0.1", 0))
                occupied.listen()
                preferred = occupied.getsockname()[1]
                log = (output / "port-conflict.log").open("w", encoding="utf-8")
                logs.append(log)
                previous_pid = json.loads((data / "launcher.json").read_text())["pid"]
                command = ([sys.executable, str(run_exe)] if args.source else [str(run_exe)]) + ["--data-dir", str(data), "--no-browser", "--port", str(preferred)]
                flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
                process = subprocess.Popen(command, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
                state = wait_for(lambda: (lambda s: s if s.get("ready") and s.get("pid") != previous_pid else None)(json.loads((data / "launcher.json").read_text())))
                require(state["port"] != preferred, "Occupied port was reused")
                base = f"http://127.0.0.1:{state['port']}"
                require(call("/api/health")["status"] == "ok", "Fallback port is not healthy")
            checked("occupied-port fallback stays on loopback")
            report["status"] = "passed"
        except BaseException as exc:
            report["status"] = "failed"
            report["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            stop()
            for log in logs:
                log.close()
            report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("PACKAGED APPLICATION VERIFICATION PASSED", flush=True)


if __name__ == "__main__":
    main()
