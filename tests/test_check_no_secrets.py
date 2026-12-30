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


def check(repo, name, content, encoding="utf-8"):
    (repo / name).write_text(content, encoding=encoding)
    subprocess.run(["git", "add", "-f", name], cwd=repo, check=True)
    return run(repo)


def run(repo, *args):
    return subprocess.run([sys.executable, SCRIPT, *args], cwd=repo, capture_output=True, text=True)


TOKEN = "a1" * 20
NETSCAPE = ".x.com\tTRUE\t/\tTRUE\t{}\tid\tabc"


@pytest.mark.parametrize("name, content", [
    ("cookies_x.txt", "anything"),
    ("cookies.txt.bak", "anything"),
    ("Cookies", "anything"),
    ("notes.md", NETSCAPE.format("2147483647")),
    ("notes.md", NETSCAPE.format("1900000000.25")),
    ("notes.md", f"auth_token={TOKEN}"),
    ("notes.md", f"Cookie: SID={TOKEN}; HSID=abc; lang=en"),
    ("export.json", '[{"name": "id", "httpOnly": ' + 'true, "value": "abc"}]'),
    ("export.json", f'[{{"domain": ".x.com", "name": "id", "value": "{TOKEN}"}}]'),
    ("log.json", '{"headers": [{"name": ' + '"Cookie", "value": "id=abc"}]}'),
    ("data.bin", "SQLite format 3\0"),
    ("notes.md", f"copied by mistake: {LOCAL_VALUE}"),
])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_blocks_cookies_without_printing_them(repo, name, content, encoding):
    if encoding == "utf-16" and name == "data.bin":
        pytest.skip("a database is not text")
    result = check(repo, name, content, encoding)
    assert result.returncode == 1
    assert name in result.stderr
    assert LOCAL_VALUE not in result.stderr and TOKEN not in result.stderr


@pytest.mark.parametrize("message, code", [("Fix the X download", 0), (f"Tested with {LOCAL_VALUE}", 1)])
def test_checks_the_commit_message(repo, message, code):
    (repo / "MESSAGE").write_text(message)
    assert run(repo, "--message", "MESSAGE").returncode == code


def test_allows_ordinary_files(repo):
    assert check(repo, "notes.md", "auth_token=YOUR_VALUE; short=1").returncode == 0


@pytest.mark.parametrize("content, message", [(LOCAL_VALUE, "add notes"), ("notes", f"tested with {LOCAL_VALUE}")])
def test_history_finds_a_secret_deleted_later(repo, content, message):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    check(repo, "notes.md", content)
    subprocess.run([*git, "commit", "-qm", message], cwd=repo, check=True)
    subprocess.run(["git", "rm", "-q", "notes.md"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-qm", "remove it"], cwd=repo, check=True)
    assert run(repo, "--history").returncode == 1
