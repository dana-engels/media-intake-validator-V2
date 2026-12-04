import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from inspection import (
    InspectionTimedOut,
    InspectionToolUnavailable,
    UnsupportedVideo,
    inspect_video,
)


class InspectionTests(unittest.TestCase):
    def test_tool_failures_are_translated_to_inspection_errors(self):
        cases = (
            (subprocess.CalledProcessError(1, "ffprobe"), UnsupportedVideo),
            (FileNotFoundError("ffprobe"), InspectionToolUnavailable),
            (PermissionError("ffprobe"), InspectionToolUnavailable),
            (subprocess.TimeoutExpired("ffprobe", 5), InspectionTimedOut),
        )
        for tool_error, inspection_error in cases:
            with (
                self.subTest(error=type(tool_error).__name__),
                patch("inspection.subprocess.run", side_effect=tool_error),
                self.assertRaises(inspection_error),
            ):
                inspect_video(Path("video"))
