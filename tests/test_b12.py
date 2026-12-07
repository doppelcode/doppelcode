"""DoppelCode 0.7.0b12: comments in YAML and Markdown files hidden under comments: hide; Python named %-format keys
("%(rate)d" % {"rate": rate}) consistent with the mapping under strings: hide."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode.project import Project  # noqa: E402
from doppelcode.scriptcomments import comment_spans, script_kind  # noqa: E402
from doppelcode.translate import comment_placeholder  # noqa: E402

YML = """# CI for the meter, by Jane Example
name: meter build   # the job name
on: [push]
env:
  NOTE: "a # in quotes"
  SINGLE: 'it''s # still quoted'
  URL: http://example.com/#anchor
  TEXT: don't # trailing note
jobs:
  build:
    steps:
      - run: |
          # a shell comment inside the block stays
          make all  # so does this
      - name: text
        with:
          body: >-
            # Heading in folded text
            more
      # back at the list level
      - run: echo done
"""

MD = """<!--
Copyright (C) Jane Example, <jane@example.com>, et al.

SPDX-License-Identifier: MIT
-->

# Meter

Text <!-- inline note by Jane --> after.

```html
<!-- in a fence: stays -->
```

~~~
<!-- in a tilde fence: stays -->
~~~

    <!-- indented code: stays -->

Use `<!--` in code. <!-- last one
spans two lines --> tail
"""

C_SRC = "int meter_level(int x) { return x; }\nint main(void) { return meter_level(0); }\n"


def hidden(text: str, kind: str) -> list[str]:
    return [text[a:b] for a, b in comment_spans(text, kind)]


class YamlAndMarkdownSpans(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(script_kind(".github/workflows/ci.yml", ""), "yaml")
        self.assertEqual(script_kind("conf/x.yaml", ""), "yaml")
        self.assertEqual(script_kind("docs/README.md", ""), "markdown")
        self.assertIsNone(script_kind("docs/notes.txt", ""))

    def test_yaml(self):
        self.assertEqual(hidden(YML, "yaml"), ["# CI for the meter, by Jane Example", "# the job name",
                                               "# trailing note", "# back at the list level"])

    def test_markdown(self):
        self.assertEqual(hidden(MD, "markdown"), [
            "<!--\nCopyright (C) Jane Example, <jane@example.com>, et al.\n\nSPDX-License-Identifier: MIT\n-->",
            "<!-- inline note by Jane -->", "<!-- last one\nspans two lines -->"])

    def test_unclosed_markdown_comment_is_left(self):
        self.assertEqual(hidden("# T\n<!-- never closed\ntext\n", "markdown"), [])

    def test_placeholder_keeps_lines(self):
        orig = "<!--\na\nb\n-->"
        ph = comment_placeholder("cmt_0001", orig)
        self.assertEqual(ph, "<!-- cmt_0001\n\n\n -->")
        self.assertEqual(ph.count("\n"), orig.count("\n"))


class RoundTrip(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = self.tmp / "proj"
        (self.p / ".github" / "workflows").mkdir(parents=True)
        (self.p / "docs").mkdir()
        (self.p / "meter.c").write_text(C_SRC)
        (self.p / ".github" / "workflows" / "ci.yml").write_text(YML)
        (self.p / "docs" / "METER.md").write_text(MD)
        self.twin = self.tmp / "twin"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def export(self) -> Project:
        Project(self.p, self.twin).export()
        return Project(self.p)

    def twin_file(self, p: Project, rel: str) -> Path:
        return self.twin / p.vault.baseline[rel]["twin"]

    def test_hidden_in_the_twin_and_restored(self):
        p = self.export()
        yml = self.twin_file(p, ".github/workflows/ci.yml").read_text()
        md_path = self.twin_file(p, "docs/METER.md")
        md = md_path.read_text()
        for text in (yml, md):
            self.assertNotIn("Jane", text)
        self.assertIn("# a shell comment inside the block stays", yml)
        self.assertIn("<!-- in a fence: stays -->", md)
        self.assertEqual(yml.count("\n"), YML.count("\n"))
        self.assertEqual(md.count("\n"), MD.count("\n"))
        md_path.write_text(md.replace("# Meter", "# Meter\n\nAdded by the AI."))
        p.import_changes()
        self.assertEqual((self.p / "docs" / "METER.md").read_text(),
                         MD.replace("# Meter", "# Meter\n\nAdded by the AI."))
        self.assertEqual((self.p / ".github" / "workflows" / "ci.yml").read_text(), YML)

    def test_scrub_leaves_comment_text(self):
        (self.p / ".doppel").mkdir()
        (self.p / ".doppel" / "config.json").write_text(json.dumps({"comments": "scrub"}))
        p = self.export()
        self.assertIn("Jane Example", self.twin_file(p, "docs/METER.md").read_text())


PY = '''import logging


def meter_summary(rate, gain, name, meter_label):
    b = "Rate %(rate)d Hz in %(name)s" % {"rate": rate, "name": name}
    c = "Gain %(gain).1f, 100%% %(rate)s" % dict(gain=gain, rate=rate)
    d = "%(rate)s/%(name)s/%(meter_label)s" % locals()
    e = "Label %(meter_label)s" % {"meter_label": meter_label}
    fmt = logging.Formatter("%(asctime)s %(name)s: %(message)s")
    return b, c, d, e, fmt._fmt


if __name__ == "__main__":
    print(meter_summary(48000, 1.5, "left", "front"))
'''


class NamedFormatKeys(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = self.tmp / "proj"
        (self.p / ".doppel").mkdir(parents=True)
        (self.p / "meter.py").write_text(PY)
        (self.p / ".doppel" / "config.json").write_text(json.dumps({"strings": "hide"}))
        self.twin = self.tmp / "twin"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_twin_runs_and_import_gives_the_original(self):
        Project(self.p, self.twin).export()
        p = Project(self.p)
        twin_py = self.twin / p.vault.baseline["meter.py"]["twin"]
        text = twin_py.read_text()
        self.assertNotIn("meter_label", text)                 # the specifier's key is the alias too
        self.assertIn('"%(asctime)s %(name)s: %(message)s"', text)   # a logging format stays as it is
        run = subprocess.run([sys.executable, str(twin_py)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("48000", run.stdout)
        twin_py.write_text(text.replace("return b, c, d, e", "return b, c, d, e  # edited"))
        p.import_changes()
        self.assertEqual((self.p / "meter.py").read_text(),
                         PY.replace("return b, c, d, e", "return b, c, d, e  # edited"))

    def test_keys_only_before_the_percent_operator(self):
        Project(self.p, self.twin).export()
        p = Project(self.p)
        text = (self.twin / p.vault.baseline["meter.py"]["twin"]).read_text()
        # the key literal is a name, not hidden text. dict(rate=rate) on the same line makes "rate"
        # a dict key, so key and keyword get the same alias (before, the keyword kept "rate" readable)
        alias = p.vault.words["rate"]
        self.assertIn(f'{{"{alias}": {alias}', text)
        self.assertNotIn('"Rate', text)                         # the format's words are still hidden


AC = """# Process this file with autoconf, by Jane Example
dnl a dnl comment
AC_INIT([meter], [1.0], [jane@example.com]) dnl trailing
AC_COMPILE_IFELSE([AC_LANG_PROGRAM([[
#include <stdio.h>
# a hash inside quotes
]], [[return 0;]])], [x=1], [x=0])
if test "x$a" = "x#"; then echo "${#b}"; fi   # shell comment
AC_DEFINE([HAVE_X], [1], [dnl in quotes stays])
"""

TOML = '''# Copyright (C) Jane Example
[tool.x]
a = "b # not a comment"   # a comment
c = 'd#e'
doc = """
# not a comment
"""
lit = \'\'\'
# also not
\'\'\'  # after
'''

REQ = "# docs build, by Jane Example\nsphinx==7.2  # pinned\npkg @ https://example.com/x.zip#egg=pkg\n"

FRONT = """---
c: Copyright (C) Jane Example, <jane@example.com>, et al.
SPDX-License-Identifier: MIT
---

# meter_level

Text.
"""


class MoreCommentKinds(unittest.TestCase):
    """'#' comments in TOML, pip requirement files and configure.ac (also 'dnl')."""

    def test_kinds(self):
        self.assertEqual(script_kind("REUSE.toml", ""), "toml")
        self.assertEqual(script_kind(".github/scripts/requirements-docs.txt", ""), "requirements")
        self.assertEqual(script_kind("constraints.txt", ""), "requirements")
        self.assertEqual(script_kind("configure.ac", ""), "m4")
        self.assertIsNone(script_kind("docs/badwords.txt", ""))

    def test_m4(self):
        self.assertEqual(hidden(AC, "m4"), ["# Process this file with autoconf, by Jane Example",
                                            "dnl a dnl comment", "dnl trailing", "# shell comment"])
        self.assertEqual(comment_placeholder("cmt_0002", "dnl a dnl comment"), "dnl cmt_0002")

    def test_toml(self):
        self.assertEqual(hidden(TOML, "toml"), ["# Copyright (C) Jane Example", "# a comment", "# after"])

    def test_requirements(self):
        self.assertEqual(hidden(REQ, "requirements"), ["# docs build, by Jane Example", "# pinned"])

    def test_round_trip(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            p = tmp / "proj"
            p.mkdir()
            (p / "meter.c").write_text(C_SRC)
            files = {"configure.ac": AC, "typos.toml": TOML, "requirements.txt": REQ}
            for rel, text in files.items():
                (p / rel).write_text(text)
            Project(p, tmp / "twin").export()
            proj = Project(p)
            for rel, text in files.items():
                twin = (tmp / "twin" / proj.vault.baseline[rel]["twin"]).read_text()
                self.assertNotIn("Jane", twin, rel)
                self.assertEqual(twin.count("\n"), text.count("\n"), rel)
            twin_ac = (tmp / "twin" / proj.vault.baseline["configure.ac"]["twin"]).read_text()
            self.assertIn("#include <stdio.h>", twin_ac)        # quoted C code untouched
            self.assertIn("dnl cmt_", twin_ac)
            self.assertEqual(proj.check(compile_check=False).roundtrip_failures, [])
            req = tmp / "twin" / proj.vault.baseline["requirements.txt"]["twin"]
            req.write_text(req.read_text() + "numpy==2.0\n")
            proj.import_changes()
            self.assertEqual((p / "requirements.txt").read_text(), REQ + "numpy==2.0\n")
            for rel in ("configure.ac", "typos.toml"):
                self.assertEqual((p / rel).read_text(), files[rel])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class FrontMatterAuthors(unittest.TestCase):
    """'c: Copyright (C) ...' in Markdown front matter counts as an author line; the twin keeps it."""

    def test_counted_by_check(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            p = tmp / "proj"
            (p / "docs").mkdir(parents=True)
            (p / "meter.c").write_text(C_SRC)
            (p / "docs" / "level.md").write_text(FRONT)
            Project(p, tmp / "twin").export()
            proj = Project(p)
            twin = (tmp / "twin" / proj.vault.baseline["docs/level.md"]["twin"]).read_text()
            self.assertIn("c: Copyright (C) Jane Example", twin)
            rep = proj.check(compile_check=False)
            self.assertIn("Jane Example", rep.author_lines)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
