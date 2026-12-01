"""No tracked script, source or data file names a personal user folder (#1265).

Two PowerShell defaults named the operator's checkout under a Windows user folder, and a tracked results file
listed four plot paths under one. The watchdog scripts now default to the checkout they sit in
(``Split-Path -Parent $PSScriptRoot``), which is the same folder when they run from the desk's checkout -- the
registered task starts ``<checkout>\\scripts\\Watch-NovaLocalhost.ps1`` by its full path -- and the results file
keeps repo-relative paths.

Tests and prose are not scanned: fixtures use made-up user names on purpose, and the runbooks under ``docs/`` name
the desk's checkout for the operator.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_SCRIPTS = _REPO / "scripts"
_POWERSHELL = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
_SCANNED = {".ps1", ".psm1", ".bat", ".cmd", ".sh", ".py", ".json", ".cs", ".js", ".mjs", ".cjs", ".ts", ".tsx",
            ".toml", ".yml", ".yaml", ".ini", ".cfg"}
# A drive, "Users", then a folder name: single or doubled separators (JSON and Python escape the backslash).
_USER_FOLDER = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+([^\\/\s\"'`]+)", re.IGNORECASE)
_WINDOWS_ONLY = pytest.mark.skipif(sys.platform != "win32" or not _POWERSHELL.exists(), reason="Windows PowerShell 5.1")
_RESEARCH = _REPO / "research"


def _is_test(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    return ("tests" in parts or "e2e" in parts or name.startswith("test_") or name == "conftest.py"
            or ".test." in name or ".spec." in name)


def _personal(text: str) -> list[str]:
    """Every user-folder path in ``text`` that names a real folder: ``<you>`` placeholders and Public are not one."""
    return [m.group(0) for m in _USER_FOLDER.finditer(text)
            if not m.group(1).startswith(("<", "{", "$", "%")) and m.group(1).lower() != "public"]


def _tracked() -> list[str]:
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=_REPO, capture_output=True, check=True, timeout=120)
    return [p for p in listed.stdout.decode("utf-8").split("\0") if p]


def test_the_scan_knows_a_personal_path_from_a_placeholder() -> None:
    drive = "C:" + "\\"
    assert _personal(drive + "Users\\someone\\github\\Nova") == [drive + "Users\\someone"]
    assert _personal('"C:' + "\\\\Users\\\\someone\\\\x.png" + '"') == ["C:" + "\\\\Users\\\\someone"]
    assert _personal("c:/users/someone/x") == ["c:/users/someone"]
    assert _personal(drive + "Users\\<you>\\github\\Nova") == []
    assert _personal(drive + "Users\\Public\\Desktop") == []
    assert _personal("research/bb_mr/plots/x.png") == []


def test_no_tracked_script_source_or_data_file_names_a_user_folder() -> None:
    if not (_REPO / ".git").exists():
        pytest.skip("not a git checkout")
    found = []
    scanned = 0
    for rel in _tracked():
        if Path(rel).suffix.lower() not in _SCANNED or _is_test(rel):
            continue
        path = _REPO / rel
        if not path.is_file():
            continue
        scanned += 1
        for hit in _personal(path.read_text(encoding="utf-8", errors="replace")):
            found.append(f"{rel}: {hit}")
    assert scanned > 500, scanned
    assert not found, "a personal user folder in tracked files:\n" + "\n".join(found[:40])


def test_the_files_the_issue_named_are_among_the_scanned() -> None:
    for rel in ("scripts/NovaLocalhost.Common.ps1", "scripts/Register-NovaLocalhostWatchdog.ps1",
                "research/bb_mr/results/all_experiments.json", "research/market_reads/roots.py",
                "research/leaderboard/lb_config.py", "tools/nova-launcher/Program.cs"):
        assert Path(rel).suffix.lower() in _SCANNED and not _is_test(rel), rel
        assert _personal((_REPO / rel).read_text(encoding="utf-8")) == [], rel


def test_both_watchdog_defaults_are_the_script_s_own_checkout() -> None:
    default = "{ $env:NOVA_REPO } else { Split-Path -Parent $PSScriptRoot }"
    assert f"$script:NovaRepo = if ($env:NOVA_REPO) {default}" in (_SCRIPTS / "NovaLocalhost.Common.ps1").read_text("ascii")
    assert f"$repo = if ($env:NOVA_REPO) {default}" in (_SCRIPTS / "Register-NovaLocalhostWatchdog.ps1").read_text("ascii")


def _run_powershell(script: Path, nova_repo: str | None) -> str:
    env = {k: v for k, v in os.environ.items() if k.upper() != "NOVA_REPO"}
    if nova_repo is not None:
        env["NOVA_REPO"] = nova_repo
    done = subprocess.run(
        [str(_POWERSHELL), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True, text=True, timeout=120, env=env,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip().splitlines()[-1]


def _copied_checkout(tmp_path: Path) -> Path:
    """A checkout elsewhere: the watchdog's scripts copied into ``<tmp>/Nova desk/scripts``."""
    checkout = tmp_path / "Nova desk"
    (checkout / "scripts").mkdir(parents=True)
    for name in ("NovaLocalhost.Common.ps1", "NovaProcessPriority.ps1", "NovaPortProbe.ps1",
                 "Register-NovaLocalhostWatchdog.ps1"):
        shutil.copy(_SCRIPTS / name, checkout / "scripts" / name)
    return checkout


@_WINDOWS_ONLY
def test_the_watchdog_runs_the_checkout_its_scripts_sit_in(tmp_path: Path) -> None:
    """What the registered task does: ``-File <checkout>\\scripts\\Watch-NovaLocalhost.ps1`` dot-sources the common
    script beside it. With no NOVA_REPO, the repo, its logs and its .env are that checkout's."""
    checkout = _copied_checkout(tmp_path)
    probe = checkout / "scripts" / "probe.ps1"
    probe.write_text(
        ". (Join-Path $PSScriptRoot 'NovaLocalhost.Common.ps1')\n"
        "Write-Output ($script:NovaRepo + '|' + $script:NovaWatchLog)\n",
        encoding="ascii",
    )
    repo, log = _run_powershell(probe, None).split("|")
    assert Path(repo) == checkout
    assert Path(log) == checkout / "logs" / "nova-localhost-watch.log"
    elsewhere = tmp_path / "named"
    repo, log = _run_powershell(probe, str(elsewhere)).split("|")
    assert Path(repo) == elsewhere and Path(log) == elsewhere / "logs" / "nova-localhost-watch.log"


@_WINDOWS_ONLY
def test_the_registration_names_the_watchdog_of_the_checkout_it_sits_in(tmp_path: Path) -> None:
    """The registration's own first lines, run from a copy: everything before the task is touched. It resolves
    the watchdog script the task will start; nothing is registered."""
    checkout = _copied_checkout(tmp_path)
    text = (checkout / "scripts" / "Register-NovaLocalhostWatchdog.ps1").read_text(encoding="ascii")
    head = text[: text.index("$taskName")]
    assert "ScheduledTask" not in head and "Start-Process" not in head
    probe = checkout / "scripts" / "probe-register.ps1"
    probe.write_text(head + "Write-Output $watch\n", encoding="ascii")
    assert Path(_run_powershell(probe, None)) == checkout / "scripts" / "Watch-NovaLocalhost.ps1"
    assert Path(_run_powershell(probe, str(tmp_path / "named"))) == tmp_path / "named" / "scripts" / "Watch-NovaLocalhost.ps1"


def test_a_results_file_keeps_repo_relative_plot_paths(tmp_path: Path) -> None:
    if str(_REPO) not in sys.path:
        sys.path.insert(0, str(_REPO))
    from research.bb_mr.config import PLOTS_DIR, repo_relative

    assert repo_relative([str(PLOTS_DIR / "a.png")]) == ["research/bb_mr/plots/a.png"]
    assert repo_relative([str(tmp_path / "plots" / "b.png")], repo=tmp_path) == ["plots/b.png"]
    assert repo_relative([str(tmp_path / "outside" / "c.png")], repo=tmp_path / "repo") == ["c.png"]


def test_the_tracked_results_file_lists_plots_that_are_in_the_repo() -> None:
    import json

    plots = json.loads((_RESEARCH / "bb_mr" / "results" / "all_experiments.json").read_text(encoding="utf-8"))["generated_plots"]
    assert len(plots) == 4
    for plot in plots:
        assert not Path(plot).is_absolute() and "\\" not in plot, plot
        assert (_REPO / plot).is_file(), plot


def test_the_front_door_finds_the_main_checkout_through_the_shared_lookup(tmp_path: Path, monkeypatch) -> None:
    """``roots._main_checkout`` was a third copy of ``cat_config.checkouts``; now it is that lookup."""
    if str(_RESEARCH) not in sys.path:
        sys.path.insert(0, str(_RESEARCH))
    from market_reads import roots

    assert "gitdir" not in Path(roots.__file__).read_text(encoding="utf-8")
    main, wt = tmp_path / "Nova", tmp_path / "Nova-wt"
    (main / ".git" / "worktrees" / "Nova-wt").mkdir(parents=True)
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'Nova-wt'}\n", encoding="utf-8")
    monkeypatch.delenv("NOVA_CACHE_DIR", raising=False)
    monkeypatch.setattr(roots, "REPO", wt)
    assert roots._main_checkout() == main
    assert roots.cache_candidates()[:2] == [main / "backend" / ".cache", wt / "backend" / ".cache"]
    monkeypatch.setattr(roots, "REPO", main)
    assert roots._main_checkout() == main
