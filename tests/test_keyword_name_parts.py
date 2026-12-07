"""A language keyword is never a "name part" of real names in a translated request
(``return`` from ``return_value0``, ``while`` from ``while_count``). Each occurrence stays its own
warning (its position marks it); the extension shows each warning once."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from doppelcode.project import Project  # noqa: E402
from test_cli_fixes_b9 import translate_warnings  # noqa: E402

DSP_C = """int calculate_rms(const float *samples, int num_samples)
{
    int return_value0 = 0;
    int return_flags = 0;
    int while_count = 0;
    int while_limit = num_samples;
    for (int i = 0; i < while_limit; i++) { return_value0 += (int)samples[i]; while_count++; }
    return return_value0 + return_flags + while_count;
}

int sensor_scale(int sensor_raw, int sensor_gain)
{
    return sensor_raw * sensor_gain;
}
"""


class KeywordPartTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_p5_")).resolve()
        self.root = self.tmp / "p"
        (self.root / "src").mkdir(parents=True)
        (self.root / "src" / "dsp.c").write_text(DSP_C, encoding="utf-8")
        Project(self.root, self.tmp / "tw").export()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def parts(self, text: str) -> list[str]:
        return [w["text"] for w in translate_warnings(self.root, text) if w["kind"] == "name_part"]

    def test_keywords_are_never_name_parts(self):
        text = "Pls explain the above code. if needed change it to be much more optimized: what does the return " \
               "do, and why does the while loop stop?"
        self.assertEqual(self.parts(text), [])

    def test_a_real_name_part_is_still_reported(self):
        # 'sensor' is part of three real names and no keyword: still reported
        self.assertEqual(self.parts("Scale the sensor reading"), ["sensor"])


if __name__ == "__main__":
    unittest.main()
