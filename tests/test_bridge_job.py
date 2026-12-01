import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


@unittest.skipUnless(importlib.util.find_spec("pyslang"), "AMS Canvas extra is not installed")
class BridgeJobTests(unittest.TestCase):
    def test_view_rejects_live_source(self):
        from ams_bridge.canvas.bridge_job import frozen_view

        with tempfile.TemporaryDirectory() as temp:
            prepared = Path(temp).resolve()
            args = SimpleNamespace(view=prepared / "view.json")
            manifest = {"files": [{"path": "rtl/top.sv"}]}
            args.view.write_text(json.dumps({"top": "top", "files": ["rtl/top.sv"]}), encoding="utf-8")
            paths, _ = frozen_view(args, manifest, prepared)
            self.assertEqual(paths, {prepared / "inputs" / "rtl" / "top.sv"})
            args.view.write_text(json.dumps({"top": "top", "files": ["../top.sv"]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "outside the frozen input manifest"):
                frozen_view(args, manifest, prepared)

    def test_fingerprint_mismatch_stops_before_waveform_read(self):
        from ams_bridge.canvas import bridge_job

        with (patch.object(bridge_job, "load_job", return_value=(
                  {"input_fingerprint": "job"}, {"prepared_directory": "."}, Path("."))),
              patch.object(bridge_job, "verify_prepared", return_value={"fingerprint": "different"}),
              patch.object(bridge_job, "read_job_waves") as read):
            with self.assertRaisesRegex(ValueError, "frozen inputs do not belong"):
                bridge_job.write_report(SimpleNamespace(job="test"))
            read.assert_not_called()

    def test_saved_empty_and_read_failed_are_retained_without_curves(self):
        from ams_bridge.canvas import bridge_job

        source = {"id": "digital", "artifact": "a.vcd", "analysis": "tran", "format": "vcd",
                  "signals": ["tb.saved", "tb.empty", "tb.requested"]}
        request = {"prepared": {"case": {"waveforms": [source]}}}
        query = {"artifact": "a.vcd", "analysis": "tran", "format": "auto",
                 "operation": "read", "signals": ["tb.requested"]}
        with (patch.object(bridge_job, "waveforms", side_effect=[
                  bridge_job.BridgeError("could not read", "budget_exceeded"),
                  {"signals": [{"name": "tb.saved", "point_count": 12},
                               {"name": "tb.empty", "point_count": 0}]}]) as read,
              patch.object(bridge_job, "archive_status", return_value="success")):
            curves, status, errors, coverage = bridge_job.read_job_waves({}, request, Path("."), query)
        self.assertEqual(curves, [])
        self.assertIn("Simulation: success", status)
        self.assertIn("Waveforms: failed", status)
        self.assertIn("No waveform samples loaded", status)
        self.assertIn("budget_exceeded: could not read", errors)
        self.assertEqual(coverage, {"saved": ["tb.empty", "tb.saved"], "empty": ["tb.empty"],
                                    "failed": ["tb.requested"], "complete": True})
        self.assertEqual(read.call_args.args[1],
                         {"artifact": "a.vcd", "analysis": "tran", "format": "vcd", "operation": "signals"})
