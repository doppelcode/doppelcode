"""DoppelCode 0.7.0b11: comments in script files hidden under comments: hide (shell, Perl, PowerShell, batch,
'#!' scripts)."""

from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode.project import Project  # noqa: E402
from doppelcode.scriptcomments import comment_spans, script_kind  # noqa: E402

CMT = r"cmt_\d{4,}"
C_SRC = ("int meter_level(int x) { return x; }\nint meter_peak(int x) { return meter_level(x) + 1; }\n"
         "int meter_core(void) { return meter_peak(2); }\n")

SH = """#!/bin/sh
# build helper for the meter, by Jane Example
set -e
COUNT=$#
echo "total: ${#ARGS} # not a comment"
make all   # build the meter
cat <<EOF > gen.h
# this is data, not a comment
#define METER_LEVEL 3
EOF
x=a#b
"""
PL = """#!/usr/bin/perl
# Author: Jane Example
use strict;
my $re = qr#meter#;   # a trailing comment stays (perl: full lines only)
print <<"END";
# data line
END
=pod

# pod text
=cut
__END__
# after the end
"""
PS1 = """#requires -Version 5
<#
.SYNOPSIS
  Meter helper by Jane Example
#>
# a line comment
$x = "a # b" # trailing
"""
BAT = """@echo off
REM Meter build by Jane Example
:: another note
@rem lower case note
echo REM is not a comment here
"""
TOOL = "#!/bin/bash\n# generator by Jane Example\necho done\n"


class ScriptCommentRuleTests(unittest.TestCase):
    def hidden(self, text: str, kind: str) -> list[str]:
        return [text[a:b] for a, b in comment_spans(text, kind)]

    def test_kinds(self):
        self.assertEqual([script_kind(n, "") for n in ("a.sh", "b.PL", "c.ps1", "d.bat", "e.cmd", "f.awk", "g.txt")],
                         ["shell", "perl", "powershell", "batch", "batch", "hash", None])
        self.assertEqual(script_kind("tools/gen", "#!/usr/bin/env bash\n"), "shell")
        self.assertEqual(script_kind("tools/gen", "#!/usr/bin/perl -w\n"), "perl")
        self.assertEqual(script_kind("tools/gen", "#!/usr/bin/env python3\n"), "hash")
        self.assertIsNone(script_kind("README", "plain text\n"))

    def test_shell(self):
        self.assertEqual(self.hidden(SH, "shell"), ["# build helper for the meter, by Jane Example",
                                                   "# build the meter"])

    def test_perl(self):
        self.assertEqual(self.hidden(PL, "perl"), ["# Author: Jane Example"])

    def test_powershell(self):
        self.assertEqual(self.hidden(PS1, "powershell"), ["<#\n.SYNOPSIS\n  Meter helper by Jane Example\n#>",
                                                          "# a line comment", "# trailing"])

    def test_batch(self):
        self.assertEqual(self.hidden(BAT, "batch"), ["REM Meter build by Jane Example", ":: another note",
                                                     "rem lower case note"])


class ScriptCommentExportTests(unittest.TestCase):
    FILES = {"src/meter.c": C_SRC, "tools/build.sh": SH, "tools/report.pl": PL, "tools/setup.ps1": PS1,
             "tools/make.bat": BAT, "tools/gen": TOOL}

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b11_")).resolve()
        self.orig = self.tmp / "p"
        for rel, text in self.FILES.items():
            (self.orig / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.orig / rel).write_bytes(text.encode("utf-8"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def export(self, **config) -> Project:
        (self.orig / ".doppel").mkdir(exist_ok=True)
        (self.orig / ".doppel" / "config.json").write_text(
            json.dumps({"sensitive_terms": ["Jane Example"], "text_extensions": [".sh", ".pl", ".ps1", ".bat", ".cmd"],
                        **config}), encoding="utf-8")
        Project(self.orig, self.tmp / "twin").export()
        return Project(self.orig)

    def twin_text(self, p: Project, rel: str) -> str:
        return (self.tmp / "twin" / p.vault.baseline[rel]["twin"]).read_bytes().decode("utf-8")

    def test_hidden_with_the_same_lines_and_restored(self):
        p = self.export()                                     # comments: hide is the default
        sh = self.twin_text(p, "tools/build.sh")
        self.assertNotIn("Jane Example", sh)
        self.assertRegex(sh, r"^#!/bin/sh\n# " + CMT + r"\nset -e\n")
        self.assertIn('echo "total: ${#ARGS} # not a comment"', sh)
        self.assertIn("# this is data, not a comment", sh)
        self.assertIn("x=a#b", sh)
        self.assertEqual(sh.count("\n"), SH.count("\n"))
        pl = self.twin_text(p, "tools/report.pl")
        self.assertRegex(pl, r"\n# " + CMT + r"\nuse strict;")
        for kept in ("# a trailing comment stays", "# data line", "# pod text", "# after the end"):
            self.assertIn(kept, pl)
        ps1 = self.twin_text(p, "tools/setup.ps1")
        self.assertRegex(ps1, r"^#requires -Version 5\n<# " + CMT + r"\n\n\n #>\n# " + CMT + r'\n\$x = "a # b" # ' + CMT)
        bat = self.twin_text(p, "tools/make.bat")
        self.assertRegex(bat, r"@echo off\nREM " + CMT + r"\n:: " + CMT + r"\n@rem " + CMT + r"\necho REM is not")
        self.assertRegex(self.twin_text(p, "tools/gen"), r"^#!/bin/bash\n# " + CMT + r"\necho done\n$")
        rep = p.check(compile_check=False)
        self.assertEqual((rep.roundtrip_failures, rep.leaks), ([], []))

    def test_an_ai_edit_keeps_the_hidden_comments(self):
        p = self.export()
        twin = self.tmp / "twin" / p.vault.baseline["tools/make.bat"]["twin"]
        twin.write_bytes(twin.read_bytes().replace(b"echo REM", b"echo built\r\necho REM"))
        p.import_changes()
        text = (self.orig / "tools" / "make.bat").read_text(encoding="utf-8")
        self.assertIn("REM Meter build by Jane Example\n:: another note\n@rem lower case note\n", text)
        self.assertIn("echo built", text)

    def test_scrub_leaves_scripts_as_before(self):
        p = self.export(comments="scrub")
        # names replaced in the comment ('meter' is a renamed file name), the rest as before
        self.assertRegex(self.twin_text(p, "tools/build.sh"), r"\n# build helper for the mod_\d{4}, by Jane Example\n")
        rep = p.check(compile_check=False)
        self.assertTrue(any(k == "author line" for _, _, found in rep.leak_items for k, _ in found))


MAKE = ('SDK := C:\\Repos\\main\\Branches\\jdoe\\sdk\n'
        'TOOLS = "C:\\Program Files\\Vendor Tools\\bin"\n'
        'INC := -IC:/work/jdoe/include -LC:\\work\\jdoe\\lib\n'
        'OUT := /home/root/build\n'
        'URL := https://example.com/x\n'
        'all:\n\tgcc -I$(SDK) src/a.c\n')
PS1_PATHS = '$Sdk = "D:\\Work Area\\jdoe\\sdk"\n$Fmt = "%s://"\n'


class AbsolutePathTests(unittest.TestCase):
    """A4: absolute paths in build and script files never reach the twin, whatever the user name: quoted paths
    with spaces and paths right after -I / -L are hidden whole; check flags any that still reach the twin."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b11_")).resolve()
        self.orig = self.tmp / "p"
        (self.orig / "src").mkdir(parents=True)
        (self.orig / "src" / "a.c").write_text(C_SRC, encoding="utf-8")
        (self.orig / "Makefile").write_text(MAKE, encoding="utf-8")
        (self.orig / "build.ps1").write_text(PS1_PATHS, encoding="utf-8")
        (self.orig / ".doppel").mkdir()
        (self.orig / ".doppel" / "config.json").write_text(json.dumps({"text_extensions": [".ps1"]}), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_build_files_hide_every_path(self):
        Project(self.orig, self.tmp / "twin").export()
        twin = (self.tmp / "twin" / "Makefile").read_text(encoding="utf-8") + \
            (self.tmp / "twin" / "build.ps1").read_text(encoding="utf-8")
        for gone in ("jdoe", "Repos", "Program Files", "Vendor Tools", "Work Area", "C:/", "C:\\", "D:\\", "/home/"):
            self.assertNotIn(gone, twin)
        self.assertIn('TOOLS = "$(DOPPEL_PATH_', twin)
        self.assertRegex(twin, r"INC := -I\$\(DOPPEL_PATH_\d{4}\) -L\$\(DOPPEL_PATH_\d{4}\)")
        self.assertIn("URL := https://example.com/x", twin)
        self.assertIn('$Fmt = "%s://"', twin)
        p = Project(self.orig)
        rep = p.check(compile_check=False)
        self.assertEqual((rep.leaks, rep.roundtrip_failures), ([], []))
        mk = self.tmp / "twin" / "Makefile"
        mk.write_text(mk.read_text(encoding="utf-8") + "# added\n", encoding="utf-8")
        p.import_changes()
        self.assertTrue((self.orig / "Makefile").read_text(encoding="utf-8").startswith(MAKE))

    def test_check_flags_a_whole_quoted_path_left_in_the_twin(self):
        (self.orig / "src" / "paths.py").write_text('DATA = "C:\\\\Data Sets\\\\jdoe\\\\x"\n', encoding="utf-8")
        Project(self.orig, self.tmp / "twin").export()
        rep = Project(self.orig).check(compile_check=False)
        found = [t for _, _, items in rep.leak_items for k, t in items if k == "absolute path"]
        self.assertEqual(len(found), 1, rep.leaks)
        self.assertIn("Data Sets", found[0])


class TwinRootTests(unittest.TestCase):
    """A6: twin_root puts new twins in a neutral folder; check hints when the twin's path holds a sensitive term or
    a part of the project name (the agent sees that path)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_b11_")).resolve()
        self.orig = self.tmp / "atlas_projects" / "Atlas_fw"          # a codename in the parent folder too
        (self.orig / "src").mkdir(parents=True)
        (self.orig / "src" / "a.c").write_text(C_SRC, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_default_next_to_the_project_gets_a_hint(self):
        import io
        from contextlib import redirect_stdout
        from doppelcode import cli
        Project(self.orig).export()
        p = Project(self.orig)
        self.assertEqual(p.twin.parent, self.orig.parent)
        self.assertEqual(p.twin_path_words(), ["atlas"])
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["check", str(self.orig), "--no-compile"])
        self.assertIn("the twin's folder path holds atlas", out.getvalue())
        self.assertIn("twin_root", out.getvalue())

    def test_init_twin_root_puts_new_twins_in_a_neutral_folder(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        from doppelcode import cli
        neutral = self.tmp / "twins"
        with redirect_stdout(io.StringIO()), mock.patch("doppelcode.cli._identity_terms", return_value=([], [])):
            self.assertEqual(cli.main(["init", str(self.orig), "--twin-root", str(neutral)]), 0)
        cfg = json.loads((self.orig / ".doppel" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(Path(cfg["twin_root"]), neutral)
        Project(self.orig).export()
        p = Project(self.orig)
        self.assertEqual(p.twin.parent, neutral)
        self.assertRegex(p.twin.name, r"^twin_[0-9a-f]{6}$")
        self.assertEqual(p.twin_path_words(), [])
        self.assertEqual(p.check(compile_check=False).twin_path_words, [])

    def test_init_prints_the_twin_root_tip_until_one_is_set(self):
        """3a (Eli, 1 Dec): a tip line only; no question, no change of the default."""
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        from doppelcode import cli
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("doppelcode.cli._identity_terms", return_value=([], [])):
            self.assertEqual(cli.main(["init", str(self.orig)]), 0)
        tips = [l for l in out.getvalue().splitlines() if l.startswith("tip:")]
        self.assertEqual(len(tips), 1, out.getvalue())
        self.assertIn("the AI sees the twin's folder path", tips[0])
        self.assertIn("--twin-root", tips[0])
        cfg = json.loads((self.orig / ".doppel" / "config.json").read_text(encoding="utf-8"))
        self.assertIsNone(cfg.get("twin_root"))
        self.assertEqual(Project(self.orig).twin.parent, self.orig.parent, "the default is unchanged")
        for argv in (["init", str(self.orig), "--twin-root", str(self.tmp / "twins")], ["init", str(self.orig)]):
            out = io.StringIO()
            with redirect_stdout(out):
                cli.main(argv)
            self.assertNotIn("tip:", out.getvalue(), argv)          # set now: no tip

    def test_a_twin_exported_before_stays_where_it_is(self):
        Project(self.orig).export()
        before = Project(self.orig).twin
        (self.orig / ".doppel" / "config.json").write_text(json.dumps({"twin_root": str(self.tmp / "twins")}),
                                                          encoding="utf-8")
        self.assertEqual(Project(self.orig).twin, before)


class AttributeNameTests(unittest.TestCase):
    """GCC / Clang attribute names stay: 'format' in __attribute__((format(printf, 1, 2))) was renamed when no
    harvested header made it a known name."""

    def test_attribute_names_kept(self):
        tmp = Path(tempfile.mkdtemp(prefix="doppel_b11_")).resolve()
        try:
            orig = tmp / "p"
            (orig / "src").mkdir(parents=True)
            (orig / "src" / "log.h").write_text(
                "#define METER_PRINTF(a, b) __attribute__((format(printf, a, b)))\n"
                "int meter_log(const char *f, ...) METER_PRINTF(1, 2);\n"
                "static int meter_spare __attribute__((unused));\n", encoding="utf-8")
            (orig / "src" / "a.c").write_text(C_SRC, encoding="utf-8")
            (orig / ".doppel").mkdir()
            (orig / ".doppel" / "config.json").write_text(json.dumps({"include_dirs": []}), encoding="utf-8")
            Project(orig, tmp / "twin").export()
            p = Project(orig)
            twin = (tmp / "twin" / p.vault.baseline["src/log.h"]["twin"]).read_text(encoding="utf-8")
            self.assertIn("__attribute__((format(printf, a, b)))", twin)
            self.assertIn("__attribute__((unused))", twin)
            self.assertNotIn("meter_log", twin)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class IgnoredFileNameTests(unittest.TestCase):
    """A5: after a header is added to ignore, translate neither maps its names nor shows them in notes; the vault
    keeps them (import of older twins)."""

    def test_names_only_in_an_ignored_file(self):
        from doppelcode.prompt import PromptTranslator
        tmp = Path(tempfile.mkdtemp(prefix="doppel_b11_")).resolve()
        try:
            orig = tmp / "p"
            (orig / "src").mkdir(parents=True)
            (orig / "src" / "a.c").write_text(C_SRC, encoding="utf-8")
            (orig / "src" / "old.h").write_text("#define METER_OLD_LIMIT 10\n#define METER_OLD_GAIN 3\n",
                                               encoding="utf-8")
            Project(orig, tmp / "twin").export()
            self.assertIn("METER_OLD_LIMIT", Project(orig).vault.words)
            (orig / ".doppel" / "config.json").write_text(json.dumps({"ignore": [".doppel", "old.h"]}),
                                                         encoding="utf-8")
            Project(orig).export()
            p = Project(orig)
            self.assertIn("METER_OLD_LIMIT", p.vault.words, "kept in the vault")
            self.assertNotIn("METER_OLD_LIMIT", p.vault.data["active_words"])
            pt = PromptTranslator(p)
            pt._git_user_name = lambda: ""
            res = pt.to_twin("Is meter_level right? Check METER_OLD_LIMIT too.")
            self.assertIn("METER_OLD_LIMIT", res.text, "not translated any more")
            self.assertIn(p.vault.words["meter_level"], res.text, "a name still in use is translated")
            self.assertFalse(any("METER_OLD" in w.detail for w in res.warnings), res.warnings)
            self.assertNotIn("METER_OLD_LIMIT", pt.part_example.values())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
