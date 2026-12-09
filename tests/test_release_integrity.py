import argparse
import contextlib
import copy
import datetime as dt
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_directory as fixtures

from client_directory import catalog, report

d, NOW = fixtures.d, fixtures.NOW


class ReleaseIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.helper = fixtures.AuditTests()
        cls.clients = {client["id"]: client for client in d.load_clients()}

    def test_invalid_identities_labels_and_sizes_cannot_become_evidence(self):
        sample = self.helper.release()
        for field, values in (("id", (0, -1, True)), ("tag_name", ("", "  ", "v2\npreview", "v2-" + d.BLOCKED_TEXT[0]))):
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(d.ObservationError):
                    d.require_release_schema({**sample, field: value})
        asset = sample["assets"][0]
        for change in ({"id": 0}, {"name": ""}, {"size": -1}, {"state": "\n"}):
            with self.subTest(change=change), self.assertRaises(d.ObservationError):
                d.require_release_schema({**sample, "assets": [{**asset, **change}]})
        # An empty upload still describes a valid publication gap.
        d.require_release_schema({**sample, "assets": [{**asset, "size": 0}]})
        for change in ({"id": -1}, {"id": True}, {"owner": {"id": 0}}):
            with self.subTest(change=change), self.assertRaises(d.ObservationError):
                d.require_repo_schema(self.helper.repo(self.clients["flclash"], **change))

    def test_malformed_store_release_preserves_the_previous_success(self):
        client = self.clients["loon"]
        entry = {"trackId": int(client["app_store_id"]), "sellerName": client["app_store_seller"],
                 "version": "1.0", "currentVersionReleaseDate": d.iso(NOW)}
        def observe(row, previous, when):
            return d.audit_app_store_release(client, previous, when, lambda *args: {"resultCount": 1, "results": [row]})
        good, _, ok = observe(entry, {}, NOW)
        self.assertTrue(ok)
        for change in ({"version": " "}, {"version": "a\nb"}, {"trackId": 0}, {"sellerName": ""}):
            with self.subTest(change=change):
                bad, _, ok = observe({**entry, **change}, {"release": good}, NOW + dt.timedelta(hours=1))
                self.assertFalse(ok)
                self.assertEqual((bad["version"], bad["observation_state"]), ("1.0", "error"))
                self.assertEqual(bad["last_success_at"], good["last_success_at"])

    def test_ambiguous_assets_do_not_certify_latest_or_a_pinned_historical_download(self):
        client = self.clients["clashn-legacy"]
        pin = client["historical_release"]
        assets = [{**asset, "state": "uploaded"} for asset in pin["assets"]]
        def observe(rows, previous):
            release = self.helper.release(pin["tag"], d.iso(NOW), pin["release_id"], rows)
            def lookup(url, token=None):
                if "/releases/tags/" in url:
                    return release
                return self.helper.repo(client, archived=True)
            return d.audit_github(client, previous, None, NOW, lookup)
        good, _, ok = observe(assets, {})
        self.assertTrue(ok)
        self.assertTrue(d.links_for(client, good)[1])
        for change in ({"id": 1}, {"name": "second-file.zip"}, {}):
            with self.subTest(change=change):
                rows = [{**assets[0], **change}, *assets]
                with self.assertRaises(d.ObservationError):
                    d.require_release_schema(self.helper.release(assets=rows))
                bad, _, ok = observe(rows, good)
                self.assertFalse(ok)
                self.assertEqual(bad["historical_release"]["state"], "asset_mismatch")
                self.assertEqual(d.links_for(client, bad)[1], "")
                recovered, _, ok = observe(assets, bad)
                self.assertTrue(ok)
                self.assertTrue(d.links_for(client, recovered)[1])

    def test_mid_read_lifecycle_change_blocks_new_release_and_raw_evidence(self):
        client = self.clients["flclash"]
        previous = {"release": self.helper.scoped_release(client, version="v1", release_id=10)}
        def observe_change(flag):
            events = []
            def lookup(url, token=None):
                if url.endswith("/releases/latest"):
                    events.append("latest")
                    return self.helper.release("v2", d.iso(NOW), 20)
                self.assertEqual(url, "https://api.github.com/repos/" + client["github_repo"])
                return self.helper.repo(client, **{flag: bool(events)})
            return d.audit_github(client, previous, None, NOW, lookup, lambda _: self.fail("unverified source"))

        for flag, status in (("disabled", "disabled"), ("archived", "archived")):
            with self.subTest(flag=flag):
                record, _, ok = observe_change(flag)
                self.assertFalse(ok)
                self.assertEqual(record["source"]["state"], status)
                self.assertEqual(record["release"]["version"], "v1")
                self.assertEqual(record["release"]["observation_state"], "error")
                self.assertEqual(record["core_evidence"]["observation_state"], "error")
                def stable(url, token=None):
                    if url.endswith("/releases/latest"):
                        return self.helper.release("v2", d.iso(NOW), 20)
                    if "/commits/" in url:
                        return {"sha": "a" * 40}
                    return self.helper.repo(client)
                recovered, issues, ok = d.audit_github(client, record, None, NOW, stable, self.helper.evidence)
                self.assertTrue(ok, issues)
                self.assertEqual(recovered["release"]["version"], "v2")

    def test_initial_disabled_state_does_not_fetch_dependent_metadata(self):
        client = self.clients["flclash"]
        def disabled(url, token=None):
            self.assertEqual(url, "https://api.github.com/repos/" + client["github_repo"])
            return self.helper.repo(client, disabled=True)
        record, _, ok = d.audit_github(client, {}, None, NOW, disabled)
        self.assertFalse(ok)
        self.assertEqual(record["source"]["state"], "disabled")
        self.assertNotIn("release", record)

    def test_unusual_versions_render_as_literal_text_and_old_invalid_versions_are_isolated(self):
        unchanged = "v2.1-rc1"
        self.assertEqual(report.version_label(unchanged), unchanged)
        client = self.clients["flclash"]
        raw = {"source": self.helper.scoped_source(client), "release": self.helper.scoped_release(client)}
        for version in ("v2_(preview)", "版本 2", "build`2"):
            record = copy.deepcopy(raw)
            record["release"]["version"] = version
            fixtures.set_package_evidence(client, record["release"])
            rendered = d.render_readme([client], {"clients": {client["id"]: record}}, NOW)
            fence = "``" if "`" in version else "`"
            self.assertIn("- 版本：" + fence + " " + version + " " + fence, rendered)
            d.validate_readme(rendered, [client])
        for old in ("v2\npreview", "v2-" + d.BLOCKED_TEXT[0], "/releases/download/old"):
            record = copy.deepcopy(raw)
            record["release"]["version"] = old
            rendered = d.render_readme([client], {"clients": {client["id"]: record}}, NOW)
            self.assertIn("- 版本：待确认", rendered)
            d.validate_readme(rendered, [client])

    def test_no_change_skips_disk_sync_and_crlf_bytes_are_still_repaired(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "README.md"
            output.write_bytes(b"first\r\n")
            with patch.object(catalog.os, "replace", wraps=catalog.os.replace) as replace, \
                 patch.object(catalog.os, "fsync", wraps=catalog.os.fsync) as sync:
                catalog.atomic_write_text(output, "first\n")
                self.assertEqual(output.read_bytes(), b"first\n")
                catalog.atomic_write_text(output, "first\n")
                self.assertEqual((replace.call_count, sync.call_count), (1, 1))
                catalog.atomic_write_text(output, "next\n")
                self.assertEqual(output.read_bytes(), b"next\n")
                self.assertEqual((replace.call_count, sync.call_count), (2, 2))

    def test_cli_consistency_gate_detects_noncanonical_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "README.md"
            args = argparse.Namespace(catalog=d.DEFAULT_CATALOG, observations=Path(folder) / "data.json",
                                      output=output, audit=False, health_check=False, check=False)
            with patch.object(d, "parse_args", return_value=args), patch.object(d, "utc_now", return_value=NOW):
                self.assertEqual(d.main(), 0)
                args.check = True
                self.assertEqual(d.main(), 0)
                output.write_bytes(output.read_bytes().replace(b"\n", b"\r\n"))
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(d.main(), 1)
