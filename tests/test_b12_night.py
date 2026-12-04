"""DoppelCode 0.7.0b12, night of 2 Dec: import --discard (A1), secret patterns in check and translate (A2), and text in
output-only calls hidden under strings: scrub (A3). Made-up names; every key-like value here is built at run time and
marked FAKE, so no file holds a realistic credential."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import secretscan  # noqa: E402
from doppelcode.project import DoppelError  # noqa: E402
from doppelcode.project import Project  # noqa: E402
from doppelcode.prompt import PromptTranslator  # noqa: E402

C_SRC = """#include <stdio.h>
int meter_level(int x)
{
    printf("Meter level for Example Corp: %d\\n", x);
    return x;
}
int main(void)
{
    char buf[64];
    snprintf(buf, sizeof buf, "meter-%d", 3);
    puts("Example Corp meter ready");
    return meter_level(buf[0]);
}
"""

PY_SRC = '''import logging

logger = logging.getLogger(__name__)


def meter_label(name):
    print("Example Corp meter", name)
    logger.info("calibrated for %s", name)
    LOG_INFO("custom macro text")
    label = "meter label kept as data"
    return label


def LOG_INFO(text):
    return text
'''


def fake(*parts: str) -> str:
    """A key-shaped test value, put together at run time (never a literal in this file)."""
    return "".join(parts)


def tree(dir_: Path) -> dict[str, str]:
    return {p.relative_to(dir_).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(dir_.rglob("*")) if p.is_file() and ".doppel" not in p.parts}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = self.tmp / "proj"
        (self.p / "src").mkdir(parents=True)
        (self.p / "src" / "meter.c").write_text(C_SRC)
        (self.p / "include").mkdir()
        (self.p / "include" / "meter.h").write_text("int meter_level(int x);\n")
        self.twin = self.tmp / "twin"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def config(self, **kv):
        (self.p / ".doppel").mkdir(exist_ok=True)
        (self.p / ".doppel" / "config.json").write_text(json.dumps(kv))

    def export(self) -> Project:
        Project(self.p, self.twin).export()
        return Project(self.p)

    def tfile(self, proj: Project, orig: str) -> Path:
        return self.twin / proj.vault.baseline[orig]["twin"]


class Discard(Base):
    """A1: import --discard [--only FILE] [--dry-run]."""

    def test_changed_created_deleted_and_the_project_untouched(self):
        proj = self.export()
        before = tree(self.p)
        c = self.tfile(proj, "src/meter.c")
        h = self.tfile(proj, "include/meter.h")
        base_c = c.read_text()
        c.write_text(base_c + "/* agent */\n")
        (self.twin / "src" / "added_by_agent.c").write_text("int fn_9999(void);\n")
        h.unlink()
        dry = proj.discard_twin(dry_run=True)
        self.assertEqual((sorted(dry.restored), dry.removed), (sorted([c.relative_to(self.twin).as_posix(),
                         h.relative_to(self.twin).as_posix()]), ["src/added_by_agent.c"]))
        self.assertTrue((self.twin / "src" / "added_by_agent.c").exists(), "dry run changes nothing")
        rep = Project(self.p).discard_twin()
        self.assertEqual(rep.refused, [])
        self.assertEqual(c.read_text(), base_c)
        self.assertTrue(h.exists())
        self.assertFalse((self.twin / "src" / "added_by_agent.c").exists())
        self.assertEqual(tree(self.p), before, "never writes to the project")
        self.assertEqual(Project(self.p).pending_twin_changes(), [])

    def test_only_one_file_by_project_or_twin_path(self):
        proj = self.export()
        c, h = self.tfile(proj, "src/meter.c"), self.tfile(proj, "include/meter.h")
        c.write_text(c.read_text() + "/* a */\n")
        h.write_text(h.read_text() + "/* b */\n")
        rep = proj.discard_twin(only=["src/meter.c"])           # a project path
        self.assertEqual(rep.restored, [c.relative_to(self.twin).as_posix()])
        self.assertIn("/* b */", h.read_text())
        rep = Project(self.p).discard_twin(only=[h.relative_to(self.twin).as_posix()])     # a twin path
        self.assertEqual(len(rep.restored), 1)
        with self.assertRaises(DoppelError):
            Project(self.p).discard_twin(only=["no/such/file.c"])

    def test_a_base_that_changed_is_refused(self):
        proj = self.export()
        c = self.tfile(proj, "src/meter.c")
        c.write_text(c.read_text() + "/* agent */\n")
        rel = c.relative_to(self.twin).as_posix()
        base = self.p / ".doppel" / "twin_base" / rel
        base.write_text(base.read_text() + "/* forged */\n")
        rep = proj.discard_twin()
        self.assertEqual(rep.restored, [])
        self.assertIn("changed since DoppelCode wrote it", rep.refused[0])
        self.assertIn("/* agent */", c.read_text(), "left as it was")

    def test_cli(self):
        proj = self.export()
        c = self.tfile(proj, "src/meter.c")
        c.write_text(c.read_text() + "/* agent */\n")
        run = lambda *a: subprocess.run([sys.executable, "-m", "doppelcode", "import", str(self.p), "--discard", *a],
                                        capture_output=True, text=True, cwd=ROOT)
        dry = run("--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("(dry run) restored", dry.stdout)
        done = run()
        self.assertIn("restored", done.stdout)
        self.assertIn("The project was not changed", done.stdout)
        self.assertIn("Nothing to discard", run().stdout)


class Secrets(Base):
    """A2: credentials by their format, masked; hints for high-entropy password values."""

    def test_scan_formats_masked(self):
        key = fake("sk-", "ant-", "FAKE", "x" * 30)
        aws = fake("AKIA", "FAKE", "0" * 12)
        gh = fake("ghp", "_", "FAKE", "y" * 34)
        jwt = fake("eyJ", "hbGciFAKE0", ".", "eyJzdWIFAKE1", ".", "c2lnbmFFAKE2")
        conn = fake("postgres://app:", "Fake9Pw7Q", "@db.example.invalid/x")
        pem = fake("-----BEGIN ", "RSA PRIVATE KEY", "-----")
        text = f"a {key} b {aws} c {gh} d {jwt} e {conn}\n{pem}\n"
        hits = secretscan.scan(text)
        kinds = sorted(h.kind for h in hits)
        self.assertEqual(kinds, sorted(["API key", "access key id", "access token", "JWT", "connection string password",
                                        "PEM private key"]))
        for h in hits:
            self.assertTrue(h.shown.endswith("****") or h.kind == "PEM private key")
            self.assertNotIn(h.raw[5:] or "\0", h.shown, "never the whole value")
        self.assertEqual(secretscan.scan(fake("postgres://app:", "${DB_PASS}", "@db/x")), [], "a placeholder")
        hint = secretscan.scan(fake('password = "', "Zq81mX44", "fake99Lw", '"'))
        self.assertEqual([(h.kind, h.hint) for h in hint], [("possible secret", True)])
        self.assertEqual(secretscan.scan('password = "changeme"'), [])
        self.assertEqual(secretscan.scan(text, {key[:4] + "****"}).__len__(), 5, "leak_allow by the masked form")

    def test_check_reports_leaks_and_hints(self):
        key = fake("sk-", "proj-", "FAKE", "z" * 30)
        (self.p / "src" / "keys.c").write_text(f'static const char *api = "{key}";\n'
                                               + 'static const char *password = "' + fake("Zq81mX44", "fake99Lw") + '";\n')
        (self.p / "build.cfg").write_text(fake("url = mysql://root:", "Fake7Pw9", "@host/db\n"))
        # b13: export stops on credentials; with leak_allow it writes the twin, and check reports them once the
        # allow list no longer covers them
        with self.assertRaises(DoppelError):
            self.export()
        self.config(leak_allow=["sk-p****", "Fake****"])
        proj = self.export()
        self.config(leak_allow=[])
        rep = Project(self.p, self.twin).check(compile_check=False)
        leaks = "\n".join(rep.leaks)
        self.assertIn("API key sk-p****", leaks)
        self.assertNotIn(key, leaks + "\n".join(rep.secret_hints))
        self.assertTrue(any("possible secret Zq81****" in h for h in rep.secret_hints), rep.secret_hints)
        # acknowledged with leak_allow
        self.config(leak_allow=["sk-p****"])
        rep2 = Project(self.p, self.twin).check(compile_check=False)
        self.assertNotIn("API key", "\n".join(rep2.leaks))

    def test_translate_warns_with_the_masked_value(self):
        proj = self.export()
        key = fake("sk-", "ant-", "FAKE", "q" * 30)
        tr = PromptTranslator(proj).to_twin(f"Use {key} in meter_level")
        w = [x for x in tr.warnings if x.kind == "secret"]
        self.assertEqual(len(w), 1)
        self.assertEqual((w[0].text, w[0].severity), ("sk-a****", "warning"))
        self.assertNotIn(key, json.dumps([x.to_json() if hasattr(x, "to_json") else vars(x) for x in tr.warnings]))


class OutputStrings(Base):
    """A3: hide_output_strings."""

    def test_c_output_hidden_data_kept_round_trip(self):
        self.config(strings="scrub", hide_output_strings=True)
        proj = self.export()
        twin = self.tfile(proj, "src/meter.c").read_text()
        self.assertNotIn("Example Corp", twin)
        self.assertRegex(twin, r'printf\("str_\d{4} %d\\n", ')
        self.assertIn('-%d", 3)', twin, "snprintf builds data: scrubbed (names replaced), not hidden")
        self.assertNotRegex(twin, r'snprintf\([^;]*"str_\d{4}')
        rep = proj.check(compile_check=False)
        self.assertEqual(rep.roundtrip_failures, [])
        c = self.tfile(proj, "src/meter.c")
        c.write_text(c.read_text() + "/* edit */\n")
        Project(self.p).import_changes()
        self.assertEqual((self.p / "src" / "meter.c").read_text(), C_SRC + "/* edit */\n")

    def test_python_print_logging_and_own_functions(self):
        (self.p / "meter.py").write_text(PY_SRC)
        self.config(strings="scrub", hide_output_strings=True, output_functions=["LOG_INFO"])
        proj = self.export()
        twin = (self.twin / proj.vault.baseline["meter.py"]["twin"]).read_text()
        for gone in ("Example Corp meter", "calibrated for", "custom macro text"):
            self.assertNotIn(gone, twin)
        self.assertIn("%s", twin, "the format skeleton stays")
        self.assertIn(' kept as data"', twin, "not an output call: scrubbed, not hidden")

    def test_off_when_the_key_is_missing(self):
        self.config(strings="scrub")
        proj = self.export()
        self.assertIn("Example Corp", self.tfile(proj, "src/meter.c").read_text())

    def test_init_turns_it_on_and_says_so(self):
        r = subprocess.run([sys.executable, "-m", "doppelcode", "init", str(self.p)], capture_output=True, text=True,
                           cwd=ROOT)
        self.assertIn("turn this off if your tests compare program output", r.stdout)
        self.assertTrue(json.loads((self.p / ".doppel" / "config.json").read_text())["hide_output_strings"])


if __name__ == "__main__":
    unittest.main()
