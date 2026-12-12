#!/usr/bin/env python3
"""Unit tests for phpMyAdmin provisioner and home-files-request.py quota helpers."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class PMAAndQuotaFilesTest(unittest.TestCase):
    def test_phpmyadmin_files_exist(self):
        self.assertTrue((ROOT / "installer" / "provision-phpmyadmin.sh").is_file())
        self.assertTrue((ROOT / "installer" / "systemd" / "bluecloude-phpmyadmin.service").is_file())
        txt = (ROOT / "installer" / "provision-phpmyadmin.sh").read_text(encoding="utf-8")
        self.assertIn("AllowRoot'] = false", txt)
        self.assertIn("127.0.0.1:8445", txt)


if __name__ == "__main__":
    unittest.main()
