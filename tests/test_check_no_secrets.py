import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "check_no_secrets.py"
LOCAL_VALUE = "made-up-value-123456"


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    (tmp_path / "cookies.txt").write_text(f"# help\nsession={LOCAL_VALUE}; short=1\n")
    return tmp_path


def check(repo, name, content, *args):
    (repo / name).write_text(content)
    subprocess.run(["git", "add", "-f", name], cwd=repo, check=True)
    return subprocess.run([sys.executable, SCRIPT, *args], cwd=repo, capture_output=True, text=True)


@pytest.mark.parametrize("name, content", [
    ("cookies_x.txt", "anything"),
    ("notes.md", ".x.com\tTRUE\t/\tTRUE\t2147483647\tid\tabc"),
    ("notes.md", "auth_token=" + "a1" * 20),
    ("notes.md", f"copied by mistake: {LOCAL_VALUE}"),
])
def test_blocks_cookies_without_printing_them(repo, name, content):
    result = check(repo, name, content)
    assert result.returncode == 1
    assert name in result.stderr
    assert LOCAL_VALUE not in result.stderr


def test_allows_ordinary_files(repo):
    assert check(repo, "notes.md", "auth_token=YOUR_VALUE; short=1").returncode == 0


def test_history_finds_a_secret_deleted_later(repo):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    check(repo, "notes.md", LOCAL_VALUE)
    subprocess.run([*git, "commit", "-qm", "leak"], cwd=repo, check=True)
    subprocess.run(["git", "rm", "-q", "notes.md"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-qm", "remove it"], cwd=repo, check=True)
    result = subprocess.run([sys.executable, SCRIPT, "--history"], cwd=repo, capture_output=True, text=True)
    assert result.returncode == 1
