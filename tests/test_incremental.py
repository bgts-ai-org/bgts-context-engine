"""Tests for git-diff based incremental re-index change detection."""

from __future__ import annotations

import subprocess
from pathlib import Path

from bce.indexing.gitsync.local import FileChange, _parse_name_status, changed_files


def test_parse_name_status_added_modified_deleted():
    raw = "A\0new.py\0M\0mod.py\0D\0gone.py\0"
    changes = _parse_name_status(raw)
    by_path = {c.path: c.status for c in changes}
    assert by_path == {"new.py": "added", "mod.py": "modified", "gone.py": "deleted"}


def test_parse_name_status_is_sorted_deterministically():
    raw = "M\0z.py\0A\0a.py\0D\0m.py\0"
    changes = _parse_name_status(raw)
    assert [c.path for c in changes] == ["a.py", "m.py", "z.py"]


def test_parse_name_status_normalizes_backslashes():
    raw = "A\0dir\\sub\\file.py\0"
    changes = _parse_name_status(raw)
    assert changes == [FileChange(status="added", path="dir/sub/file.py")]


def test_parse_name_status_unknown_status_treated_as_modified():
    raw = "T\0typechange.py\0"
    changes = _parse_name_status(raw)
    assert changes == [FileChange(status="modified", path="typechange.py")]


def test_parse_name_status_ignores_dangling_status():
    raw = "A\0new.py\0M\0"
    changes = _parse_name_status(raw)
    assert changes == [FileChange(status="added", path="new.py")]


def test_changed_files_are_relative_to_the_indexed_directory(tmp_path: Path):
    def git(*args: str) -> str:
        return subprocess.check_output(
            [
                "git",
                "-C",
                str(tmp_path),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            text=True,
        ).strip()

    package = tmp_path / "packages" / "api"
    sibling = tmp_path / "packages" / "web"
    package.mkdir(parents=True)
    sibling.mkdir(parents=True)
    (package / "entry.py").write_text("before", encoding="utf-8")
    (package / "removed.py").write_text("removed", encoding="utf-8")
    (sibling / "view.py").write_text("before", encoding="utf-8")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "baseline")
    baseline = git("rev-parse", "HEAD")

    (package / "entry.py").write_text("after", encoding="utf-8")
    (package / "new.py").write_text("new", encoding="utf-8")
    (package / "removed.py").unlink()
    (sibling / "view.py").write_text("after", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "update")

    assert changed_files(package, baseline) == [
        FileChange("modified", "entry.py"),
        FileChange("added", "new.py"),
        FileChange("deleted", "removed.py"),
    ]
    assert changed_files(tmp_path, baseline) == [
        FileChange("modified", "packages/api/entry.py"),
        FileChange("added", "packages/api/new.py"),
        FileChange("deleted", "packages/api/removed.py"),
        FileChange("modified", "packages/web/view.py"),
    ]
