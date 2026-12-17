import json
import tempfile
import unittest
from pathlib import Path

from polymath_gen.integrations.singulyar_eir import inspect_run_artifacts


class InspectRunArtifactsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.run_dir = self.root / "run-001"
        self.run_dir.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def write_report(self, outputs):
        for output in outputs:
            path = self.run_dir / output
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"artifact")
        report = {"outputs": [str(self.run_dir / name) for name in outputs]}
        (self.run_dir / "state.json").write_text(
            json.dumps(report), encoding="utf-8"
        )

    def test_image_is_confirmed_only_when_file_exists(self):
        self.write_report(["shot1_r1.png"])
        status, value, count = inspect_run_artifacts(str(self.root), "image")
        self.assertEqual((status, value["status"], count), ("PRESENT", "complete", 1))

    def test_video_requires_video_deliverable(self):
        self.write_report(["shot1_r1.png"])
        status, value, count = inspect_run_artifacts(str(self.root), "video")
        self.assertEqual(status, "PRESENT")
        self.assertEqual(value["status"], "partial")
        self.assertEqual(count, 1)

    def test_storyboard_requires_compiled_video(self):
        self.write_report(["shot1_r1.png", "shot2_r1.png"])
        status, value, _ = inspect_run_artifacts(str(self.root), "storyboard")
        self.assertEqual(value["status"], "partial")

    def test_storyboard_confirms_with_video_and_frames(self):
        self.write_report(["shot1_r1.png", "storyboard.mp4"])
        status, value, _ = inspect_run_artifacts(str(self.root), "storyboard")
        self.assertEqual((status, value["status"]), ("PRESENT", "complete"))

    def test_media_without_state_is_unknown_not_absent(self):
        (self.run_dir / "shot1_r1.png").write_bytes(b"partial")
        status, value, count = inspect_run_artifacts(str(self.root), "image")
        self.assertEqual((status, value, count), ("UNAVAILABLE", None, 0))

    def test_empty_root_is_absent(self):
        status, value, count = inspect_run_artifacts(str(self.root / "missing"), "image")
        self.assertEqual((status, value, count), ("ABSENT", None, 0))

    def test_corrupt_state_is_unknown(self):
        (self.run_dir / "state.json").write_text("{", encoding="utf-8")
        status, value, count = inspect_run_artifacts(str(self.root), "image")
        self.assertEqual((status, value, count), ("UNAVAILABLE", None, 0))


if __name__ == "__main__":
    unittest.main()
