"""C17 (4 Dec): the exposure report counts every function once (functions = sent + withheld + not exported yet), and
`secrets suggest --json` gives the candidates for the VS Code extension's checklist."""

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
os.environ.setdefault("DOPPELCODE_HOME", tempfile.mkdtemp(prefix="doppel_home_"))

from doppelcode import cli  # noqa: E402
from doppelcode.config import set_config_value  # noqa: E402
from doppelcode.project import Project  # noqa: E402

SRC = """static const int gain_table[8] = { 3, 1, 4, 1, 5, 9, 2, 6 };

int scale(int x)
{
    return x * gain_table[x & 7];
}

int offset(int x)
{
    return x + 0x5a;
}
"""


class ReportCounts(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_c17_")).resolve()      # 8.3 short names (procedure 4.1)
        self.proj = self.tmp / "meter"
        (self.proj / "src").mkdir(parents=True)
        (self.proj / "src" / "dsp.c").write_text(SRC, encoding="utf-8")
        self.twin = self.tmp / "tw"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rows(self):
        return {r["folder"]: r for r in Project(self.proj).exposure_report()}

    def test_sent_then_withheld_and_a_new_function_count_once(self):
        Project(self.proj, self.twin).export()
        self.assertEqual(self.rows()["src/"]["sent"], 2)
        # scale is withheld after it was sent; a function is added after the export
        set_config_value(self.proj, "core_functions", ["src/dsp.c::scale"])
        (self.proj / "src" / "dsp.c").write_text(SRC + "\nint added(void)\n{\n    return 1;\n}\n", encoding="utf-8")
        r = self.rows()["src/"]
        self.assertEqual((r["functions"], r["sent"], r["withheld"], r["not_exported"]), (3, 1, 1, 1))
        self.assertEqual(r["functions"], r["sent"] + r["withheld"] + r["not_exported"])
        self.assertEqual(r["withheld_sent_before"], 1)
        Project(self.proj).export()
        r = self.rows()["src/"]
        self.assertEqual((r["functions"], r["sent"], r["withheld"], r["not_exported"]), (3, 2, 1, 0))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["report", str(self.proj)])
        self.assertIn("1 withheld function(s) were sent by an earlier export", out.getvalue())
        self.assertNotIn("not exported yet", out.getvalue())

    def test_secrets_suggest_json(self):
        Project(self.proj, self.twin).export()
        buf = io.BytesIO()

        class Out:
            buffer = buf

        old = sys.stdout
        sys.stdout = Out()
        try:
            with contextlib.suppress(SystemExit):
                cli.main(["secrets", "suggest", str(self.proj), "--json"])
        finally:
            sys.stdout = old
        rows = json.loads(buf.getvalue().decode("ascii"))
        self.assertTrue(rows)
        self.assertEqual(set(rows[0]), {"file", "function", "line", "text", "rule", "symbol", "marked"})
        self.assertIn(("gain_table", "coefficient table"), {(r["symbol"], r["rule"]) for r in rows})
        self.assertTrue(all(r["file"] == "src/dsp.c" for r in rows))


if __name__ == "__main__":
    unittest.main()
