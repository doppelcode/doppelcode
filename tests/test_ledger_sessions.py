"""Every export is recorded in the exposure ledger, also one that sends no new or changed body (the editor
extension's chat brings the twin up to date before every request): a function's last exposure is the last export that
had its body in the twin, not the last time its body changed."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from doppelcode import ledger  # noqa: E402
from doppelcode.project import Project  # noqa: E402

SRC = """float calculate_rms(const float* samples, int num_samples)
{
    float sum_squares = 0.0f;
    for (int i = 0; i < num_samples; i++) {
        sum_squares += samples[i] * samples[i];
    }
    return sum_squares / num_samples;
}

int peak_index(const float* samples, int num_samples)
{
    int best = 0;
    for (int i = 1; i < num_samples; i++) {
        if (samples[i] > samples[best]) best = i;
    }
    return best;
}
"""


class ExportSessions(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="doppel_sessions_")).resolve()
        self._home = os.environ.get("DOPPELCODE_HOME")
        os.environ["DOPPELCODE_HOME"] = str(self.tmp / "home")
        self.proj = self.tmp / "dsp"
        (self.proj / "src").mkdir(parents=True)
        (self.proj / "src" / "dsp.c").write_text(SRC, encoding="utf-8")
        (self.proj / ".doppel").mkdir()
        self.twin = self.tmp / "tw"
        self.cfg({})

    def tearDown(self):
        if self._home is None:
            os.environ.pop("DOPPELCODE_HOME", None)
        else:
            os.environ["DOPPELCODE_HOME"] = self._home
        shutil.rmtree(self.tmp, ignore_errors=True)

    def cfg(self, extra: dict) -> None:
        (self.proj / ".doppel" / "config.json").write_text(json.dumps(extra), encoding="utf-8")

    def export_at(self, stamp: str) -> None:
        with mock.patch.object(ledger, "now", return_value=stamp):
            Project(self.proj, self.twin).export()

    def last(self, fn: str) -> str:
        rows = {r["function"]: r for r in Project(self.proj).exposure_report(by="function")}
        return rows[fn]["last"]

    def test_an_export_without_new_bodies_is_recorded(self):
        self.export_at("2026-12-03T23:37:00Z")
        self.export_at("2026-12-04T09:10:00Z")               # nothing changed: the twin is brought up to date
        sessions = [e for e in ledger.read(self.proj / ".doppel") if e.get("kind") == "session"]
        self.assertEqual([e["time"] for e in sessions], ["2026-12-03T23:37:00Z", "2026-12-04T09:10:00Z"])
        self.assertEqual(self.last("calculate_rms"), "2026-12-04T09:10:00Z")

    def test_last_exposure_of_a_hidden_function_is_the_last_export_before_it_was_hidden(self):
        self.export_at("2026-12-03T23:37:00Z")
        self.export_at("2026-12-04T09:10:00Z")
        self.export_at("2026-12-04T11:45:00Z")
        self.cfg({"core_functions": ["src/dsp.c::calculate_rms"]})
        self.export_at("2026-12-04T14:00:00Z")               # this export withholds it: the twin has its stub
        self.export_at("2026-12-04T15:00:00Z")
        self.assertEqual(self.last("calculate_rms"), "2026-12-04T11:45:00Z")
        self.assertEqual(self.last("peak_index"), "2026-12-04T15:00:00Z", "still in the twin")
        # shown to the AI again: in the twin again from the next export
        self.cfg({})
        self.export_at("2026-12-04T16:00:00Z")
        self.assertEqual(self.last("calculate_rms"), "2026-12-04T16:00:00Z")

    def test_a_ledger_from_before_sessions_still_reports_the_body_time(self):
        self.export_at("2026-12-03T23:37:00Z")
        lf = self.proj / ".doppel" / ledger.LEDGER
        lines = [x for x in lf.read_text(encoding="utf-8").splitlines() if '"session"' not in x or '"kind": "body"' in x]
        lf.write_text("\n".join(x for x in lines if json.loads(x).get("kind") != "session") + "\n", encoding="utf-8")
        self.assertEqual(self.last("calculate_rms"), "2026-12-03T23:37:00Z")


if __name__ == "__main__":
    unittest.main()
