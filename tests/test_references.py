"""Loose references in a request ("the rms calculation function" -> calculate_rms),
matched locally against the vault's real names. A synthetic signal project with made-up names."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DOPPELCODE_HOME", str(Path(tempfile.mkdtemp(prefix="doppel_home_")).resolve()))

from doppelcode import cli  # noqa: E402
from doppelcode.project import Project  # noqa: E402
from doppelcode.prompt import PromptTranslator  # noqa: E402
from doppelcode.references import name_words, suggest  # noqa: E402

NAMES = {"calculate_rms": "fn_0007", "kestrel_detect": "fn_0009", "rms_window": "v_0004", "detect_peaks": "fn_0011",
         "init_filter": "fn_0001", "filter_state": "v_0002", "apply_filter": "fn_0003", "sample_rate_hz": "v_0010"}
KINDS = {k: ("func" if v.startswith("fn") else "var") for k, v in NAMES.items()}

SIGNAL_C = """#include <math.h>

static double filter_state;

double calculate_rms(const double *x, int n)
{
    double s = 0;
    for (int i = 0; i < n; i++)
        s += x[i] * x[i];
    return sqrt(s / n);
}

int kestrel_detect(const double *x, int n, double freq)
{
    return calculate_rms(x, n) > freq;
}

void init_filter(void)
{
    filter_state = 0;
}

void apply_filter(double *x, int n)
{
    for (int i = 0; i < n; i++)
        filter_state = x[i] = 0.5 * (x[i] + filter_state);
}
"""


class Matching(unittest.TestCase):
    def test_name_words(self):
        self.assertEqual(name_words("calculate_rms"), ["calculate", "rms"])
        self.assertEqual(name_words("KestrelDetect"), ["kestrel", "detect"])
        self.assertEqual(name_words("crc32_update"), ["crc", "32", "update"])

    def test_rms_calculation_picks_calculate_rms(self):
        c, clear = suggest("pls optimize rms calculation function", NAMES, KINDS)
        self.assertTrue(clear)
        self.assertEqual([x.name for x in c], ["calculate_rms"])
        self.assertEqual((c[0].twin, c[0].matched, c[0].exact), ("fn_0007", 2, 1))

    def test_kestrel_detection_picks_kestrel_detect(self):
        c, clear = suggest("the kestrel detection function", NAMES, KINDS)
        self.assertTrue(clear)
        self.assertEqual([x.name for x in c], ["kestrel_detect"])

    def test_ambiguous_gives_a_list(self):
        c, clear = suggest("fix the filter function", NAMES, KINDS)
        self.assertFalse(clear)
        self.assertEqual(sorted(x.name for x in c), ["apply_filter", "filter_state", "init_filter"])
        self.assertEqual(c[0].kind, "func", "functions first on a tie")

    def test_no_match_adds_nothing(self):
        self.assertEqual(suggest("make it faster please", NAMES, KINDS), ([], False))

    def test_a_name_written_as_it_is_is_no_candidate(self):
        self.assertEqual(suggest("explain calculate_rms", NAMES, KINDS), ([], False))

    def test_a_plain_word_that_is_also_a_name_still_counts(self):
        names = {"block": "v_1", "encrypt_block": "fn_2", "encrypt_ok": "v_3", "cbc_encrypt": "fn_4"}
        c, clear = suggest("speed up the encrypt block function", names)
        self.assertTrue(clear)
        self.assertEqual(c[0].name, "encrypt_block")

    def test_exact_words_rank_over_partial(self):
        names = {"detect_peaks": "fn_1", "peak_detection": "fn_2"}
        c, clear = suggest("the peak detection code", names)
        self.assertTrue(clear)
        self.assertEqual(c[0].name, "peak_detection")


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_refs_")).resolve()      # 8.3 short names (procedure 4.1)
        self.proj = self.tmp / "meter"
        (self.proj / "src").mkdir(parents=True)
        (self.proj / "src" / "signal.c").write_text(SIGNAL_C, encoding="utf-8")
        Project(self.proj, self.tmp / "tw").export()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_translate_suggests_with_the_definition_line(self):
        pt = PromptTranslator(Project(self.proj))
        tr = pt.to_twin("pls optimize rms calculation function")
        self.assertTrue(tr.clear)
        self.assertEqual(len(tr.suggestions), 1)
        c = tr.suggestions[0]
        self.assertEqual((c.name, c.file, c.line), ("calculate_rms", "src/signal.c", 5))
        self.assertEqual(c.twin, Project(self.proj).vault.words["calculate_rms"])
        self.assertNotIn("calculate_rms", tr.text, "nothing is added to the text by itself")

    def test_chat_tab_feedback_c1_the_two_requests(self):
        """Exactly the two requests that showed no suggestion in the chat tab (the
        installed DoppelCode there had no suggestions at all). English, and Hebrew with a Latin word in capitals."""
        pt = PromptTranslator(Project(self.proj))
        for text in ("explain the rms calculation function",
                     "תסביר לי על פונקציית "
                     "חישוב RMS בקוד"):
            with self.subTest(text=text):
                tr = pt.to_twin(text)
                self.assertTrue(tr.clear)
                self.assertEqual([c.name for c in tr.suggestions], ["calculate_rms"])
        self.assertEqual(pt.to_twin("the weather is nice today").suggestions, [], "no match adds nothing")

    def test_json_output(self):
        out = io.BytesIO()
        stdin = io.TextIOWrapper(io.BytesIO("the kestrel detection function".encode("utf-8")), encoding="utf-8")

        class Out:
            buffer = out

        old_in, old_out = sys.stdin, sys.stdout
        sys.stdin, sys.stdout = stdin, Out()          # translate reads stdin and writes bytes to stdout.buffer
        try:
            with contextlib.suppress(SystemExit):
                cli.main(["translate", str(self.proj), "--to-twin", "--json"])
        finally:
            sys.stdin, sys.stdout = old_in, old_out
        data = json.loads(out.getvalue().decode("ascii"))
        self.assertTrue(data["clear"])
        self.assertEqual([(s["name"], s["file"], s["line"]) for s in data["suggestions"]],
                         [("kestrel_detect", "src/signal.c", 13)])


if __name__ == "__main__":
    unittest.main()
