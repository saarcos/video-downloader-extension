"""Blocks cookies from entering the repository.

    python scripts/check_no_secrets.py            staged files (pre-commit hook)
    python scripts/check_no_secrets.py --history  every file of every commit (pre-push hook, CI)

It reports the file and the reason. It never prints the secret.
"""
import re
import subprocess
import sys
from pathlib import Path

COOKIE_FILE_NAME = re.compile(r"cookie[^/]*\.(txt|json|sqlite)$", re.IGNORECASE)
NETSCAPE_LINE = re.compile(
    rb"^(#HttpOnly_)?[\w.-]+\t(TRUE|FALSE)\t/[^\t\r\n]*\t(TRUE|FALSE)\t\d+\t[^\t\r\n]+\t[^\r\n]+",
    re.MULTILINE,
)
SESSION_VALUE = re.compile(
    rb"\b(auth_token|ct0|sessionid|SAPISID|__Secure-\w+)[\"']?\s*[=:]\s*[\"']?[\w%./-]{20,}"
)
MIN_VALUE_LENGTH = 10


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout


def local_cookie_values(root):
    """Values in the cookie files of this folder, to search for them literally."""
    values = set()
    for path in root.glob("*cookie*.txt"):
        for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            if line.startswith("#") and not line.startswith("#HttpOnly_"):
                continue
            if "\t" in line:
                candidates = [line.split("\t")[-1]]
            else:
                candidates = [pair.partition("=")[2] for pair in line.split(";")]
            values.update(c.strip().encode() for c in candidates if len(c.strip()) >= MIN_VALUE_LENGTH)
    return values


def find_problem(path, content, cookie_values):
    if COOKIE_FILE_NAME.search(path):
        return "is a cookie file"
    if NETSCAPE_LINE.search(content):
        return "contains a cookie in Netscape format"
    if SESSION_VALUE.search(content):
        return "contains what looks like a session token"
    if any(value in content for value in cookie_values):
        return "contains a value from your local cookie files"
    return None


def staged_files():
    names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split(b"\0")
    for name in filter(None, names):
        yield name.decode(), git("show", f":{name.decode()}")


def files_in_history():
    for line in git("rev-list", "--all", "--objects").decode().splitlines():
        sha, _, path = line.partition(" ")
        if path and git("cat-file", "-t", sha).strip() == b"blob":
            yield path, git("cat-file", "blob", sha)


def main():
    root = Path(git("rev-parse", "--show-toplevel").decode().strip())
    cookie_values = local_cookie_values(root)
    files = files_in_history() if "--history" in sys.argv[1:] else staged_files()
    problems = [(path, problem) for path, content in files
                if (problem := find_problem(path, content, cookie_values))]
    for path, problem in problems:
        print(f"BLOCKED: {path} {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
