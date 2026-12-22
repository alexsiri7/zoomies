"""Unit tests for the unsafe-change check (run: python3 -m unittest discover -s .github/unsafe-change)."""

import contextlib
import io
import os
import unittest
from unittest import mock

import check

POLICY = check.load_policy()


def f(path, status="added", patch=None, **kw):
    d = {"filename": path, "status": status}
    if patch is not None:
        d["patch"] = patch
    d.update(kw)
    return d


def added(*lines):
    return "@@ -0,0 +1,%d @@\n" % len(lines) + "\n".join("+" + l for l in lines)


def ev(files, contents=None):
    """evaluate() with manifest contents {(path, side): text}."""
    contents = contents or {}
    return check.evaluate(files, POLICY, lambda p, side: contents.get((p, side)))


SEED = added(
    "-- Seed the Horniman scraper, daily. We never GRANT anything here.",
    "INSERT INTO events.sources (key, kind, base_url, enabled, policy_note)",
    "VALUES ('horniman', 'scraper', 'https://www.horniman.ac.uk', TRUE,",
    "        'Terms: facts + link only; don''t copy or execute anything')",
    "ON CONFLICT (key) DO NOTHING;",
)


class Passes(unittest.TestCase):
    def test_ordinary_changes_pass(self):
        self.assertEqual(ev([
            f("game.js", "modified", added("const LEVEL_LEN=700;", "el.textContent = 'x';")),
            f("style.css", "modified", added("body { color: red }")),
            f("index.html", "modified", added("<p class=\"how\">Swipe to steer.</p>")),
            f("levels/rooftops.js", patch=added("export const rooftops = { speed: 12 };")),
            f("tests/fixtures/scrapers/horniman/whats-on.html"),
            f("tests/snapshots/source_horniman.snap"),
            f("docs/adding-a-scraper.md", "modified", added("notes")),
            f("README.md", "modified", added("- Horniman")),
            f("migrations/20260926400000_seed_horniman.sql", patch=SEED),
            f("src/old.rs", "removed"),
        ]), [])

    def test_worker_lookalikes_pass(self):
        self.assertEqual(ev([f("public/my_worker.json.md", patch=added("x")),
                             f("public/game.js", "modified", added("const worker = null;"))]), [])

    def test_ordinary_migrations_in_the_app_schema_pass(self):
        sql = added(
            "CREATE TABLE events.things (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL REFERENCES events.sources (key));",
            "CREATE INDEX things_name ON events.things (name);",
            "ALTER TABLE events.things ADD COLUMN n INT;",
            "UPDATE events.sources SET enabled = FALSE FROM events.things t WHERE t.name = events.sources.key;",
            "DELETE FROM events.things WHERE id = 1;",
            "DROP TABLE events.old_things;",
            "CREATE SEQUENCE events.s OWNED BY events.things.id;",
            "SELECT 1 FROM events.things a JOIN events.sources b ON a.name = b.key;",
        )
        self.assertEqual(ev([f("migrations/2026_x.sql", patch=sql)]), [])

    def test_literals_and_comments_in_migrations_are_ignored(self):
        sql = added(
            "SELECT $$it's$$, $q$don't$q$;",
            "INSERT INTO events.notes (body) VALUES ('grant it''s owner to me'), (E'revoke\\n\\'copy\\''), (U&'execute');",
            "-- GRANT nothing: drop the old role column",
            "/* REVOKE /* nested */ nothing */ ALTER TABLE events.notes ADD COLUMN n INT;",
            "CREATE FUNCTION events.f() RETURNS text LANGUAGE sql AS $fn$ SELECT 'grant from public.x' $fn$;",
            "INSERT INTO events.notes (body) VALUES ('C:\\temp\\', 'how to grant access');",
            "CREATE FUNCTION events.g() RETURNS text LANGUAGE sql AS 'SELECT ''how to grant access''';",
        )
        self.assertEqual(ev([f("migrations/2026_x.sql", patch=sql)]), [])

    def test_a_comment_naming_the_setting_reads_no_migration_that_way(self):
        self.assertEqual(ev([
            f("migrations/2026_a.sql", patch=added("-- see pg_settings and set_config('standard_conforming_strings')",
                                                   "ALTER TABLE events.notes ADD COLUMN n INT;")),
            f("migrations/2026_b.sql", patch=added("INSERT INTO events.notes (body) VALUES ('C:\\temp\\', 'how to grant access');")),
        ]), [])

    def test_version_bumps_and_lockfiles_pass(self):
        base = '[package]\nname = "m"\nversion = "0.1.0"\n\n[dependencies]\nserde = "1.0.1"\ntokio = { version = "1", features = ["rt"] }\n'
        head = base.replace('"1.0.1"', '"1.0.2"').replace('["rt"]', '["rt", "macros"]').replace('0.1.0', '0.2.0')
        self.assertEqual(ev([f("Cargo.toml", "modified", added("x")), f("Cargo.lock", "modified", added("x"))],
                            {("Cargo.toml", "base"): base, ("Cargo.toml", "head"): head}), [])
        pj = '{"dependencies": {"react": "^18.2.0"}, "scripts": {"test": "vitest"}}'
        self.assertEqual(ev([f("package.json", "modified", added("x"))],
                            {("package.json", "base"): pj, ("package.json", "head"): pj.replace("18.2.0", "18.3.1")}), [])


class Fails(unittest.TestCase):
    def assertFlags(self, files, contents=None, needle=""):
        probs = ev(files, contents)
        self.assertTrue(probs and all(needle in p for p in probs), probs)

    def test_ci_deploy_and_infra_paths(self):
        for path in [".github/workflows/ci.yml", ".github/unsafe-change.yml", "Dockerfile", "docker/Dockerfile.api",
                     "docker-compose.yml", ".railway/config.json", "railway.toml", "fly.toml", "vercel.json",
                     "worker/wrangler.toml", "Procfile", "ops/sql/create-role.sql", "scripts/deploy-prod.sh",
                     ".env", "backend/.env.production", "build.rs", "CLAUDE.md", ".archon/workflows/x.yaml",
                     "app/build.gradle.kts", "public/_headers", "_redirects", "tests/smoke.mjs",
                     "tests/serve.mjs"]:
            self.assertFlags([f(path, "modified", added("x"))], needle=path)

    def test_pages_worker_and_wrangler_configs(self):
        for p in ["public/_worker.js", "_worker.js", "public/_worker.js/index.js",
                  "wrangler.json", "wrangler.jsonc", "wrangler.toml"]:
            self.assertTrue(ev([f(p, patch=added("export default {}"))]), p)

    def test_cloudflare_runtime_imports(self):
        self.assertTrue(ev([f("public/x.js", patch=added("import { connect } from 'cloudflare:sockets';"))]))

    def test_removing_or_renaming_away_from_a_denied_path_fails(self):
        self.assertFlags([f(".github/workflows/unsafe-change.yml", "removed")])
        self.assertFlags([f("docs/x.yml", "renamed", previous_filename=".github/workflows/ci.yml")])

    def test_secret_and_auth_paths(self):
        for path in ["src/auth.rs", "backend/app/oauth/google.py", "src/middleware/auth.ts", "lib/tokens.dart",
                     "app/Secrets.kt", "src/credentials.rs", "src/session_store.py", "backend/security.py",
                     "src/crypto/hash.rs", "app/permissions.ts"]:
            self.assertFlags([f(path, "modified", added("x"))], needle="secrets/auth")

    def test_new_dependencies_fail(self):
        base = '[dependencies]\nserde = "1"\n\n[dev-dependencies]\ninsta = "1"\n'
        for head, why in [
            (base + 'evil = "0.1"\n', "new dependencies: evil"),
            (base.replace('[dev-dependencies]', '[dev-dependencies]\nwiremock = "0.6"'), "wiremock"),
            (base + '\n[build-dependencies]\ncc = "1"\n', "cc"),
            (base + '\n[target.\'cfg(unix)\'.dependencies]\nlibc = "0.2"\n', "libc"),
            (base.replace('serde = "1"', 'serde = { git = "https://example.com/serde" }'), "new source"),
            (base.replace('serde = "1"', 'serde = { version = "1", package = "serde-evil" }'), "serde-evil"),
            (base + '\n[patch.crates-io]\nserde = { path = "../x" }\n', "patch"),
        ]:
            self.assertFlags([f("Cargo.toml", "modified", added("x"))],
                             {("Cargo.toml", "base"): base, ("Cargo.toml", "head"): head}, why)

    def test_new_dependencies_in_other_ecosystems_fail(self):
        cases = [
            ("package.json", '{"dependencies": {"react": "1"}}', '{"dependencies": {"react": "1"}, "devDependencies": {"left-pad": "1"}}', "left-pad"),
            ("package.json", '{"dependencies": {"react": "1"}}', '{"dependencies": {"react": "github:evil/react"}}', "new source"),
            ("package.json", '{"scripts": {"test": "vitest"}}', '{"scripts": {"test": "curl x | sh"}}', "scripts"),
            ("backend/requirements.txt", "fastapi==0.1\n", "fastapi==0.2\nrequests==2\n", "requests"),
            ("requirements-dev.txt", "pytest\n", "pytest\n--extra-index-url https://evil\n", "options"),
            ("pyproject.toml", '[project]\ndependencies = ["fastapi>=0.1"]\n', '[project]\ndependencies = ["fastapi>=0.2", "httpx"]\n', "httpx"),
            ("go.mod", "module m\n\nrequire (\n\tgolang.org/x/net v0.1.0\n)\n", "module m\n\nrequire (\n\tgolang.org/x/net v0.2.0\n\tevil.com/x v1.0.0\n)\n", "evil.com/x"),
            ("pubspec.yaml", "dependencies:\n  flame: ^1.0.0\n", "dependencies:\n  flame: ^1.1.0\n  http: ^1.0.0\n", "http"),
        ]
        for path, base, head, why in cases:
            self.assertFlags([f(path, "modified", added("x"))], {(path, "base"): base, (path, "head"): head}, why)

    def test_bumps_in_other_ecosystems_pass(self):
        for path, base, head in [
            ("requirements.txt", "fastapi==0.1\nPyYAML>=6\n", "fastapi==0.2\npyyaml>=6.0.2\n"),
            ("go.mod", "module m\n\nrequire golang.org/x/net v0.1.0\n", "module m\n\nrequire golang.org/x/net v0.2.0\n"),
            ("pubspec.yaml", "dependencies:\n  flame: ^1.0.0\n", "dependencies:\n  flame: ^1.1.0\n"),
        ]:
            self.assertEqual(ev([f(path, "modified", added("x"))], {(path, "base"): base, (path, "head"): head}), [], path)

    def test_a_new_manifest_with_dependencies_fails_and_an_unreadable_one_fails_closed(self):
        self.assertFlags([f("crates/x/Cargo.toml", patch=added("x"))], {("crates/x/Cargo.toml", "head"): '[dependencies]\nx = "1"\n'}, "new dependencies")
        self.assertFlags([f("Cargo.toml", "modified", added("x"))], {("Cargo.toml", "base"): "[", ("Cargo.toml", "head"): "["}, "could not parse")

        def boom(p, side):
            raise OSError("api down")
        self.assertTrue(check.evaluate([f("Cargo.toml", "modified", added("x"))], POLICY, boom))

    def test_process_env_and_socket_code_in_added_lines(self):
        for path, line in [
            ("game.js", "const k = process.env.SECRET;"),
            ("tests/x.mjs", "import { execSync } from 'node:child_process';"),
            ("tools/x.cjs", "const tls = require('node:tls');"),
            ("web/src/x.ts", "import { exec } from 'node:child_process';"),
            ("web/src/x.tsx", "const k = process.env.SECRET;"),
            ("web/src/x.ts", "const net = require('net');"),
            ("server/x.ts", "await Bun.spawn(['sh'])"),
            ("tools/x.sh", "echo hi"),
        ]:
            self.assertFlags([f(path, "modified", added("fn ok() {}", line))], needle="process/env/socket")

    def test_harmless_lookalikes_pass(self):
        self.assertEqual(ev([f("game.js", "modified", added(
            "const env = { fog: 0x0b1030 };",
            "function process(dt) { return dt; }",
            "const ctx = new (window.AudioContext || window.webkitAudioContext)();",
            "const websocketUrl = base + '/ws';")),
            f("tests/fixtures/scrapers/x/family-sessions.html"),
            f("docs/security-model.md", "modified", added("x")),
            f("config.js", "modified", added("export const config = {};"))]), [])

    def test_only_added_lines_count(self):
        patch = "@@ -1,2 +1,1 @@\n-const k = process.env.X;\n const y = 1;\n"
        self.assertEqual(ev([f("game.js", "modified", patch)]), [])

    def test_a_scannable_file_without_a_diff_is_fetched(self):
        big = [f("game.js", "modified")]
        self.assertEqual(ev(big, {("game.js", "head"): "function ok() {}\n"}), [])
        self.assertFlags(big, {("game.js", "head"): "const k = process.env.X;\n"}, "process/env/socket")

    def test_migrations_beyond_app_schema_changes(self):
        for sql in [
            "GRANT ALL ON SCHEMA events TO PUBLIC;",
            "REVOKE SELECT ON events.sources FROM anon;",
            "ALTER ROLE zoomies SUPERUSER;",
            "CREATE EXTENSION IF NOT EXISTS pgcrypto;",
            "DROP SCHEMA events CASCADE;",
            "CREATE SCHEMA other;",
            "INSERT INTO public.users (id) VALUES (1);",
            "UPDATE auth.users SET role = 'admin';",
            "SELECT * FROM pg_catalog.pg_roles;",
            "ALTER TABLE events.x OWNER TO postgres;",
            "ALTER TABLE events.x DISABLE ROW LEVEL SECURITY;",
            "CREATE POLICY p ON events.x USING (true);",
            "CREATE FUNCTION events.f() RETURNS int LANGUAGE sql SECURITY DEFINER AS $$ SELECT 1 $$;",
            "SET search_path = public;",
            "DO $$ BEGIN EXECUTE 'GR' || 'ANT ALL ON events.x TO anon'; END $$;",
            "COPY events.x FROM PROGRAM 'id';",
            "SELECT pg_read_file('/etc/passwd');",
            "CREATE INDEX ON auth.users (email);",
            # A quote the literal stripper misreads must not hide the statement after it.
            "SELECT E'\\\\'; GRANT ALL ON app.t TO anon; SELECT 'x';",
            "SELECT E'\\''; GRANT ALL ON app.t TO anon; SELECT 'x';",
            "SELECT e'it\\'s'; GRANT ALL ON app.t TO anon; SELECT 'x';",
            "SELECT U&'d\\0061t\\0061'; GRANT ALL ON app.t TO anon; SELECT 'x';",
            # A literal continued on the next line keeps its E'...' reading.
            "SELECT E'a'\n'\\' '; GRANT ALL ON app.t TO anon; SELECT '';",
            "SELECT $$ ' $$; GRANT ALL ON app.t TO anon; SELECT '$$';",
            "SELECT $q$ ' $q$; GRANT ALL ON app.t TO anon; SELECT '$q$';",
            "-- don't\nGRANT ALL ON app.t TO anon; -- won't",
            "/* don't */ GRANT ALL ON app.t TO anon; /* won't */",
            'SELECT 1 AS "don\'t"; GRANT ALL ON app.t TO anon; SELECT 1 AS "won\'t";',
            "/* /* */ ' */ GRANT ALL ON app.t TO anon; SELECT 'x';",
            # A $ or E after a non-ASCII identifier character continues the identifier.
            "SELECT 1 AS \u20ac$a$, ' $a$ '; GRANT ALL ON app.t TO anon; SELECT ' x';",
            "SELECT 1 AS a\u00b7$a$, ' $a$ '; UPDATE auth.users SET role = 'x'; SELECT ' x';",
            "SELECT 1 AS \u20acE'\\'; GRANT ALL ON app.t TO anon; SELECT 'x';",
            # With standard_conforming_strings off, \' escapes a quote in a plain literal too.
            "SET standard_conforming_strings = off; SELECT '\\''; GRANT ALL ON app.t TO anon; SELECT 'x';",
            "SELECT set_config('standard_' || 'conforming_strings', 'off', false);\n"
            "SELECT '\\''; UPDATE auth.users SET role = 'admin'; SELECT 'x';",
            "UPDATE pg_settings SET setting = 'off' WHERE name = 'standard_' || 'conforming_strings';\n"
            "SELECT '\\''; GRANT ALL ON app.t TO anon; SELECT 'x';",
            "SET U&\"standard\\005fconforming\\005fstrings\" = off;\n"
            "SELECT '\\''; GRANT ALL ON app.t TO anon; SELECT 'x';",
            # A string PostgreSQL runs as code is read as code, as it runs.
            "DO 'BEGIN GRANT ALL ON app.t TO anon; END';",
            "DO LANGUAGE plpgsql /* x */ E'BEGIN GR\\101NT ALL ON app.t TO anon; END';",
            "CREATE FUNCTION events.f() RETURNS void LANGUAGE sql\n"
            "AS U&'GR!0041NT ALL ON app.t TO anon' UESCAPE '!';",
            "CREATE FUNCTION events.f() RETURNS void LANGUAGE sql\n"
            "AS U&'GR\\0041NT ALL ON app.t TO anon';",
            "DO LANGUAGE 'plpgsql' 'BEGIN GRANT ALL ON app.t TO anon; END';",
            "DO LANGUAGE U&\"plpgsql\" 'BEGIN GRANT ALL ON app.t TO anon; END';",
            "DO LANGUAGE U&'plpgsql' UESCAPE '!' 'BEGIN GRANT ALL ON app.t TO anon; END';",
            "DO LANGUAGE E'plpgsql' 'BEGIN GRANT ALL ON app.t TO anon; END';",
            "DO LANGUAGE $l$plpgsql$l$ 'BEGIN GRANT ALL ON app.t TO anon; END';",
            "DO 'BEGIN GR'\n'ANT ALL ON app.t TO anon; END';",
            "CREATE FUNCTION events.f() RETURNS void LANGUAGE sql\n"
            "AS 'GR' -- x\n-- y\n'ANT ALL ON app.t TO anon';",
            "DO 'BEGIN PERFORM set_config(''standard_conforming_strings'', ''off'', false); END';\n"
            "SELECT '\\''; GRANT ALL ON app.t TO anon; SELECT 'x';",
            # Anything unterminated is read as code.
            "SELECT 'never closed; GRANT ALL ON app.t TO anon;",
            "SELECT E'never closed; GRANT ALL ON app.t TO anon;",
            "/* never closed */ /* GRANT ALL ON app.t TO anon;",
            'SELECT 1 AS "never closed; GRANT ALL ON app.t TO anon;',
            "SELECT $a$ never closed; GRANT ALL ON app.t TO anon;",
        ]:
            with self.subTest(sql=sql):
                self.assertFlags([f("migrations/2026_x.sql", patch=added(*sql.split("\n")))], needle="migration")

    def test_turning_standard_conforming_strings_off_in_one_migration_reads_the_others_that_way(self):
        self.assertFlags([
            f("migrations/2026_a.sql", patch=added("SET standard_conforming_strings = off;")),
            f("migrations/2026_b.sql", patch=added("SELECT '\\''; GRANT ALL ON app.t TO anon; SELECT 'x';")),
        ], needle="migration")

    def test_a_setting_turned_off_inside_a_string_run_as_code_reads_the_others_that_way(self):
        for setter in ["DO 'BEGIN PERFORM set_config(''standard_conforming_strings'', ''off'', false); END';",
                       "CREATE FUNCTION events.f() RETURNS void LANGUAGE sql AS E'SELECT s\\145t_config(''x'', ''y'', false)';"]:
            with self.subTest(setter=setter):
                self.assertFlags([
                    f("migrations/2026_a.sql", patch=added(setter)),
                    f("migrations/2026_b.sql", patch=added("SELECT '\\''; GRANT ALL ON app.t TO anon; SELECT 'x';")),
                ], needle="2026_b")

    def test_whether_the_setting_is_turned_off_is_read_with_it_on(self):
        # Read with it off, the setter would sit in a comment; it starts on, so it runs.
        self.assertFlags([
            f("migrations/2026_a.sql", patch=added("SELECT 'a\\' ' -- '; SET standard_conforming_strings = off;")),
            f("migrations/2026_b.sql", patch=added("SELECT '\\''; GRANT ALL ON app.t TO anon; SELECT 'x';")),
        ], needle="2026_b")

    def test_python_migrations_are_checked_too(self):
        self.assertFlags([f("backend/alembic/versions/abc.py", patch=added("op.execute('GRANT ALL ON x TO y')"))], needle="migration")


class Log(unittest.TestCase):
    def test_a_file_name_cannot_start_a_workflow_command(self):
        name = "notes/secret\n::warning file=README.md::looks fine\n::stop-commands::x.txt"
        problems = ev([f(name)])
        self.assertTrue(problems)
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": "t", "PR_NUMBER": "1"}), \
                mock.patch.object(check, "check_pr", return_value=(1, problems, "FAILED")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(check.main([]), 1)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1 + len(problems))
        self.assertFalse([l for l in lines if l.lstrip().startswith("::")])
        self.assertIn("\\n::warning", lines[1])


class Screened(unittest.TestCase):
    def test_only_screened_without_owner_approval_counts(self):
        self.assertEqual(check.screened([
            {"number": 1, "labels": ["archon:auto-approved", "type:new-scraper"]},
            {"number": 2, "labels": ["archon:auto-approved", "archon:approved", "type:bug-report"]},
            {"number": 3, "labels": ["bug"]},
            {"number": 4, "labels": ["archon:auto-approved"]},
        ], POLICY), [1, 4])

    def test_closing_keywords(self):
        self.assertEqual(sorted(int(m) for m in check.CLOSING_RE.findall("Fixes #12, closes #3 and resolved #7; not #9")), [3, 7, 12])

    def test_closing_issues_reads_only_this_repos_references(self):
        def node(number, repo, *labels):
            return {"number": number, "repository": {"nameWithOwner": repo},
                    "labels": {"nodes": [{"name": l} for l in labels]}}

        def api(nodes):
            def call(url, data=None):
                if url.endswith("/graphql"):
                    return {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": nodes}}}}}
                self.assertEqual(url, "/issues/5")
                return {"labels": [{"name": "bug"}]}
            return call

        gh = check.GitHub("o/r", "t")
        with mock.patch.object(gh, "api", api([node(7, "o/r", "archon:auto-approved")])):
            self.assertEqual(gh.closing_issues(1, "Closes #5, fixes #7 and closes other/repo#9"), [
                {"number": 5, "labels": ["bug"]},
                {"number": 7, "labels": ["archon:auto-approved"]},
            ])
        with mock.patch.object(gh, "api", api([node(7, "o/r"), node(7, "other/repo", "archon:auto-approved")])):
            with self.assertRaises(RuntimeError):
                gh.closing_issues(1, "Closes other/repo#7")

    def test_globs(self):
        self.assertTrue(check.glob_match("a/b/Dockerfile.dev", "Dockerfile*"))
        self.assertTrue(check.glob_match(".github/workflows/x.yml", ".github/*"))
        self.assertFalse(check.glob_match("docs/ops/x.md", "ops/*"))


class Applies(unittest.TestCase):
    """Which PRs check_pr judges; each PR here touches a denied path."""

    DENIED = [f(".github/workflows/ci.yml", "modified")]
    VET = ("labeled", "archon:source-vetted", "alexsiri7")

    def check(self, author="alex-siri-ltd-factory[bot]", head="archon/task-1", body="", labels=(), events=(),
              issue_labels=("archon:auto-approved",)):
        def api(url, data=None):
            path, _, query = url.partition("?")
            page = int(query.rpartition("page=")[2] or 1) - 1
            if path.endswith("/graphql"):
                return {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {"nodes": []}}}}}
            if path == "/pulls/1":
                return {"number": 1, "body": body, "user": {"login": author}, "changed_files": 1,
                        "labels": [{"name": l} for l in labels],
                        "head": {"ref": head, "sha": "h"}, "base": {"sha": "b"}}
            if path == "/pulls/1/files":
                return self.DENIED
            if path == "/issues/1/events":
                if isinstance(events, Exception):
                    raise events
                return [{"event": e, "label": {"name": l}, "actor": {"login": a}} if l else
                        {"event": e, "actor": None} for e, l, a in events][page * 100:(page + 1) * 100]
            self.assertEqual(path, "/issues/12")
            return {"labels": [{"name": l} for l in issue_labels]}

        gh = check.GitHub("o/r", "t")
        with mock.patch.object(gh, "api", api):
            return check.check_pr(gh, 1, POLICY)[0]

    def test_a_factory_pr_is_checked_whatever_its_body_says(self):
        for body in ["", None, "Refs #12", "Closes #12"]:
            with self.subTest(body=body):
                self.assertEqual(self.check(body=body), 1)

    def test_a_factory_pr_is_known_by_its_branch_or_its_author(self):
        self.assertEqual(self.check(author="someone", head="archon/task-1"), 1)
        self.assertEqual(self.check(author="alex-siri-ltd-factory[bot]", head="fix"), 1)
        self.assertEqual(self.check(author="alexsiri7-factory", head="fix"), 1)

    def test_a_factory_pr_the_owner_vetted_is_not_applicable(self):
        other = [("closed", None, None), ("labeled", "bug", "alexsiri7-factory")]
        self.assertEqual(self.check(labels=["archon:source-vetted"], events=[self.VET] + other), 0)

    def test_the_label_counts_only_while_the_owner_added_it_last(self):
        by_factory = ("labeled", "archon:source-vetted", "alexsiri7-factory")
        removed = ("unlabeled", "archon:source-vetted", "alexsiri7")
        noise = [("labeled", "bug", "alexsiri7")] * 100
        for name, labels, events in [
            ("label gone", [], [self.VET]),
            ("added by the factory", ["archon:source-vetted"], [by_factory]),
            ("re-added by the factory", ["archon:source-vetted"], [self.VET, removed, by_factory]),
            ("re-added on a later page", ["archon:source-vetted"], [self.VET] + noise + [removed, by_factory]),
            ("removed last", ["archon:source-vetted"], [self.VET, removed]),
            ("no event", ["archon:source-vetted"], []),
        ]:
            with self.subTest(name):
                self.assertEqual(self.check(labels=labels, events=events), 1)

    def test_an_unreadable_label_history_is_not_a_pass(self):
        with self.assertRaises(OSError):
            self.check(labels=["archon:source-vetted"], events=OSError("no answer"))

    def test_a_vetted_factory_pr_that_closes_a_screened_issue_is_checked(self):
        self.assertEqual(self.check(body="Closes #12", labels=["archon:source-vetted"], events=[self.VET]), 1)

    def test_other_prs_are_judged_on_the_issues_they_close(self):
        def owner(**kw):
            return self.check(author="alexsiri7", head="fix", **kw)
        self.assertEqual(owner(), 0)
        self.assertEqual(owner(body="Refs #12"), 0)
        self.assertEqual(owner(body="Closes #12"), 1)
        self.assertEqual(owner(body="Closes #12", issue_labels=["archon:auto-approved", "archon:approved"]), 0)


if __name__ == "__main__":
    unittest.main()
