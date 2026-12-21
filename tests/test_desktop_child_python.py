import sys
import unittest
from unittest.mock import patch

from liteharness.python_executable import child_python


class DesktopChildPythonTests(unittest.TestCase):
    def test_frozen_application_is_not_used_as_python(self):
        with patch.object(sys, "frozen", True, create=True), patch("shutil.which", return_value="C:/Python/python.exe"):
            self.assertEqual(child_python(), "C:/Python/python.exe")
        with patch.object(sys, "frozen", True, create=True), patch("shutil.which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "安装 Python"):
                child_python()

    def test_normal_python_remains_unchanged(self):
        with patch.object(sys, "frozen", False, create=True):
            self.assertEqual(child_python(), sys.executable)
