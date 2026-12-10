"""Tests for bin/setup.py dependency handling. No network access."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent


def load_setup_module():
    spec = importlib.util.spec_from_file_location(
        "connector_setup", REPO_DIR / "bin" / "setup.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RequirementsTests(unittest.TestCase):
    def test_requirements_lists_websockets(self):
        text = (REPO_DIR / "requirements.txt").read_text(encoding="utf-8")
        lines = [
            line.strip()
            for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertTrue(any(line.startswith("websockets") for line in lines))

    def test_dependency_install_command_targets_pylibs(self):
        setup = load_setup_module()
        command = setup.dependency_install_command()
        self.assertIn("-m pip install", command)
        self.assertIn(str(REPO_DIR / "pylibs"), command)
        self.assertIn(str(REPO_DIR / "requirements.txt"), command)

    def test_websockets_available_returns_bool(self):
        setup = load_setup_module()
        self.assertIsInstance(setup.websockets_available(), bool)


if __name__ == "__main__":
    unittest.main()
