"""Reload backend stops the API that still answers when Windows lists no listener (#1304).

2026-11-10: ``POST /__nova/start-api`` answered 500 "the same instance is still answering".
``scripts/Stop-NovaPorts.ps1`` found the process to stop only from Windows' port listing, which
showed nothing for the API's loopback listener, so it printed "nothing listening", stopped
nothing, and the new API could not bind. Every process here is a temporary one this test
starts on a spare port; the listing is stubbed empty.
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_STOP = _REPO / "scripts" / "Stop-NovaPorts.ps1"
_POWERSHELL = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or not _POWERSHELL.exists(), reason="Windows PowerShell 5.1"
)

# Named run_api.py so its command line reads as Nova's API, like the real one.
_FAKE_API = """
import json, os, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer

if sys.argv[1] == "--launcher":      # stands in for py.exe, the API's parent
    print("up", flush=True)
    time.sleep(120)
    raise SystemExit(0)

parent = int(sys.argv[1])

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in ("/livez", "/api/health"):
            self.send_error(404)
            return
        body = json.dumps({"instance_id": "old", "pid": os.getpid(), "parent_pid": parent}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

server = HTTPServer(("127.0.0.1", 0), Health)
print(server.server_address[1], flush=True)
server.serve_forever()
"""


class _Procs:
    def __init__(self, tmp_path: Path) -> None:
        self.dir = tmp_path
        self.started: list[subprocess.Popen] = []
        (tmp_path / "run_api.py").write_text(_FAKE_API, encoding="ascii")
        (tmp_path / "idle.py").write_text("import time\nprint('up', flush=True)\ntime.sleep(120)\n", encoding="ascii")

    def start(self, script: str, *args: str) -> tuple[subprocess.Popen, str]:
        proc = subprocess.Popen(
            [sys.executable, str(self.dir / script), *args], stdout=subprocess.PIPE, text=True
        )
        self.started.append(proc)
        return proc, proc.stdout.readline().strip()

    def close(self) -> None:
        for proc in self.started:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=15)
            proc.stdout.close()


@pytest.fixture
def procs(tmp_path: Path):
    made = _Procs(tmp_path)
    yield made
    made.close()


def _stop(tmp_path: Path, port: int, api_port: int) -> dict:
    """Stop-NovaPort with Windows' listing showing nothing. ``-Ports ''`` keeps the script's own
    run off every real port whatever version of it is on disk."""
    script = tmp_path / "check.ps1"
    script.write_text(
        textwrap.dedent(
            f"""
            . '{_STOP}' -Ports ''
            function Get-NovaListedOwnerPids([int]$Port) {{ return @() }}   # the listing shows nothing
            $all = @(Stop-NovaPort -Port {port} -ApiPort {api_port} 6>&1)
            $ok = $all | Where-Object {{ $_ -is [bool] }} | Select-Object -Last 1
            $said = ($all | Where-Object {{ $_ -isnot [bool] }} | ForEach-Object {{ "$_" }}) -join "`n"
            @{{ ok = [bool]$ok; said = [string]$said }} | ConvertTo-Json -Compress
            """
        ),
        encoding="ascii",
    )
    done = subprocess.run(
        [str(_POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True, text=True, timeout=120,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def _accepts(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def test_the_api_that_still_answers_is_stopped_when_the_listing_is_empty(tmp_path: Path, procs: _Procs) -> None:
    launcher, _ = procs.start("run_api.py", "--launcher")
    api, port = procs.start("run_api.py", str(launcher.pid))

    seen = _stop(tmp_path, int(port), int(port))

    assert seen["ok"] is True, seen["said"]
    assert api.wait(timeout=15) is not None           # the old API is gone ...
    assert launcher.wait(timeout=15) is not None      # ... with the Nova launcher above it
    assert not _accepts(int(port))
    assert "Windows lists no listener" in seen["said"] and "health answer" in seen["said"]
    assert "nothing listening" not in seen["said"]


def test_a_parent_that_is_not_novas_is_left_running(tmp_path: Path, procs: _Procs) -> None:
    bystander, _ = procs.start("idle.py")
    api, port = procs.start("run_api.py", str(bystander.pid))

    seen = _stop(tmp_path, int(port), int(port))

    assert seen["ok"] is True, seen["said"]
    assert api.wait(timeout=15) is not None
    assert bystander.poll() is None


def test_an_open_port_nobody_can_name_fails_loudly(tmp_path: Path) -> None:
    """It accepts a connection and answers nothing: never "nothing listening", never success."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen(4)
        port = silent.getsockname()[1]
        seen = _stop(tmp_path, port, port)
    assert seen["ok"] is False
    assert "nothing stopped" in seen["said"] and "nothing listening" not in seen["said"]


def test_only_the_api_port_is_asked_who_it_is(tmp_path: Path, procs: _Procs) -> None:
    """The Vite port forwards /api to the API: its health answer would name the wrong process."""
    api, port = procs.start("run_api.py", "0")

    seen = _stop(tmp_path, int(port), int(port) + 1)

    assert seen["ok"] is False
    assert api.poll() is None and _accepts(int(port))
    assert "nothing stopped" in seen["said"]


def test_a_closed_port_is_still_nothing_listening(tmp_path: Path) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as spare:
        spare.bind(("127.0.0.1", 0))
        port = spare.getsockname()[1]
    done = subprocess.run(
        [str(_POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_STOP),
         "-Ports", str(port), "-ApiPort", str(port)],
        capture_output=True, text=True, timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"port {port} -- nothing listening" in done.stdout
