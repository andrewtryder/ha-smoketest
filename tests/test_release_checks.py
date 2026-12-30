"""Offline tests for the pre-publication checks."""

import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from scripts.check_pypi_release import check_available
from scripts.verify_distributions import check_paths


class ReleaseChecks(unittest.TestCase):
    @patch("scripts.check_pypi_release.urlopen")
    def test_first_release_or_missing_version(self, request):
        request.side_effect = HTTPError("", 404, "Not Found", {}, None)
        check_available("v1.2.3")
        request.assert_called_once_with("https://pypi.org/pypi/ha-smoketest/1.2.3/json", timeout=30)

    @patch("scripts.check_pypi_release.urlopen")
    def test_existing_version_and_inconclusive_checks_block_publish(self, request):
        for failure in (None, HTTPError("", 429, "", {}, None), HTTPError("", 503, "", {}, None),
                        URLError("offline"), TimeoutError()):
            request.side_effect = failure
            with self.subTest(error=failure), self.assertRaises(SystemExit):
                check_available("v1.2.3")

    @patch("scripts.check_pypi_release.urlopen")
    def test_invalid_tags_fail_before_lookup(self, request):
        for tag in ("main", "v1.2.3rc1", "v1.2", "v01.2.3", "v1.2.3/other"):
            with self.assertRaises(SystemExit):
                check_available(tag)
        request.assert_not_called()

    def test_archive_paths(self):
        check_paths(["ha_smoketest/cli.py", "ha_smoketest/templates/weekly.yaml"])
        for name in ("pkg/.env", "pkg/.env.local", "tests/test_check.py", "../foo", "setup.key",
                     "pkg/.storage/auth", "ha_smoketest/secrets.yaml", "/config/secret"):
            with self.subTest(name=name), self.assertRaises(SystemExit):
                check_paths([name])
