"""Blocks cookies from entering the repository.

    python scripts/check_no_secrets.py                 staged files (pre-commit hook)
    python scripts/check_no_secrets.py --message FILE  a commit message (commit-msg hook)
    python scripts/check_no_secrets.py --history       every file and message (pre-push hook, CI)

It reports the place and the reason. It never prints the secret.
"""
import re
import subprocess
import sys
from pathlib import Path

SOURCE_FILES = (".py", ".js", ".md")
SECRET_NAME = re.compile(r"cookie[^/]*$|\.har$", re.IGNORECASE)
MIN_VALUE_LENGTH = 10

SECRETS = {
    "contains a browser database": re.compile(rb"^SQLite format 3"),
    "contains a cookie in Netscape format": re.compile(
        rb"^(#HttpOnly_)?[\w.-]+[\t ]+(TRUE|FALSE)[\t ]+/\S*[\t ]+(TRUE|FALSE)[\t ]+\d+(\.\d+)?[\t ]+\S+", re.MULTILINE),
    "contains what looks like a session token": re.compile(
        rb"\b(auth_token|ct0|sessionid|SAPISID|LOGIN_INFO|__Secure-\w+)[\"']?\s*[=:]\s*[\"']?[\w%./-]{20,}"),
    "contains cookies exported as JSON": re.compile(
        rb"\"(httpOnly|hostOnly)\"\s*:\s*(true|false)"
        rb"|\{(?=[^{}]*\"domain\"\s*:)(?=[^{}]*\"name\"\s*:)[^{}]*\"value\"\s*:\s*\"[^\"]{10,}\""),
    "contains recorded requests with cookies": re.compile(rb"\"name\"\s*:\s*\"(set-)?cookie\"", re.IGNORECASE),
    # Three or more name=value pairs, with at least one long value
    "contains a cookie header": re.compile(
        rb"(?=[^\r\n]*=[^;\s\"'`]{16,})[\w.-]+=[^;\s\"'`]+;[ ]*[\w.-]+=[^;\s\"'`]+;[ ]*[\w.-]+=[^;\s\"'`]+"),
}


def git(*args, stdin=None):
    return subprocess.run(["git", *args], input=stdin, capture_output=True, check=True).stdout


def plain(content):
    """Drop the mark and the empty bytes of UTF-16, which PowerShell writes, so that one search finds both."""
    return content.replace(b"\0", b"").lstrip(b"\xff\xfe\xef\xbb\xbf")


def local_cookie_values(root):
    """Values in the cookie files of this folder, to search for them literally."""
    values = set()
    for path in root.glob("*cookie*.txt"):
        for line in plain(path.read_bytes()).splitlines():
            if line.startswith(b"#") and not line.startswith(b"#HttpOnly_"):
                continue
            if b"\t" in line:
                candidates = [line.split(b"\t")[-1]]
            else:
                candidates = [pair.partition(b"=")[2] for pair in line.split(b";")]
            values.update(c.strip() for c in candidates if len(c.strip()) >= MIN_VALUE_LENGTH)
    return values


def find_problem(path, content, cookie_values):
    if path and SECRET_NAME.search(path) and not path.endswith(SOURCE_FILES):
        return "is a cookie file"
    content = plain(content)
    for problem, pattern in SECRETS.items():
        if pattern.search(content):
            return problem
    if any(value in content for value in cookie_values):
        return "contains a value from your local cookie files"
    return None


def staged_files():
    names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split(b"\0")
    for name in filter(None, names):
        yield name.decode(), git("show", f":{name.decode()}")


def history():
    """Every file, commit message and tag message as (path or None, label, content)."""
    paths = {}
    for line in git("rev-list", "--all", "--objects").decode().splitlines():
        sha, _, path = line.partition(" ")
        paths[sha] = path
    output = git("cat-file", "--batch", stdin="\n".join(paths).encode())
    position = 0
    while position < len(output):
        end = output.index(b"\n", position)
        sha, kind, size = output[position:end].decode().split()
        content = output[end + 1:end + 1 + int(size)]
        position = end + int(size) + 2
        if kind == "blob":
            yield paths[sha], paths[sha], content
        elif kind in ("commit", "tag"):
            yield None, f"{kind} {sha[:8]}", content


def sources(args):
    if args[:1] == ["--history"]:
        return history()
    if args[:1] == ["--message"]:
        return [(None, "the commit message", Path(args[1]).read_bytes())]
    return ((path, path, content) for path, content in staged_files())


def main():
    root = Path(git("rev-parse", "--show-toplevel").decode().strip())
    cookie_values = local_cookie_values(root)
    problems = [(label, problem) for path, label, content in sources(sys.argv[1:])
                if (problem := find_problem(path, content, cookie_values))]
    for label, problem in problems:
        print(f"BLOCKED: {label} {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
