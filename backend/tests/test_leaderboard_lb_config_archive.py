"""The board rebuild finds Nova's archive.db without a personal path (#1068, #1265).

``lb_config.ARCHIVE_DB`` used to default to a hard-coded ``C:\\Users\\<user>\\github\\Nova\\backend\\.cache\\archive.db``:
the main checkout's archive, even from a worktree. Now: ``NOVA_ARCHIVE_DB``, else ``NOVA_CACHE_DIR``'s, else the main
checkout's ``backend/.cache/archive.db`` (from a linked worktree, found through its ``.git`` pointer by
``cat_config.checkouts``, the helper the .env lookup uses), then the worktree's own, then the moved cache on F:.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RESEARCH = Path(__file__).resolve().parents[2] / "research" / "leaderboard"
if str(RESEARCH) not in sys.path:
    sys.path.insert(0, str(RESEARCH))

import constants_data_root  # noqa: E402
import lb_config  # noqa: E402  (research/leaderboard/lb_config.py)


@pytest.fixture(autouse=True)
def _no_overrides(tmp_path, monkeypatch):
    """No environment override, and the moved cache is a folder of this test's, never the operator's F: drive."""
    monkeypatch.delenv("NOVA_ARCHIVE_DB", raising=False)
    monkeypatch.delenv("NOVA_CACHE_DIR", raising=False)
    monkeypatch.setattr(constants_data_root, "DATA_CACHE_TARGET_WIN", str(tmp_path / "moved-cache"))


def _archive(checkout: Path) -> Path:
    path = checkout / "backend" / ".cache" / "archive.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def _worktree(tmp_path: Path) -> tuple[Path, Path]:
    main, wt = tmp_path / "Nova", tmp_path / "Nova-wt"
    (main / ".git" / "worktrees" / "Nova-wt").mkdir(parents=True)
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'Nova-wt'}\n", encoding="utf-8")
    return main, wt


def test_a_main_checkout_reads_its_own_archive(tmp_path):
    (tmp_path / ".git").mkdir()
    own = _archive(tmp_path)
    assert lb_config.archive_db(tmp_path) == own


def test_a_worktree_reads_the_main_checkout_s_archive_before_its_own(tmp_path):
    main, wt = _worktree(tmp_path)
    desk = _archive(main)
    _archive(wt)                      # a backend started in the worktree leaves its own, empty one
    assert lb_config.archive_db(wt) == desk


def test_a_worktree_without_a_main_archive_reads_its_own(tmp_path):
    _, wt = _worktree(tmp_path)
    own = _archive(wt)
    assert lb_config.archive_db(wt) == own


def test_with_no_archive_on_disk_the_main_checkout_s_is_named(tmp_path):
    main, wt = _worktree(tmp_path)
    assert lb_config.archive_db(wt) == main / "backend" / ".cache" / "archive.db"


def test_nova_archive_db_comes_first(tmp_path, monkeypatch):
    explicit = tmp_path / "elsewhere" / "archive.db"
    monkeypatch.setenv("NOVA_ARCHIVE_DB", str(explicit))
    monkeypatch.setenv("NOVA_CACHE_DIR", str(tmp_path / "cache"))
    main, wt = _worktree(tmp_path)
    _archive(main)
    assert lb_config.archive_db(wt) == explicit


def test_nova_cache_dir_is_the_only_folder_when_set(tmp_path, monkeypatch):
    """#1265: the desk's cache folder, as ``backend/paths.py`` and ``market_reads/roots.py`` read it."""
    cache = tmp_path / "cache"
    monkeypatch.setenv("NOVA_CACHE_DIR", str(cache))
    main, wt = _worktree(tmp_path)
    _archive(main)
    assert lb_config.archive_db(wt) == cache / "archive.db"


def test_the_moved_cache_is_read_when_no_checkout_holds_an_archive(tmp_path):
    """#1265: ``tools/data_root.py`` moves the cache off the checkout; the rebuild still finds the archive."""
    _, wt = _worktree(tmp_path)
    moved = tmp_path / "moved-cache" / "archive.db"
    moved.parent.mkdir()
    moved.write_bytes(b"")
    assert lb_config.archive_db(wt) == moved


def test_the_rebuild_reads_the_resolved_archive(monkeypatch):
    monkeypatch.undo()               # the module resolved it at import, under the session's own environment
    assert lb_config.ARCHIVE_DB == lb_config.archive_db()


def test_no_personal_path_in_the_source():
    text = Path(lb_config.__file__).read_text(encoding="utf-8")
    assert "Users\\" not in text and "Users/" not in text
