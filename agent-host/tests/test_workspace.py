from pathlib import Path
import pytest
from theotherside_ai.workspace import Workspace

def test_workspace_reads_project_file(tmp_path: Path):
    (tmp_path / "hello.txt").write_text("hello", encoding="utf-8")
    assert Workspace(tmp_path).read_text("hello.txt") == "hello"

def test_workspace_blocks_path_escape(tmp_path: Path):
    workspace = Workspace(tmp_path / "project")
    with pytest.raises(PermissionError):
        workspace.resolve("../outside.txt")