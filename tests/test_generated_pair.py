import argparse
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_directory as fixtures

from client_directory import catalog

d = fixtures.d


class GeneratedPairTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        self.args = argparse.Namespace(
            catalog=base / "catalog.json", observations=base / "observations.json",
            output=base / "README.md", audit=True, check=False, health_check=False,
        )
        manual = next(client for client in d.load_clients() if client["id"] == "clashx-legacy")
        catalog.write_json(self.args.catalog, {"version": 3, "clients": [manual]})
        self.enterContext(patch.object(d, "parse_args", return_value=self.args))
        self.enterContext(patch.object(d, "utc_now", return_value=fixtures.NOW))
        self.enterContext(patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_generated_pair_survives_offline_and_audit_checks(self):
        self.assertEqual(d.main(), 0)
        obs = catalog.load_observations(self.args.observations)
        expected = d.render_readme(d.load_clients(self.args.catalog), obs, fixtures.NOW)
        self.assertEqual(self.args.output.read_bytes(), expected.encode("utf-8"))
        self.assertEqual(self.args.observations.read_bytes(), catalog.json_text(obs).encode("utf-8"))
        self.args.check = True
        self.assertEqual(d.main(), 0)
        self.args.audit = False
        self.assertEqual(d.main(), 0)

    def test_unexpected_bytes_in_either_output_fail_the_audit(self):
        for damaged in (self.args.output, self.args.observations):
            with self.subTest(path=damaged.name):
                def write(path, contents, target=damaged):
                    catalog.atomic_write_text(path, contents + "\n" if path == target else contents)

                with (patch.object(d, "atomic_write_text", side_effect=write),
                      self.assertRaisesRegex(ValueError, "verified audit snapshot")):
                    d.main()

    def test_check_with_stale_readme_preserves_the_existing_snapshot(self):
        self.assertEqual(d.main(), 0)
        with self.args.observations.open("ab") as stream:
            stream.write(b"\n")
        before = self.args.observations.read_bytes()
        self.args.output.write_bytes(b"different\n")
        self.args.check = True
        self.assertEqual(d.main(), 1)
        self.assertEqual(self.args.observations.read_bytes(), before)
        self.assertEqual(self.args.output.read_bytes(), b"different\n")

    def test_overlapping_paths_fail_before_reads_or_writes(self):
        original = vars(self.args).copy()
        before = self.args.catalog.read_bytes()
        for left, right in (("output", "catalog"), ("output", "observations"), ("observations", "catalog")):
            with self.subTest(left=left, right=right):
                setattr(self.args, left, original[right])
                with (patch.object(d, "load_clients") as read_catalog,
                      self.assertRaisesRegex(ValueError, "separate paths")):
                    d.main()
                read_catalog.assert_not_called()
                self.assertEqual(original["catalog"].read_bytes(), before)
                setattr(self.args, left, original[left])
