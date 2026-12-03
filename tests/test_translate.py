"""DoppelCode 0.7.0b6 (severities and the twin marker 0.7.0b7): doppel translate - a request to the AI in real names to the twin's names (with a leak
check), and the AI's reply back to the real names."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# export through the CLI keeps a config backup in the per-user folder: a temporary one in tests
os.environ.setdefault("DOPPELCODE_HOME", __import__("tempfile").mkdtemp(prefix="doppel_home_"))

from doppelcode import cli  # noqa: E402
from doppelcode.project import Project  # noqa: E402
from doppelcode.prompt import PromptTranslator, looks_like_identifier  # noqa: E402

SAMPLES = ROOT / "samples"
# a copy of the AudioSequence pilot project (C), for the end-to-end check; skipped when not set
AUDIO_C = Path(os.environ.get("DOPPEL_AUDIO_C_SAMPLE") or "-")

RATE_C = """#define SAMPLE_RATE_HZ 48000
static int sample_rate;
static int rate;
static int sample_rate_hz;

int set_rate(int r)
{
    rate = r;
    sample_rate = r * 2;
    sample_rate_hz = SAMPLE_RATE_HZ;
    return rate + sample_rate + sample_rate_hz;
}
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_translate_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def project(self, files: dict[str, str] | Path, config: dict | None = None) -> Project:
        orig = self.tmp / "p"
        if isinstance(files, Path):
            shutil.copytree(files, orig, ignore=shutil.ignore_patterns(".doppel", ".cobf", "build"))
        else:
            for rel, text in files.items():
                (orig / rel).parent.mkdir(parents=True, exist_ok=True)
                (orig / rel).write_text(text, encoding="utf-8")
        (orig / ".doppel").mkdir(exist_ok=True)
        if config:
            (orig / ".doppel" / "config.json").write_text(json.dumps(config), encoding="utf-8")
        Project(orig, self.tmp / "twin").export()
        return Project(orig)

    def translator(self, project: Project) -> PromptTranslator:
        pt = PromptTranslator(project)
        pt._git_user_name = lambda: ""          # the machine's git user.name: tested on its own below
        return pt

    @staticmethod
    def kinds(res) -> list[str]:
        return [w.kind for w in res.warnings]


class SampleTests(Base):
    """Both directions on the sample projects."""

    def test_c_sample_both_ways(self):
        p = self.project(SAMPLES / "aes_project")
        words = p.vault.words
        pt = self.translator(p)
        text = "Why does falcon_cbc_decrypt return FALCON_ERR_PADDING? See `FalconAesContext` and falcon_aes_init."
        res = pt.to_twin(text)
        for real in ("falcon_cbc_decrypt", "FALCON_ERR_PADDING", "FalconAesContext", "falcon_aes_init"):
            self.assertNotIn(real, res.text)
            self.assertIn(words[real], res.text)
        self.assertEqual(res.warnings, [])
        self.assertEqual({(r["from"], r["to"]) for r in res.to_json()["replacements"]},
                         {(w, words[w]) for w in ("falcon_cbc_decrypt", "FALCON_ERR_PADDING", "FalconAesContext",
                                                  "falcon_aes_init")})
        self.assertEqual(pt.to_original(res.text).text, text)

    def test_python_sample_both_ways(self):
        p = self.project(SAMPLES / "python_project")
        pt = self.translator(p)
        names = [w for w, k in p.vault.data["kinds"].items() if k == "func" and "_" in w][:3]
        self.assertTrue(names)
        text = "Refactor " + ", ".join(f"`{n}`" for n in names) + " please."
        res = pt.to_twin(text)
        for n in names:
            self.assertNotIn(n, res.text)
        self.assertEqual(pt.to_original(res.text).text, text)


class RuleTests(Base):
    def setUp(self):
        super().setUp()
        self.p = self.project({"src/audio_rate.c": RATE_C})
        self.w = self.p.vault.words
        self.pt = self.translator(self.p)

    def test_longest_match_first(self):
        res = self.pt.to_twin("Use sample_rate_hz, not sample_rate, and SAMPLE_RATE_HZ.")
        self.assertEqual(res.text, f"Use {self.w['sample_rate_hz']}, not {self.w['sample_rate']}, and "
                                   f"{self.w['SAMPLE_RATE_HZ']}.")

    def test_word_boundaries(self):
        # 'rate' inside 'sample_rate' is not the name 'rate'; 'rate' alone in code is
        res = self.pt.to_twin("`rate` and `sample_rate` and my_sample_rate_x")
        self.assertEqual(res.text.split(" and ")[:2], [f"`{self.w['rate']}`", f"`{self.w['sample_rate']}`"])
        self.assertIn("my_sample_rate_x", res.text)
        self.assertNotIn(self.w["rate"], res.text.split(" and ")[1])
        self.assertIn("unknown_identifier", self.kinds(res))

    def test_case_sensitive(self):
        res = self.pt.to_twin("Set_Rate and SET_RATE are not set_rate().")
        self.assertIn("Set_Rate and SET_RATE", res.text)
        self.assertIn(f"{self.w['set_rate']}()", res.text)

    def test_plain_word_names_only_in_code(self):
        res = self.pt.to_twin("The rate is wrong. Look at rate(1), x.rate, p->rate and ```\nrate = 2;\n```")
        self.assertTrue(res.text.startswith("The rate is wrong."))
        r = self.w["rate"]
        self.assertIn(f"{r}(1), x.{r}, p->{r} and ```\n{r} = 2;\n```", res.text)

    def test_file_paths_both_separators(self):
        stem = self.w["audio_rate"]
        res = self.pt.to_twin("Edit src/audio_rate.c and src\\audio_rate.c and ./src/audio_rate.c, or audio_rate.c.")
        self.assertEqual(res.text, f"Edit src/{stem}.c and src\\{stem}.c and ./src/{stem}.c, or {stem}.c.")
        self.assertEqual(res.warnings, [])
        back = self.pt.to_original(res.text)
        self.assertEqual(back.text, "Edit src/audio_rate.c and src\\audio_rate.c and ./src/audio_rate.c, "
                                    "or audio_rate.c.")

    def test_reply_names_back_new_names_kept(self):
        r = self.w["set_rate"]
        back = self.pt.to_original(f"I changed `{r}` and added {r}_checked and fn_9999.")
        self.assertEqual(back.text, "I changed `set_rate` and added set_rate_checked and fn_9999.")
        self.assertEqual(self.kinds(back), ["unknown_twin_name"])
        self.assertEqual(back.warnings[0].text, "fn_9999")

    def test_writes_nothing(self):
        def snapshot():
            return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(self.tmp.rglob("*"))
                    if p.is_file()}
        before = snapshot()
        with redirect_stderr(io.StringIO()), mock.patch("sys.stdout", new=io.TextIOWrapper(io.BytesIO())):
            cli.main(["translate", str(self.p.root), "--to-twin", "--text", "set_rate and C:\\x\\y.c"])
            cli.main(["translate", str(self.p.root), "--to-original", "--text", self.w["set_rate"]])
        self.assertEqual(snapshot(), before)


class WithheldTests(Base):
    def test_withheld_function_becomes_its_b_id(self):
        key = "src/falcon_aes.c::falcon_encrypt_block"
        p = self.project(SAMPLES / "aes_project", {"core_functions": [key], "withheld_purpose": {
            key: "Encrypts one block with the expanded round keys"}})
        pt = self.translator(p)
        bid = p.vault.data["withheld_ids"][key]
        res = pt.to_twin("Speed up falcon_encrypt_block, keep `falcon_encrypt_block(&ctx, block)` working.")
        self.assertEqual(res.text.count(bid), 2)
        self.assertNotIn("falcon_encrypt_block", res.text)
        self.assertNotIn("round keys", res.text)
        body = p.vault.data["withheld"][bid]["body"]
        self.assertNotIn(body.strip()[:20], res.text)
        self.assertEqual(pt.to_original(res.text).text,
                         "Speed up falcon_encrypt_block, keep `falcon_encrypt_block(&ctx, block)` working.")


class WarningTests(Base):
    def setUp(self):
        super().setUp()
        self.p = self.project(SAMPLES / "aes_project", {
            "secret_values": ["0x1b"], "sensitive_terms": ["Project Kestrel"], "strings": "scrub"})
        self.pt = self.translator(self.p)

    def one(self, text: str, kind: str):
        res = self.pt.to_twin(text)
        hits = [w for w in res.warnings if w.kind == kind]
        self.assertEqual(len(hits), 1, (text, res.warnings))
        return hits[0]

    def test_sensitive_term(self):
        w = self.one("This is for project kestrel.", "sensitive_term")
        self.assertEqual((w.text, w.line, w.column), ("project kestrel", 1, 13))

    def test_os_user_name(self):
        with mock.patch("getpass.getuser", return_value="jdoe42"):
            w = self.one("Built by jdoe42 yesterday.", "sensitive_term")
        self.assertEqual(w.text, "jdoe42")

    def test_git_user_name(self):
        self.pt._git_user_name = lambda: "Jane Q Doe"
        res = self.pt.to_twin("Ask Jane Q Doe, or Doe.")
        self.assertEqual([w.text for w in res.warnings if w.kind == "sensitive_term"], ["Jane Q Doe", "Jane", "Doe",
                                                                                        "Doe"])

    def test_secret_value(self):
        res = self.pt.to_twin("Is 0x1b right, or 27, or 28?")
        self.assertEqual([w.text for w in res.warnings if w.kind == "secret_value"], ["0x1b", "27"])

    def test_name_part(self):
        res = self.pt.to_twin("The Falcon code fails.")
        self.assertEqual([(w.kind, w.text) for w in res.warnings], [("name_part", "Falcon")])
        res = self.pt.to_twin("Check the encrypt block step.")
        self.assertEqual([(w.kind, w.text) for w in res.warnings], [("name_part", "encrypt block")])

    def test_common_english_name_part_is_information(self):
        res = self.pt.to_twin("Is the round count right for Falcon?")
        self.assertEqual([(w.kind, w.text, w.severity) for w in res.warnings],
                         [("name_part", "round", "info"), ("name_part", "Falcon", "warning")])
        self.assertEqual([w.text for w in res.leaks], ["Falcon"])
        self.assertIn("common English word", res.warnings[0].detail)
        # 0.7.0b10: a phrase of common / technical words only is information; with a word like 'falcon' a warning
        self.assertEqual([w.severity for w in self.pt.to_twin("Check the encrypt block step.").warnings],
                         ["info"])
        res = self.pt.to_twin("Check the falcon encrypt step.")
        self.assertEqual([(w.text, w.severity) for w in res.warnings], [("falcon encrypt", "warning")])

    def test_unknown_identifier(self):
        w = self.one("Call falcon_rekey_all() after reset.", "unknown_identifier")
        self.assertEqual(w.text, "falcon_rekey_all")
        self.assertIn("falcon", w.detail)
        self.assertEqual(self.pt.to_twin("printf and uint8_t and memcpy are fine.").warnings, [])

    def test_real_file_path(self):
        (self.p.root / "build").mkdir(exist_ok=True)
        (self.p.root / "build" / "notes.c").write_text("x", encoding="utf-8")
        res = self.pt.to_twin("Compare C:\\work\\aes\\src\\main.c and build/notes.c, and src/main.c.")
        self.assertEqual([(w.kind, w.text) for w in res.warnings],
                         [("real_path", "C:\\work\\aes\\src\\main.c"), ("real_path", "build/notes.c")])

    def test_round_trip_without_warnings(self):
        text = ("In `falcon_cbc_encrypt` the padding of FALCON_BLOCK_SIZE is wrong:\n\n```c\n"
                "FalconStatus s = falcon_cbc_encrypt(&ctx, plain, plain_len, cipher, cipher_cap, &cipher_len);\n"
                "```\nSee include/falcon_aes.h and src\\falcon_aes.c.\n")
        res = self.pt.to_twin(text)
        self.assertEqual(res.warnings, [])
        self.assertNotIn("falcon", res.text.lower())
        self.assertEqual(self.pt.to_original(res.text).text, text)

    def test_reply_secret_alias_shows_the_value(self):
        alias = next(iter(self.p.vault.data["secrets"]))
        self.assertEqual(self.pt.to_original(f"{alias} is used twice.").text, "0x1b is used twice.")


class CliTests(Base):
    def run_cli(self, *args: str, stdin: str = "") -> tuple[int, str, str]:
        out, err = io.BytesIO(), io.StringIO()
        fake_in = io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8")), encoding="utf-8")
        fake_out = io.TextIOWrapper(out, encoding="utf-8")
        with mock.patch("sys.stdin", new=fake_in), mock.patch("sys.stdout", new=fake_out), redirect_stderr(err), \
                mock.patch("doppelcode.prompt.PromptTranslator._git_user_name", return_value=""):
            code = cli.main(list(args))
        fake_out.flush()
        return code, out.getvalue().decode("utf-8"), err.getvalue()

    def test_exit_codes_and_json(self):
        p = self.project({"src/audio_rate.c": RATE_C})
        w = p.vault.words
        code, out, _ = self.run_cli("translate", str(p.root), "--to-twin", "--text", "fix set_rate")
        self.assertEqual((code, out), (0, f"fix {w['set_rate']}\n"))
        code, out, err = self.run_cli("translate", str(p.root), "--to-twin", "--json", stdin="fix set_rate_all\n")
        data = json.loads(out)
        self.assertEqual(code, 3)
        self.assertEqual(data["text"], "fix set_rate_all\n")
        self.assertEqual(data["warnings"][0]["kind"], "unknown_identifier")
        self.assertEqual((data["warnings"][0]["line"], data["warnings"][0]["column"],
                          data["warnings"][0]["position"]), (1, 5, 4))
        f = self.tmp / "reply.txt"
        f.write_text(f"{w['set_rate']} works", encoding="utf-8")
        code, out, _ = self.run_cli("translate", str(p.root), "--to-original", "--file", str(f), "--json")
        self.assertEqual((code, json.loads(out)["text"]), (0, "set_rate works"))
        self.assertEqual(json.loads(out)["replacements"], [{"from": w["set_rate"], "to": "set_rate", "count": 1}])
        (self.tmp / "empty").mkdir()
        code, _, err = self.run_cli("translate", str(self.tmp / "empty"), "--to-twin", "--text", "x")
        self.assertEqual(code, 2)
        self.assertIn("export", err)

    def test_information_alone_exits_0(self):
        p = self.project(SAMPLES / "aes_project")
        code, out, _ = self.run_cli("translate", str(p.root), "--to-twin", "--json", "--text", "Is the round right?")
        self.assertEqual(code, 0)
        self.assertEqual([(w["kind"], w["severity"]) for w in json.loads(out)["warnings"]], [("name_part", "info")])
        code, _, err = self.run_cli("translate", str(p.root), "--to-twin", "--text", "Is the round right?")
        self.assertEqual(code, 0)
        self.assertTrue(err.startswith("info: line 1, column 8: name part: 'round'"), err)
        code, _, err = self.run_cli("translate", str(p.root), "--to-twin", "--text", "The Falcon round.")
        self.assertEqual(code, 3)
        self.assertIn("warning: line 1, column 5: name part: 'Falcon'", err)

    def test_non_ascii_text(self):
        p = self.project({"src/audio_rate.c": RATE_C})
        code, out, _ = self.run_cli("translate", str(p.root), "--to-twin", "--json", stdin="שלום set_rate 25 °C\n")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["text"], f"שלום {p.vault.words['set_rate']} 25 °C\n")


class StreamTests(Base):
    """translate --to-original --stream: the filter the VS Code extension puts behind a running agent."""

    run_cli = CliTests.run_cli

    def setUp(self):
        super().setUp()
        self.p = self.project({"src/audio_rate.c": RATE_C})
        self.w = self.p.vault.words

    def stream(self, text: str) -> tuple[int, str, str]:
        return self.run_cli("translate", str(self.p.root), "--to-original", "--stream", stdin=text)

    def test_lines_and_line_ends(self):
        w = self.w
        text = (f"call {w['set_rate']}\r\n"                      # CRLF kept
                f"{w['sample_rate']} = 1;\n"
                f"\n"
                f"ends with {w['rate']}")                          # a placeholder at the end, no line end
        code, out, err = self.stream(text)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "call set_rate\r\nsample_rate = 1;\n\nends with rate")

    def test_placeholder_at_the_end_of_a_line(self):
        code, out, _ = self.stream(f"x {self.w['set_rate']}\ny {self.w['rate']}\n")
        self.assertEqual((code, out), (0, "x set_rate\ny rate\n"))

    def test_word_boundaries_like_the_normal_translate(self):
        # v_0006 next to v_00061: an alias followed by a digit is another (unknown) name, not the alias plus "1"
        a = self.w["rate"]
        self.assertTrue(a.startswith("v_"), a)
        self.assertNotIn(a + "1", self.w.values())
        line = f"{a} next to {a}1, x{a} and ({a})\n"
        code, out, _ = self.stream(line)
        self.assertEqual(code, 0)
        self.assertEqual(out, f"rate next to {a}1, x{a} and (rate)\n")
        line += f"{a}_x {self.w['set_rate']}.{a}\n"
        self.assertEqual(self.stream(line)[1], PromptTranslator(self.p).to_original(line).text)

    def test_utf8_bom_and_bad_bytes(self):
        out, err = io.BytesIO(), io.StringIO()
        raw = b"\xef\xbb\xbf\xd7\xa9\xd7\x9c " + self.w["set_rate"].encode() + b" \xff\n"
        fake_in = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8")
        fake_out = io.TextIOWrapper(out, encoding="utf-8")
        with mock.patch("sys.stdin", new=fake_in), mock.patch("sys.stdout", new=fake_out), redirect_stderr(err):
            code = cli.main(["translate", str(self.p.root), "--to-original", "--stream"])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().decode("utf-8"), "של set_rate �\n")

    def test_empty_input_exits_0(self):
        self.assertEqual(self.stream(""), (0, "", ""))

    def test_only_with_to_original_and_stdin(self):
        for extra in (["--to-twin"], ["--to-original", "--text", "x"], ["--to-original", "--json"]):
            code, _, err = self.run_cli("translate", str(self.p.root), *extra, "--stream")
            self.assertEqual(code, 2, extra)
            self.assertIn("--stream", err)

    def test_real_process_flushes_every_line(self):
        """A separate process with pipes, as the extension runs it: each line comes back before stdin ends."""
        import subprocess
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="cp1252")   # a non-UTF-8 console default
        proc = subprocess.Popen([sys.executable, "-m", "doppelcode", "translate", str(self.p.root), "--to-original",
                                 "--stream"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=env)
        try:
            for alias, real in ((self.w["set_rate"], "set_rate"), (self.w["rate"], "rate")):
                proc.stdin.write(f"°C {alias}\n".encode("utf-8"))
                proc.stdin.flush()
                self.assertEqual(proc.stdout.readline().decode("utf-8"), f"°C {real}\n")
            proc.stdin.write(self.w["sample_rate"].encode())       # last line without a line end, then EOF
            proc.stdin.close()
            self.assertEqual(proc.stdout.read().decode("utf-8"), "sample_rate")
            self.assertEqual(proc.wait(timeout=30), 0)
            self.assertEqual(proc.stderr.read(), b"")
        finally:
            if proc.poll() is None:
                proc.kill()
            for f in (proc.stdout, proc.stderr):
                f.close()


class TwinMarkerTests(Base):
    def test_export_writes_the_marker_and_import_ignores_it(self):
        from doppelcode.project import TWIN_MARKER
        p = self.project({"src/audio_rate.c": RATE_C})
        marker = self.tmp / "twin" / TWIN_MARKER
        data = json.loads(marker.read_text(encoding="utf-8"))
        self.assertEqual((data["doppelcode"], data["format"]), ("twin", 1))
        for real in ("audio_rate", "set_rate", str(self.tmp), "p"):
            self.assertNotIn(f'"{real}', marker.read_text(encoding="utf-8"))
        marker.write_text("edited", encoding="utf-8")
        rep = p.import_changes(dry_run=True)
        self.assertEqual((rep.changed, rep.new, rep.blocked, rep.review), ([], [], [], []))
        p.export(force=True)
        self.assertEqual(json.loads(marker.read_text(encoding="utf-8"))["doppelcode"], "twin")

    def test_a_marker_in_the_project_is_not_copied(self):
        from doppelcode.project import TWIN_MARKER
        self.project({"src/audio_rate.c": RATE_C, TWIN_MARKER: "{}"})
        self.assertEqual(json.loads((self.tmp / "twin" / TWIN_MARKER).read_text(encoding="utf-8"))["doppelcode"],
                         "twin")


class ShapeTests(unittest.TestCase):
    def test_identifier_shapes(self):
        for yes in ("sample_rate", "MAX_SIZE", "readFile", "ReadFileArr", "_x_y"):
            self.assertTrue(looks_like_identifier(yes), yes)
        for no in ("rate", "Falcon", "AES", "ok", "e.g", "iPhone"[:0] or "x"):
            self.assertFalse(looks_like_identifier(no), no)


@unittest.skipUnless(AUDIO_C.is_dir(), "set DOPPEL_AUDIO_C_SAMPLE to the AudioSequence (C) folder")
class AudioSequenceEndToEnd(Base):
    def test_request_and_reply(self):
        p = self.project(AUDIO_C)
        pt = self.translator(p)
        w = p.vault.words
        res = pt.to_twin("Fix the check of MAX_STRING_SIZE in main")
        self.assertEqual(res.text, f"Fix the check of {w['MAX_STRING_SIZE']} in main")
        back = pt.to_original(f"The bug is in {w['ReadFile2Arr']}: fseek has its arguments swapped.")
        self.assertIn("ReadFile2Arr", back.text)


if __name__ == "__main__":
    unittest.main()
