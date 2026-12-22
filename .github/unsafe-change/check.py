#!/usr/bin/env python3
"""unsafe-change: denylist check for PRs built from screened public submissions.

The factory (interstellarai.net ops/cron) screens issues that public
channels file (site suggestions, Sentry events, ...) and labels the ones it
lets an agent work `archon:auto-approved`. The denylist applies to:

  - every PR the factory opened, unless pr-maintenance vouches for its source
    issues with `archon:source-vetted`, added by the owner's account. The
    factory writes its PRs' text and can add labels itself, so neither a
    missing link nor the label alone exempts one;
  - every PR that closes such an issue without the owner's `archon:approved`.

The rule is in interstellarai.net ops/cron/README.md, "What a project's
`check.py` should read". Such a PR fails this check only if it does something
on the denylist in .github/unsafe-change.yml:

  1. touches CI/deploy/infra/agent-instruction paths (deny_paths + extra_deny_paths);
  2. touches a path naming secrets/credential/auth handling (sensitive_path_words,
     except sensitive_path_exempt: fixtures, snapshots, docs);
  3. adds a NEW dependency (name or git/path/URL source) to a manifest, or
     edits package.json "scripts" / Cargo.toml [patch]/[replace]/build;
  4. adds lines that run processes, read environment variables or open raw
     sockets (code_patterns, per file extension);
  5. adds migration SQL beyond ordinary changes in the app's own schema
     (migrations.deny_sql, schema-qualified names outside app_schemas).

Everything else passes. The factory's pr-maintenance does not merge such a
PR unless this check is green; on failure the owner reviews it.

Runs as `pull_request_target`, so this file and the policy come from the
base branch: a PR cannot weaken the check that judges it. It never checks
out or runs PR code; it reads the PR's file list, patches and manifest
contents from the API as data.

Any other PR passes at once ("not applicable").

Usage (CI): GITHUB_TOKEN=... GITHUB_REPOSITORY=owner/repo PR_NUMBER=n check.py
Dry run:    check.py --dry-run [--policy FILE] PR... (uses `gh auth token`,
            applies the denylist to every PR; prints the verdict per PR)
"""

from __future__ import annotations

import base64
import fnmatch
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
POLICY_PATH = os.path.join(HERE, "..", "unsafe-change.yml")

CLOSING_RE = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)\b", re.I)

# The factory's PRs: the default TRUSTED_AUTHORS of interstellarai.net
# ops/cron/lib/trust.sh without the owner. A login added there goes here too.
FACTORY_AUTHORS = ("alex-siri-ltd-factory[bot]", "alexsiri7-factory")
FACTORY_BRANCH_PREFIX = "archon/"
SOURCE_VETTED_LABEL = "archon:source-vetted"
SOURCE_VETTED_BY = "alexsiri7"

MANIFESTS = ("Cargo.toml", "package.json", "pyproject.toml", "go.mod", "pubspec.yaml")
REQUIREMENTS_RE = re.compile(r"requirements[^/]*\.txt$")


def load_policy(path: str = POLICY_PATH) -> dict:
    with open(path) as fh:
        return yaml.safe_load(fh)


# ── paths ────────────────────────────────────────────────────────────────────


def glob_match(path: str, glob: str) -> bool:
    """fnmatch (`*` crosses `/`); a glob without `/` also matches the basename."""
    if fnmatch.fnmatchcase(path, glob):
        return True
    return "/" not in glob and fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], glob)


def _patch_added(patch: str | None) -> list[str]:
    return [l[1:] for l in (patch or "").splitlines() if l.startswith("+") and not l.startswith("+++")]


# ── dependencies ─────────────────────────────────────────────────────────────


def is_manifest(path: str) -> bool:
    base = path.rsplit("/", 1)[-1]
    return base in MANIFESTS or bool(REQUIREMENTS_RE.fullmatch(base))


def _src(spec) -> str:
    """'' for a registry dependency, else a description of its git/path/URL source."""
    if isinstance(spec, dict):
        for k in ("git", "path", "url", "registry", "registry-index", "hosted", "sdk"):
            if k in spec:
                v = spec[k]
                return "%s=%s" % (k, json.dumps(v, sort_keys=True) if isinstance(v, dict) else v)
        return ""
    if isinstance(spec, str) and re.match(r"(git\+|git:|github:|gitlab:|bitbucket:|https?:|file:|link:|workspace:|npm:|[\w.-]+/[\w.-]+(#|$))", spec.strip()):
        return spec.strip()
    return ""


def _cargo(text: str) -> tuple[set[tuple[str, str]], dict]:
    doc = tomllib.loads(text)
    deps: set[tuple[str, str]] = set()
    def table(t):
        for key, spec in (t or {}).items():
            name = spec.get("package", key) if isinstance(spec, dict) else key
            deps.add((name, _src(spec)))
    tables = [doc, doc.get("workspace", {})] + list(doc.get("target", {}).values())
    for t in tables:
        for k in ("dependencies", "dev-dependencies", "build-dependencies"):
            table(t.get(k))
    special = {k: doc.get(k) for k in ("patch", "replace")}
    special["package.build"] = doc.get("package", {}).get("build")
    special["package.links"] = doc.get("package", {}).get("links")
    return deps, special


def _npm(text: str) -> tuple[set[tuple[str, str]], dict]:
    doc = json.loads(text)
    deps = set()
    for k in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        for name, spec in (doc.get(k) or {}).items():
            deps.add((name, _src(spec)))
    for name in doc.get("bundleDependencies") or doc.get("bundledDependencies") or []:
        deps.add((name, ""))
    return deps, {k: doc.get(k) for k in ("scripts", "overrides", "resolutions", "pnpm", "workspaces")}


_PEP508 = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)")


def _pep508(req: str) -> tuple[str, str]:
    m = _PEP508.match(req)
    if not m:
        return (req.strip(), "unparsed")
    rest = m.group(3)
    src = rest.split("@", 1)[1].split(";")[0].strip() if rest.lstrip().startswith("@") else ""
    return (re.sub(r"[-_.]+", "-", m.group(1)).lower(), src)


def _requirements(text: str) -> tuple[set[tuple[str, str]], dict]:
    deps, special = set(), []
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-") or "://" in line or line.startswith((".", "/")):
            special.append(line)  # options (-r, -e, --index-url, ...) and direct URLs/paths
            continue
        deps.add(_pep508(line))
    return deps, {"options and direct URLs": sorted(special)}


def _pyproject(text: str) -> tuple[set[tuple[str, str]], dict]:
    doc = tomllib.loads(text)
    deps = set()
    proj = doc.get("project", {})
    reqs = list(proj.get("dependencies", []))
    for group in proj.get("optional-dependencies", {}).values():
        reqs += group
    for group in doc.get("dependency-groups", {}).values():
        reqs += [r for r in group if isinstance(r, str)]
    reqs += doc.get("build-system", {}).get("requires", [])
    deps |= {_pep508(r) for r in reqs}
    poetry = doc.get("tool", {}).get("poetry", {})
    tables = [poetry.get("dependencies"), poetry.get("dev-dependencies")]
    tables += [g.get("dependencies") for g in poetry.get("group", {}).values()]
    for t in tables:
        for name, spec in (t or {}).items():
            deps.add((re.sub(r"[-_.]+", "-", name).lower(), _src(spec)))
    tool = doc.get("tool", {})
    special = {"uv.sources": tool.get("uv", {}).get("sources"), "uv.index": tool.get("uv", {}).get("index"),
               "poetry.source": poetry.get("source"), "build-backend": doc.get("build-system", {}).get("build-backend")}
    return deps, special


def _gomod(text: str) -> tuple[set[tuple[str, str]], dict]:
    deps, special, block = set(), [], None
    for raw in text.splitlines():
        line = raw.split("//", 1)[0].strip()
        if not line:
            continue
        if block:
            if line == ")":
                block = None
                continue
            words = line.split()
        else:
            m = re.match(r"(require|replace|exclude|retract|module|go|toolchain|godebug|tool)\b\s*(.*)", line)
            if not m:
                continue
            if m.group(2) == "(":
                block = m.group(1)
                continue
            block_kw, words = m.group(1), m.group(2).split()
            if block_kw == "require" and words:
                deps.add((words[0], ""))
            elif block_kw in ("replace", "tool"):
                special.append(block_kw + " " + " ".join(words))
            continue
        if block == "require" and words:
            deps.add((words[0], ""))
        elif block in ("replace", "tool"):
            special.append(block + " " + " ".join(words))
    return deps, {"replace/tool": sorted(special)}


def _pubspec(text: str) -> tuple[set[tuple[str, str]], dict]:
    doc = yaml.safe_load(text) or {}
    deps = set()
    for k in ("dependencies", "dev_dependencies"):
        for name, spec in (doc.get(k) or {}).items():
            deps.add((name, _src(spec)))
    return deps, {"dependency_overrides": doc.get("dependency_overrides")}


def parse_manifest(path: str, text: str) -> tuple[set[tuple[str, str]], dict]:
    base = path.rsplit("/", 1)[-1]
    parser = {"Cargo.toml": _cargo, "package.json": _npm, "pyproject.toml": _pyproject,
              "go.mod": _gomod, "pubspec.yaml": _pubspec}.get(base, _requirements)
    return parser(text)


def dependency_problems(path: str, base_text: str | None, head_text: str | None) -> list[str]:
    """New dependency names or sources, and changed build hooks (special keys)."""
    empty = "{}" if path.endswith("package.json") else ""
    try:
        before = parse_manifest(path, empty if base_text is None else base_text)
        after = parse_manifest(path, empty if head_text is None else head_text)
    except Exception as e:  # noqa: BLE001 — anything unparsable fails closed
        return ["%s: could not parse the manifest (%s)" % (path, type(e).__name__)]
    problems = []
    old_names = {n for n, _ in before[0]}
    new = sorted(after[0] - before[0])
    new_names = sorted({n for n, _ in new if n not in old_names})
    new_sources = ["%s (%s)" % (n, s) for n, s in new if s and n in old_names]
    if new_names:
        problems.append("%s: adds new dependencies: %s" % (path, ", ".join(new_names)))
    if new_sources:
        problems.append("%s: points dependencies at a new source: %s" % (path, ", ".join(new_sources)))
    changed = sorted(k for k, v in after[1].items() if v not in (None, [], {}, "") and v != before[1].get(k))
    if changed:
        problems.append("%s: changes %s" % (path, ", ".join(changed)))
    return problems


# ── SQL ──────────────────────────────────────────────────────────────────────


_SQL_SPECIAL = re.compile(r"--|/\*|[\"'$]")
_SQL_LITERAL = re.compile(r"'(?:[^']|'')*'")
_SQL_ESCAPED_LITERAL = re.compile(r"'(?:[^'\\]|''|\\.)*'", re.S)
_SQL_DOLLAR_TAG = re.compile(r"\$(?:[^\W\d]\w*)?\$")
_SQL_COMMENT_DELIM = re.compile(r"/\*|\*/")
# PostgreSQL joins two string literals separated by whitespace with a newline in it.
_SQL_CONTINUE = re.compile(r"[ \t\f]*(?:--[^\n\r]*)?[\n\r](?:[ \t\n\r\f\v]|--[^\n\r]*[\n\r])*(?=')")
# What precedes a string literal, less its E or U& prefix, when PostgreSQL runs
# it as code: a DO block, or a function body after AS. A DO block's language
# name may be any identifier or string, which _sql_code leaves as '' or $tag$...$tag$.
_SQL_BODY_BEFORE = re.compile(
    r"\b(?:DO(?: LANGUAGE (?:\w+|\$\w*\$[^$]*\$\w*\$|(?:E|U&)?(?:''|\"[^\"]*\")(?: UESCAPE '')?))?|AS) ?\Z", re.I)
_SQL_E_ESCAPE = re.compile(r"''|\\(?:([0-7]{1,3})|x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8})|(.))", re.S)
_SQL_C_ESCAPES = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
_SQL_UESCAPE = re.compile(r"UESCAPE\b", re.I)
_SQL_UESCAPE_CHAR = re.compile(r"'([^'])'")
# Any way a migration can turn standard_conforming_strings off names one of
# these, or spells the name as a U&"..." identifier.
_SQL_SCS_SETTER = re.compile(r"standard_conforming_strings|set_config|pg_settings|U&\"", re.I)


def _sql_ident_char(text: str, i: int) -> bool:
    """Whether text[i] continues an identifier; PostgreSQL counts any non-ASCII character."""
    return i >= 0 and (text[i].isalnum() or text[i] in "_$" or not text[i].isascii())


def _sql_comment_end(text: str, i: int) -> int | None:
    """End of the /* ... */ comment at i; PostgreSQL nests them."""
    depth = 0
    for m in _SQL_COMMENT_DELIM.finditer(text, i):
        depth += 1 if m.group(0) == "/*" else -1
        if depth == 0:
            return m.end()
    return None


def _sql_skip_blank(text: str, i: int) -> int:
    """Where the next token after whitespace and comments at i starts."""
    while True:
        while i < len(text) and text[i].isspace():
            i += 1
        if text.startswith("--", i):
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        elif text.startswith("/*", i) and (end := _sql_comment_end(text, i)) is not None:
            i = end
        else:
            return i


def _chr(n: int) -> str:
    return chr(n) if n <= 0x10FFFF else ""


def _sql_e_unescape(body: str) -> str:
    """The value of an E'...' literal's body."""
    def one(m):
        octal, x, u, big_u, c = m.groups()
        if m.group(0) == "''":
            return "'"
        if c is not None:
            return _SQL_C_ESCAPES.get(c, c)
        return _chr(int(octal, 8) if octal else int(x or u or big_u, 16))
    return _SQL_E_ESCAPE.sub(one, body)


def _sql_u_unescape(body: str, esc: str) -> str:
    """The value of a U&'...' literal's body, whose escape character is esc."""
    e = re.escape(esc)
    return re.sub(e + r"(?:([0-9A-Fa-f]{4})|\+([0-9A-Fa-f]{6})|" + e + ")",
                  lambda m: _chr(int(m.group(1) or m.group(2), 16)) if m.group(1) or m.group(2) else esc,
                  body.replace("''", "'"))


def _sql_string(text: str, i: int, escaped: bool) -> tuple[int, str] | None:
    """End and raw body of the string literal at i, with any continuations; None if unterminated."""
    literal = _SQL_ESCAPED_LITERAL if escaped else _SQL_LITERAL
    body = ""
    while (m := literal.match(text, i)) is not None:
        body += m.group(0)[1:-1]
        if (c := _SQL_CONTINUE.match(text, m.end())) is None:
            return m.end(), body
        i = c.end()
    return None


def _sql_uescape(text: str, i: int) -> str:
    """The escape character a UESCAPE clause at i names; \\ without one."""
    i = _sql_skip_blank(text, i)
    if (m := _SQL_UESCAPE.match(text, i)) and (c := _SQL_UESCAPE_CHAR.match(text, _sql_skip_blank(text, m.end()))):
        return c.group(1)
    return "\\"


def _sql_code(text: str, backslash_quotes: bool = False) -> str:
    """SQL with comments removed and string literals replaced by ''.

    Reads quotes the way PostgreSQL's lexer does, so a quote inside a
    comment, a "quoted identifier", an E'...' literal or a $tag$ body
    cannot move where a literal ends and hide the statements after it.
    backslash_quotes reads \\' as an escaped quote in plain '...' literals
    too (standard_conforming_strings off). A $tag$ body is kept and read
    the same way, as it is usually function code, and so is the value of
    a literal PostgreSQL runs as code (a DO block or a function body after
    AS). Anything unterminated is kept as code.
    """
    out = []
    tail = ""

    def emit(code: str) -> None:
        nonlocal tail
        out.append(code)
        tail = re.sub(r"\s+", " ", tail + code)[-200:]

    i = 0
    while (m := _SQL_SPECIAL.search(text, i)) is not None:
        start = m.start()
        emit(text[i:start])
        i = start + 1
        token = m.group(0)
        if token == "--":
            i = text.find("\n", start)
            if i < 0:
                return "".join(out)
        elif token == "/*":
            end = _sql_comment_end(text, start)
            if end is not None:
                emit(" ")
                i = end
                continue
            emit(token)
            i = start + 2
        elif token == '"':
            end = text.find('"', i)
            i = len(text) if end < 0 else end + 1
            emit(text[start:i])
        elif token == "'":
            e_prefix = text[start - 1:start] in ("E", "e") and not _sql_ident_char(text, start - 2)
            u_prefix = text[start - 2:start].upper() == "U&" and not _sql_ident_char(text, start - 3)
            escaped = backslash_quotes or e_prefix
            lit = _sql_string(text, start, escaped)
            if lit is None:
                emit(text[start:])
                return "".join(out)
            i, body = lit
            if not _SQL_BODY_BEFORE.search(tail[:len(tail) - e_prefix - 2 * u_prefix]):
                emit("''")
                continue
            if escaped:
                body = _sql_e_unescape(body)
            elif u_prefix:
                body = _sql_u_unescape(body, _sql_uescape(text, i))
            else:
                body = body.replace("''", "'")
            emit(" " + _sql_code(body, backslash_quotes) + " ")
        else:
            tag = None if _sql_ident_char(text, start - 1) else _SQL_DOLLAR_TAG.match(text, start)
            end = -1 if tag is None else text.find(tag.group(0), tag.end())
            if end < 0:
                emit(token)
                continue
            emit(tag.group(0) + _sql_code(text[tag.end():end], backslash_quotes) + tag.group(0))
            i = end + len(tag.group(0))
    out.append(text[i:])
    return "".join(out)


_QUALIFIED = re.compile(
    r"\b(FROM|JOIN|INTO|UPDATE|TABLE|REFERENCES|ON)\s+(?:ONLY\s+)?(?:IF\s+(?:NOT\s+)?EXISTS\s+)?"
    r"\"?([A-Za-z_][A-Za-z0-9_]*)\"?\s*\.\s*\"?[A-Za-z_]", re.I)


def sql_problems(path: str, added: list[str], mig: dict, scs_may_be_off: bool) -> list[str]:
    """scs_may_be_off: whether standard_conforming_strings may be off, where
    \' escapes a quote in a plain '...' literal too; the text is then read both ways."""
    text = "\n".join(added)
    codes = [_sql_code(text)]
    if scs_may_be_off:
        codes.append(_sql_code(text, backslash_quotes=True))
    problems = []
    for pat in mig.get("deny_sql", []):
        m = next((m for code in codes if (m := re.search(pat, code, re.I))), None)
        if m:
            problems.append("%s: migration does more than app-schema changes (%s)" % (path, m.group(0).strip()))
    app = {s.lower() for s in mig.get("app_schemas", [])}
    foreign = {s.lower() for s in mig.get("foreign_schemas", [])}
    bad = set()
    for kw, schema in (q for code in codes for q in _QUALIFIED.findall(code)):
        s = schema.lower()
        if s in foreign or (kw.upper() != "ON" and app and s not in app):
            bad.add(s)
    if bad:
        problems.append("%s: migration touches schema(s) outside %s: %s" % (
            path, "/".join(sorted(app)) or "the app's", ", ".join(sorted(bad))))
    return problems


# ── evaluation (pure apart from `fetch`; unit-tested) ────────────────────────


def _check_deny_path(paths: list[str], deny: list[str]) -> str | None:
    hit = next((g for p in paths for g in deny if glob_match(p, g)), None)
    if hit is None:
        return None
    return "%s: CI/deploy/infra path (%s)" % (paths[0], hit)


def _check_sensitive_path(paths: list[str], words: list[str], exempt: list[str]) -> str | None:
    word = next((w for p in paths if not any(glob_match(p, g) for g in exempt)
                 for w in words if w in p.lower()), None)
    if word is None:
        return None
    return "%s: secrets/auth-handling path (%r)" % (paths[0], word)


def _check_code_pattern(path: str, added: list[str], pats: list[str]) -> str | None:
    for pat in pats:
        line = next((l for l in added if re.search(pat, l)), None)
        if line is not None:
            return "%s: adds process/env/socket code (%s): %.80s" % (path, pat, line.strip())
    return None


def _added_lines(f: dict, path: str, status: str, get) -> list[str]:
    if f.get("patch") is not None:
        return _patch_added(f["patch"])
    if status == "renamed" and not f.get("changes"):
        return []  # a pure rename adds no lines
    text = get(path, "head")
    return (text or "").splitlines()


def _check_manifest(f: dict, path: str, paths: list[str], get) -> list[str] | None:
    if not any(is_manifest(p) for p in paths):
        return None
    status = f["status"]
    try:
        base_text = get(f.get("previous_filename") or path, "base") if status != "added" else None
        head_text = get(path, "head") if status != "removed" else None
    except Exception as e:  # noqa: BLE001
        return ["%s: could not read the manifest (%s)" % (path, e)]
    return dependency_problems(path, base_text, head_text)


def evaluate(files: list[dict], policy: dict, fetch=None) -> list[str]:
    """Problems with the PR's files (empty = pass).

    Each file: {filename, status, patch?, previous_filename?} as the GitHub
    pulls/files API returns them. fetch(path, "base"|"head") returns the
    file's text at that side of the PR, or None if it does not exist there;
    it is called for dependency manifests, and for files a pattern must scan
    whose patch the API left out. It may raise: that fails closed.
    """
    problems: list[str] = []
    deny = list(policy.get("deny_paths", [])) + list(policy.get("extra_deny_paths") or [])
    words = [w.lower() for w in policy.get("sensitive_path_words", [])]
    exempt = policy.get("sensitive_path_exempt") or []
    code_patterns = policy.get("code_patterns", {})
    mig = policy.get("migrations", {})

    def get(path, side):
        if fetch is None:
            raise RuntimeError("no fetcher")
        return fetch(path, side)

    migrations = []
    for f in files:
        path, status = f["filename"], f["status"]
        paths = [path] + ([f["previous_filename"]] if f.get("previous_filename") else [])
        problem = _check_deny_path(paths, deny)
        if problem:
            problems.append(problem)
            continue
        problem = _check_sensitive_path(paths, words, exempt)
        if problem:
            problems.append(problem)
            continue
        probs = _check_manifest(f, path, paths, get)
        if probs is not None:
            problems += probs
            continue
        if status == "removed":
            continue
        ext = path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
        pats = code_patterns.get(ext) or []
        is_mig = any(glob_match(path, g) for g in mig.get("paths", []))
        if not pats and not is_mig:
            continue
        try:
            added = _added_lines(f, path, status, get)
        except Exception as e:  # noqa: BLE001
            problems.append("%s: no diff and could not read the file (%s)" % (path, e))
            continue
        problem = _check_code_pattern(path, added, pats)
        if problem:
            problems.append(problem)
        if is_mig:
            migrations.append((path, added))
    # The setting holds for the rest of the session, which runs every migration
    # in the PR. It starts on, so each setter is looked for reading it on.
    scs_may_be_off = any(_SQL_SCS_SETTER.search(_sql_code("\n".join(added))) for _, added in migrations)
    for path, added in migrations:
        problems += sql_problems(path, added, mig, scs_may_be_off)
    return problems


def screened(issues: list[dict], policy: dict) -> list[int]:
    """Issues only automated screening vetted (no owner approval)."""
    screened_label = policy.get("screened_label", "archon:auto-approved")
    approved_label = policy.get("approved_label", "archon:approved")
    return [i["number"] for i in issues
            if screened_label in i["labels"] and approved_label not in i["labels"]]


def factory_pr(pull: dict) -> bool:
    return pull["head"]["ref"].startswith(FACTORY_BRANCH_PREFIX) or pull["user"]["login"] in FACTORY_AUTHORS


# ── GitHub I/O ───────────────────────────────────────────────────────────────


class GitHub:
    def __init__(self, repo: str, token: str):
        self.repo, self.token = repo, token
        self.base = "https://api.github.com/repos/%s" % repo

    def api(self, url: str, data: bytes | None = None, raw: bool = False):
        req = urllib.request.Request(url if url.startswith("https:") else self.base + url, data=data, headers={
            "Authorization": "Bearer " + self.token,
            "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
            "User-Agent": "unsafe-change-check",
        })
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode() if raw else json.load(r)

    def content(self, path: str, ref: str) -> str | None:
        try:
            return self.api("/contents/%s?ref=%s" % (urllib.parse.quote(path), ref), raw=True)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def api_list(self, url: str) -> list[dict]:
        items, page = [], 1
        while True:
            batch = self.api("%s?per_page=100&page=%d" % (url, page))
            items += batch
            if len(batch) < 100:
                return items
            page += 1

    def pr_files(self, pr: int) -> list[dict]:
        return self.api_list("/pulls/%d/files" % pr)

    def source_vetted(self, pull: dict) -> bool:
        """Whether the PR carries SOURCE_VETTED_LABEL and SOURCE_VETTED_BY put it there."""
        if SOURCE_VETTED_LABEL not in [l["name"] for l in pull["labels"]]:
            return False
        # GitHub lists events oldest first.
        changes = [e for e in self.api_list("/issues/%d/events" % pull["number"])
                   if e["event"] in ("labeled", "unlabeled") and e["label"]["name"] == SOURCE_VETTED_LABEL]
        if not changes or changes[-1]["event"] != "labeled":
            return False
        return (changes[-1]["actor"] or {}).get("login") == SOURCE_VETTED_BY

    def closing_issues(self, pr: int, body: str) -> list[dict]:
        owner, name = self.repo.split("/", 1)
        q = {"query": "query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n){pullRequest(number:$p)"
                      "{closingIssuesReferences(first:20){nodes{number repository{nameWithOwner}"
                      " labels(first:100){nodes{name}}}}}}}",
             "variables": {"o": owner, "n": name, "p": pr}}
        gql = self.api("https://api.github.com/graphql", json.dumps(q).encode())
        labels = {}
        for n in gql["data"]["repository"]["pullRequest"]["closingIssuesReferences"]["nodes"]:
            # Screened issues live in this repo. Fail closed on any other
            # rather than read its number as one of ours.
            if n["repository"]["nameWithOwner"] != self.repo:
                raise RuntimeError("PR #%d closes %s#%d, outside %s"
                                   % (pr, n["repository"]["nameWithOwner"], n["number"], self.repo))
            labels[n["number"]] = [l["name"] for l in n["labels"]["nodes"]]
        for n in {int(m) for m in CLOSING_RE.findall(body or "")} - labels.keys():
            labels[n] = [l["name"] for l in self.api("/issues/%d" % n).get("labels", [])]
        return [{"number": n, "labels": labels[n]} for n in sorted(labels)]


def check_pr(gh: GitHub, pr: int, policy: dict, force: bool = False) -> tuple[int, list[str], str]:
    """(exit code, problems, summary line)."""
    pull = gh.api("/pulls/%d" % pr)
    nums = screened(gh.closing_issues(pr, pull.get("body") or ""), policy)
    if nums:
        reason = "closes " + ", ".join("#%d" % n for n in nums)
    elif force:
        reason = "forced"
    elif factory_pr(pull) and not gh.source_vetted(pull):
        reason = "factory PR without a vetted source issue"
    else:
        return 0, [], "unsafe-change: not applicable (no source issue that only automated screening vetted)"
    files = gh.pr_files(pr)
    shas = {"base": pull["base"]["sha"], "head": pull["head"]["sha"]}
    problems = []
    if len(files) < pull.get("changed_files", 0):
        problems.append("the API listed %d of %d changed files" % (len(files), pull["changed_files"]))
    problems += evaluate(files, policy, lambda path, side: gh.content(path, shas[side]))
    if problems:
        return 1, problems, "unsafe-change: FAILED (%s):" % reason
    return 0, [], "unsafe-change: ok — %d file(s), nothing on the denylist (%s)" % (len(files), reason)


def one_line(text: str) -> str:
    """text with non-printable characters escaped as repr() does.

    Problems quote file names, dependency names and diff text from the PR.
    Git allows a newline in a file name, and a line of the Actions log that
    starts with `::` is a workflow command, so a raw one could forge
    annotations in the log the owner reads.
    """
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def main(argv: list[str]) -> int:
    if argv[:1] == ["--dry-run"]:
        args = argv[1:]
        policy_path = POLICY_PATH
        if args[:1] == ["--policy"]:
            policy_path, args = args[1], args[2:]
        policy = load_policy(policy_path)
        token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
        repo = os.environ.get("GITHUB_REPOSITORY") or subprocess.run(
            ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
            capture_output=True, text=True, check=True).stdout.strip()
        gh = GitHub(repo, token)
        held = 0
        for n in args:
            code, problems, summary = check_pr(gh, int(n), policy, force=True)
            held += code
            print("#%s %s" % (n, "HOLD" if code else "pass"))
            for p in problems:
                print("    - " + one_line(p))
        print("%d of %d would be held" % (held, len(args)))
        return 0
    gh = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"])
    code, problems, summary = check_pr(gh, int(os.environ["PR_NUMBER"]), load_policy())
    print(summary)
    for p in problems:
        print("  - " + one_line(p))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
