import base64
import copy
import datetime as dt
import hashlib
import unittest
from unittest.mock import patch

import test_directory as fixtures

from client_directory import catalog, evidence, report
from client_directory.audit import audit
from client_directory.winget import WINGET_REPO_ID

NOW = fixtures.NOW


class HistoricalSourcesTests(unittest.TestCase):
    def setUp(self):
        self.clients = {c["id"]: c for c in catalog.load_clients()}
        self.client = self.clients["cfw-legacy"]
        pin = self.client["winget_history"]
        contents = (f"PackageIdentifier: {pin['package_id']}\r\nPackageVersion: {pin['version']}\r\n"
                    "ManifestType: installer\r\n").encode()
        pin["manifest_sha256"] = hashlib.sha256(contents).hexdigest()
        self.pr = {"id": pin["pull_id"], "number": pin["pull_number"], "state": "closed", "merged": True,
                   "merged_at": "2023-10-20T19:38:01Z", "user": {"id": pin["author_id"]},
                   "base": {"repo": {"id": WINGET_REPO_ID, "full_name": "microsoft/winget-pkgs"}},
                   "html_url": "https://github.com/microsoft/winget-pkgs/pull/123200", "merge_commit_sha": pin["merge_commit"]}
        path = "manifests/f/Fndroid/ClashForWindows/0.20.39/Fndroid.ClashForWindows.installer.yaml"
        self.file = {"type": "file", "path": path, "encoding": "base64", "size": len(contents),
                     "content": base64.encodebytes(contents).decode()}
        api = f"https://api.github.com/repositories/{WINGET_REPO_ID}"
        self.pr_url = f"{api}/pulls/123200"
        self.file_url = f"{api}/contents/{path}?ref={pin['merge_commit']}"
        self.payloads = {self.pr_url: self.pr, self.file_url: self.file}

    def observe(self, previous=None, *, responses=None, now=NOW):
        payloads = self.payloads if responses is None else responses

        def request(url, token=None):
            value = payloads[url]
            if isinstance(value, Exception):
                raise value
            return value

        return audit([self.client], previous or catalog.empty_observations(), request=request, now=now)

    def test_verified_manifest_is_historical_only_and_same_day_repeat_is_stable(self):
        snapshot = self.observe()
        self.assertEqual(snapshot["health"]["succeeded_last_run"], 1)
        self.assertEqual(snapshot["health"]["anomalies"], [])
        record = snapshot["clients"]["cfw-legacy"]
        self.assertEqual(record["source"]["manifest"], self.client["winget_history"])
        self.assertEqual(report.links_for(self.client, record, NOW), (self.pr["html_url"], ""))
        page = report.render_readme([self.client], snapshot, NOW)
        self.assertIn("- 已核验 Windows 历史版本：0.20.39", page)
        self.assertIn("- 第三方下载：", page)
        self.assertNotIn("- 原官方下载：", page)
        self.assertEqual(self.observe(snapshot, now=NOW + dt.timedelta(hours=1)), snapshot)

    def test_distinguishes_changed_author_repository_commit_and_manifest_from_unavailable_data(self):
        good = self.observe()
        original_success = good["clients"]["cfw-legacy"]["source"]["last_success_at"]
        for url, change, expected in (
            (self.pr_url, {"user": {"id": 123}}, "identity_mismatch"),
            (self.pr_url, {"base": {"repo": {"id": 1, "full_name": "microsoft/winget-pkgs"}}}, "identity_mismatch"),
            (self.pr_url, {"id": self.pr["id"] + 1}, "identity_mismatch"),
            (self.pr_url, {"merge_commit_sha": "d" * 40}, "identity_mismatch"),
            (self.pr_url, {"merged": False}, "identity_mismatch"),
            (self.pr_url, {"user": None}, "ok"),
            (self.pr_url, {"merge_commit_sha": None}, "ok"),
            (self.file_url, {"path": "other.yaml"}, "identity_mismatch"),
            (self.file_url, {"path": None}, "ok"),
            (self.file_url, {"content": "eA==", "size": 1}, "identity_mismatch"),
            (self.file_url, {"content": "truncated!"}, "ok"),
            (self.file_url, {"size": 500}, "ok"),
        ):
            with self.subTest(change=change):
                response = {**self.payloads, url: {**self.payloads[url], **change}}
                bad = self.observe(good, responses=response, now=NOW + dt.timedelta(hours=2))
                source = bad["clients"]["cfw-legacy"]["source"]
                self.assertEqual(source["state"], expected)
                self.assertEqual(source["last_success_at"], original_success)
                self.assertEqual(bad["health"]["succeeded_last_run"], 0)
                page = report.render_readme([self.client], bad, NOW + dt.timedelta(hours=2))
                self.assertNotIn("- 已核验 Windows 历史版本", page)
                if expected == "identity_mismatch":
                    self.assertNotIn(self.pr["html_url"], page)
                    missing = self.observe(bad, responses={self.pr_url: None})
                    self.assertEqual(missing["clients"]["cfw-legacy"]["source"]["state"], expected)
                else:
                    self.assertIn("- 上次核验的 Windows 历史版本：0.20.39", page)
                self.assertEqual(self.observe(bad)["health"]["succeeded_last_run"], 1)

    def test_missing_manifest_changed_scope_or_altered_snapshot_cannot_display_a_verified_version(self):
        good = self.observe()
        for url in (self.pr_url, self.file_url):
            snapshot = self.observe(good, responses={**self.payloads, url: None})
            self.assertEqual(snapshot["clients"]["cfw-legacy"]["source"]["state"], "missing")
            self.assertNotIn("- 已核验 Windows 历史版本", report.render_readme([self.client], snapshot, NOW))
            timeout = self.observe(good, responses={**self.payloads, url: TimeoutError("deadline")})
            self.assertEqual(timeout["clients"]["cfw-legacy"]["source"]["observation_state"], "error")
            self.assertIn("- 上次核验的 Windows 历史版本：0.20.39", report.render_readme([self.client], timeout, NOW))
            self.assertEqual(self.observe(timeout)["health"]["succeeded_last_run"], 1)
        changed = copy.deepcopy(good)
        changed["clients"]["cfw-legacy"]["source"]["manifest"]["version"] = "1.0"
        self.assertTrue(evidence.derive_health([self.client], changed, NOW)["anomalies"])
        self.assertNotIn(self.pr["html_url"], report.render_readme([self.client], changed, NOW))
        self.client["winget_history"]["pull_number"] += 1
        self.assertTrue(evidence.derive_health([self.client], good, NOW)["anomalies"])
        self.assertNotIn("- 已核验 Windows 历史版本", report.render_readme([self.client], good, NOW))

    def test_reviewed_bytes_must_still_name_the_expected_installer_package_and_version(self):
        original = base64.b64decode(self.file["content"])
        for old, new in ((b"Fndroid.ClashForWindows", b"Other.Product"),
                         (b"0.20.39", b"0.20.38"), (b"ManifestType: installer", b"ManifestType: version")):
            with self.subTest(field=old):
                body = original.replace(old, new)
                self.client["winget_history"]["manifest_sha256"] = hashlib.sha256(body).hexdigest()
                file = {**self.file, "size": len(body), "content": base64.b64encode(body).decode()}
                result = self.observe(responses={self.pr_url: self.pr, self.file_url: file})
                record = result["clients"]["cfw-legacy"]
                self.assertEqual(record["source"]["state"], "identity_mismatch")
                self.assertEqual(report.links_for(self.client, record, NOW), ("", ""))

    def test_source_only_android_checks_original_owner_and_never_queries_a_release_or_serves_an_apk(self):
        client = self.clients["cfa-legacy"]
        url = "https://api.github.com/repos/" + client["github_repo"]
        meta = fixtures.AuditTests().repo(client, archived=True)
        meta["owner"]["id"] = client["historical_source_owner_id"]

        def request(address, token=None):
            self.assertEqual(address, url)
            return meta

        good = audit([client], catalog.empty_observations(), request=request, now=NOW)
        self.assertEqual(good["health"]["succeeded_last_run"], 1)
        record = good["clients"]["cfa-legacy"]
        self.assertEqual(set(record), {"source"})
        self.assertEqual(report.links_for(client, record, NOW), ("https://github.com/" + client["github_repo"], ""))
        page = report.render_readme([client], good, NOW)
        self.assertNotIn("- 已核验历史版本", page)
        self.assertIn("- 第三方下载：", page)
        meta["owner"]["id"] += 1
        changed = audit([client], good, request=request, now=NOW)
        record = changed["clients"]["cfa-legacy"]
        self.assertEqual(record["source"]["state"], "identity_mismatch")
        self.assertEqual(report.links_for(client, record, NOW), ("", ""))
        self.assertTrue(changed["health"]["anomalies"])

    def test_history_config_cannot_promote_mirrors_or_select_an_unpinned_manifest(self):
        for client in (self.client, self.clients["cfa-legacy"]):
            for key in ("download_url", "download_page_url"):
                changed = {**client, key: client["third_party_archives"][0]["url"]}
                with (self.subTest(key=key, client=client["id"]),
                      patch.object(catalog, "read_json", return_value={"version": 3, "clients": [changed]}),
                      self.assertRaises(ValueError)):
                    catalog.load_clients()
        for key, value in (("manifest_sha256", ""), ("merge_commit", "main"), ("pull_number", True),
                           ("version", "../main"), ("package_id", "Fndroid/Clash")):
            changed = {**self.client, "winget_history": {**self.client["winget_history"], key: value}}
            with (self.subTest(key=key),
                  patch.object(catalog, "read_json", return_value={"version": 3, "clients": [changed]}),
                  self.assertRaises(ValueError)):
                catalog.load_clients()
