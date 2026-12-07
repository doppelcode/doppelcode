"""A project in a working set gets its own twin-name space.

Each project's vault used to number its names from 1, so two projects of a set had the same twin names (fn_0004 in
both) and a reply showed every name with every meaning. With ``export --name-space N`` (the editor extension passes
the project's number in the set) every name the vault makes carries the number: fn_2_0004, v_2_0033, T_2_0003, the
file and folder names, the comment and string ids, the hidden-function ids (B_2_0001) and the secret aliases. One twin
name then has one meaning across the set.

* The space is kept in the vault (not in the config, so an older DoppelCode still reads the project); export without
  the option keeps it; ``--name-space 0`` clears it.
* When it changes, export renames the vault's names keeping their numbers (fn_0004 -> fn_2_0004) and rewrites the
  twin; it says so once and records the change in the ledger with every old and new name. A twin with changes not
  imported is never renamed (export stops, as before).
* A project never in a set keeps today's names.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DOPPELCODE_HOME", str(Path(tempfile.mkdtemp(prefix="doppel_home_")).resolve()))

from doppelcode import cli  # noqa: E402
from doppelcode.project import DoppelError, Project  # noqa: E402

GAUGE_C = """#include "gauge.h"

/* Reads the gauge and scales it */
static int scale_level(int raw)
{
    return raw * 3;
}

int read_gauge(int channel)
{
    int level = scale_level(channel);
    return level + GAUGE_OFFSET;
}

int secret_mix(int v)
{
    return v ^ 0x5A;
}
"""

GAUGE_H = """#ifndef GAUGE_H
#define GAUGE_H
#define GAUGE_OFFSET 7
typedef struct { int span; } gauge_cfg;
int read_gauge(int channel);
#endif
"""

PUMP_C = """static int pump_bias(int x)
{
    return x - 1;
}

int pump_run(int speed)
{
    int rate = pump_bias(speed);
    return rate;
}
"""

GEN = re.compile(r"\b(?:fn|v|T|M|mod|w|cmt|B)_(?:\d{1,3}_)?\d{4}\b")


def run_cli(*args: str) -> tuple[int, str, str]:
    """As the extension runs it: stdout is a UTF-8 byte stream (translate writes to its buffer)."""
    raw, err = io.BytesIO(), io.StringIO()
    out = io.TextIOWrapper(raw, encoding="utf-8")
    with mock.patch("sys.stdout", new=out), contextlib.redirect_stderr(err), \
            mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value=""):
        try:
            code = cli.main(list(args))
        except SystemExit as e:                                  # argparse errors
            code = int(e.code or 0)
    out.flush()
    return code, raw.getvalue().decode("utf-8"), err.getvalue()


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_ns_")).resolve()
        self.gauge = self.make("gauge_unit", {"src/gauge.c": GAUGE_C, "src/gauge.h": GAUGE_H},
                               {"comments": "hide", "core_functions": ["src/gauge.c::secret_mix"]})
        self.pump = self.make("pump_unit", {"src/pump.c": PUMP_C}, {"comments": "hide"})
        self.set_dir = self.tmp / "set_ab12"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, name: str, files: dict[str, str], cfg: dict) -> Path:
        root = self.tmp / name
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        (root / ".doppel").mkdir()
        (root / ".doppel" / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        return root

    def export(self, root: Path, n: int | None, *extra: str, folder: Path | None = None) -> str:
        args = ["export", str(root), "--out", str(folder or self.out_dir(root, n))]
        if n is not None:
            args += ["--name-space", str(n)]
        code, out, err = run_cli(*args, *extra)
        self.assertEqual(code, 0, err + out)
        return out

    def out_dir(self, root: Path, n: int | None) -> Path:
        """A set member's folder (project_N); a project outside a set: its own folder."""
        return self.set_dir / f"project_{n}" if n else self.tmp / f"twin_{root.name}"

    def vault(self, root: Path) -> dict:
        return json.loads((root / ".doppel" / "vault.json").read_text(encoding="utf-8"))

    def twin_text(self, n: int) -> str:
        d = self.set_dir / f"project_{n}"
        return "\n".join(p.read_text(encoding="utf-8") for p in sorted(d.rglob("*.[ch]")))

    def set_file(self) -> Path:
        f = self.tmp / "set.json"
        f.write_text(json.dumps({"members": [{"n": 1, "root": str(self.gauge)}, {"n": 2, "root": str(self.pump)}]}),
                     encoding="utf-8")
        return f


class OverlappingNames(_Base):
    def test_without_name_spaces_the_vaults_overlap(self):
        """The fixture really has the problem: plain exports give both projects fn_0001."""
        self.export(self.gauge, None)
        self.export(self.pump, None)
        g, p = set(self.vault(self.gauge)["words"].values()), set(self.vault(self.pump)["words"].values())
        self.assertTrue(g & p, "the two vaults share twin names")

    def test_with_name_spaces_no_twin_name_is_in_both_vaults(self):
        self.export(self.gauge, 1)
        self.export(self.pump, 2)
        g, p = self.vault(self.gauge), self.vault(self.pump)
        self.assertFalse(set(g["words"].values()) & set(p["words"].values()))
        self.assertTrue(all(re.fullmatch(r"[A-Za-z]+_1_\d{4}", t) for t in g["words"].values()), g["words"])
        self.assertTrue(all(re.fullmatch(r"[A-Za-z]+_2_\d{4}", t) for t in p["words"].values()), p["words"])
        self.assertEqual(g["name_space"], 1)
        # every generated name in the twin carries its project's number: functions, variables, types, macros,
        # files, comments and the hidden function's id
        one = set(GEN.findall(self.twin_text(1)))
        self.assertTrue(one and all("_1_" in t for t in one), one)
        self.assertTrue(any(t.startswith("cmt_1_") for t in one), one)
        self.assertTrue(any(t.startswith("B_1_") for t in one), one)
        self.assertTrue(any(p_.name.startswith("mod_1_") for p_ in (self.set_dir / "project_1").rglob("*.c")))

    def test_a_reply_about_project_2_has_one_meaning_per_name(self):
        self.export(self.gauge, 1)
        self.export(self.pump, 2)
        twin = self.vault(self.pump)["words"]["pump_run"]
        code, out, err = run_cli("translate", "--set", str(self.set_file()), "--to-original", "--text",
                                 f"{twin} calls {self.vault(self.pump)['words']['pump_bias']} once.")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "pump_run calls pump_bias once.")
        self.assertNotIn("project_1", out)

    def test_a_request_needs_no_project_tags(self):
        self.export(self.gauge, 1)
        self.export(self.pump, 2)
        code, out, err = run_cli("translate", "--set", str(self.set_file()), "--to-twin", "--json", "--text",
                                 "Why does pump_run call pump_bias? And read_gauge?")
        self.assertEqual(code, 0, err)
        text = json.loads(out)["text"]
        self.assertNotIn("(project_", text, "a twin name of one vault only needs no tag")
        self.assertIn(self.vault(self.pump)["words"]["pump_run"], text)


class JoiningASet(_Base):
    def test_the_next_export_renames_keeping_the_numbers_and_says_so_once(self):
        self.export(self.gauge, None, folder=self.set_dir / "project_2")
        before = self.vault(self.gauge)
        out = self.export(self.gauge, 2)
        after = self.vault(self.gauge)
        for real, old in before["words"].items():
            self.assertEqual(after["words"][real], re.sub(r"^([A-Za-z]+_)(\d{4})$", r"\g<1>2_\2", old))
        self.assertIn("names:", out)
        notes = [ln for ln in out.splitlines() if "project number" in ln]
        self.assertEqual(len(notes), 1, out)
        self.assertIn("fn_2_", notes[0])
        self.assertNotIn("new in twin", out, "a renamed twin file is not a new file")
        # the twin holds only the new names; the old files are gone
        text = self.twin_text(2)
        self.assertFalse(re.search(r"\b(?:fn|v|mod|cmt|B)_\d{4}\b", text), text)
        self.assertFalse(list((self.set_dir / "project_2").rglob("mod_0*")))
        # a second export with the same space says nothing
        self.assertNotIn("project number", self.export(self.gauge, 2))
        # export without the option keeps the space
        out = run_cli("export", str(self.gauge))[1]
        self.assertEqual(self.vault(self.gauge)["name_space"], 2, out)

    def test_round_trip_and_import_work_in_the_new_names(self):
        self.export(self.gauge, None, folder=self.set_dir / "project_2")
        self.export(self.gauge, 2)
        rep = Project(self.gauge).check(compile_check=False)
        self.assertFalse(rep.roundtrip_failures)
        # an AI change in the twin, in the new names, comes back
        fn = self.vault(self.gauge)["words"]["scale_level"]
        twin_c = next(p for p in (self.set_dir / "project_2").rglob("*.c"))
        text = twin_c.read_text(encoding="utf-8")
        self.assertIn(fn, text)
        self.assertIn(" * 3;", text)                                 # raw is a twin name too (v_2_0001)
        twin_c.write_text(text.replace(" * 3;", " * 4;"), encoding="utf-8")
        code, out, err = run_cli("import", str(self.gauge))
        self.assertEqual(code, 0, err + out)
        src = (self.gauge / "src" / "gauge.c").read_text(encoding="utf-8")
        self.assertIn("raw * 4", src)
        self.assertIn("static int scale_level(int raw)", src)
        self.assertIn("return v ^ 0x5A;", src, "the hidden body is restored")
        self.assertIn("/* Reads the gauge and scales it */", src, "the hidden comment is restored")

    def test_an_earlier_conversation_in_the_old_names_still_reads_back(self):
        """The chat keeps its turns in twin names and translates them when it shows them: a turn from before the
        rename (plain names) still reads as real names, by one vault and in the set; a request never gets them."""
        self.export(self.gauge, None, folder=self.set_dir / "project_2")
        old = self.vault(self.gauge)
        old_fn, old_mod = old["words"]["scale_level"], old["dirs"].get("gauge") or old["words"]["gauge"]
        self.export(self.gauge, 2)
        said = f"{old_fn} in src/{old_mod}.c is fine."
        code, out, err = run_cli("translate", str(self.gauge), "--to-original", "--text", said)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "scale_level in src/gauge.c is fine.")
        self.export(self.pump, 1)
        code, out, err = run_cli("translate", "--set", str(self.set_file()), "--to-original", "--text", said)
        self.assertEqual(code, 0, err)
        self.assertIn("scale_level", out)
        code, out, err = run_cli("translate", str(self.gauge), "--to-twin", "--json", "--text", "Fix scale_level")
        self.assertIn(self.vault(self.gauge)["words"]["scale_level"], json.loads(out)["text"],
                      "a request gets the new name")
        self.assertNotIn(old_fn, json.loads(out)["text"])

    def test_a_twin_with_changes_not_imported_is_not_renamed(self):
        self.export(self.gauge, None)
        before = self.vault(self.gauge)["words"]
        twin_c = next(p for p in self.out_dir(self.gauge, None).rglob("*.c"))
        twin_c.write_text(twin_c.read_text(encoding="utf-8") + "\n/* new */\n", encoding="utf-8")
        code, out, err = run_cli("export", str(self.gauge), "--out", str(self.out_dir(self.gauge, None)),
                                 "--name-space", "2")
        self.assertNotEqual(code, 0)
        self.assertIn("not imported", err + out)
        self.assertEqual(self.vault(self.gauge)["words"], before, "the vault keeps its names")

    def test_leaving_the_set_goes_back_to_plain_names(self):
        self.export(self.gauge, None)
        plain = self.vault(self.gauge)["words"]
        self.export(self.gauge, 2)
        code, out, err = run_cli("export", str(self.gauge), "--out", str(self.set_dir / "project_2"),
                                 "--name-space", "0")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.vault(self.gauge)["words"], plain)
        self.assertIsNone(self.vault(self.gauge).get("name_space"))

    def test_the_ledger_keeps_both_names_and_the_exposure_is_unchanged(self):
        self.export(self.gauge, None, folder=self.set_dir / "project_2")       # the same folder: only the names change
        report_before = run_cli("report", str(self.gauge), "--by", "function")[1]
        self.export(self.gauge, 2)
        events = [json.loads(ln) for ln in (self.gauge / ".doppel" / "ledger.jsonl").read_text(
            encoding="utf-8").splitlines() if ln.strip()]
        names = [e for e in events if e.get("event") == "names"]
        self.assertEqual(len(names), 1, events)
        self.assertEqual(names[0]["from"], None)
        self.assertEqual(names[0]["to"], 2)
        old = self.vault(self.gauge)["words"]["read_gauge"].replace("_2_", "_")
        self.assertEqual(names[0]["renamed"][old], self.vault(self.gauge)["words"]["read_gauge"])
        self.assertEqual(sum(e.get("kind") == "body" for e in events if e.get("event") == "export"),
                         sum(e.get("kind") == "body" for e in events if e.get("event") == "export"
                             and e.get("session") == "s_0001"), "the rename made no body newly available")
        strip = lambda t: re.sub(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d(:\d\d)?Z?", "", t)  # noqa: E731
        self.assertEqual(strip(run_cli("report", str(self.gauge), "--by", "function")[1]), strip(report_before))

    def test_a_bad_space_is_refused(self):
        for bad in ("x", "-1", "1000", "2_"):
            code, out, err = run_cli("export", str(self.gauge), "--out", str(self.set_dir / "p"), "--name-space", bad)
            self.assertNotEqual(code, 0, bad)


class NeverInASet(_Base):
    def test_a_project_never_in_a_set_keeps_todays_names(self):
        self.export(self.gauge, None)
        self.export(self.gauge, None)
        words = self.vault(self.gauge)["words"]
        self.assertTrue(all(re.fullmatch(r"[A-Za-z]+_\d{4}", t) for t in words.values()), words)
        self.assertNotIn("name_space", {k for k, v in self.vault(self.gauge).items() if v is not None})


if __name__ == "__main__":
    unittest.main()
