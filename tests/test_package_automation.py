import copy
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_directory as fixtures

from client_directory import audit, catalog, evidence, report
from client_directory.packages import uploaded_package_examples

NOW = fixtures.NOW


class PackageAutomationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clients = {client["id"]: client for client in catalog.load_clients()}
        cls.helper = fixtures.AuditTests()

    def test_published_catalog_identifies_installable_assets_for_every_github_latest(self):
        missing = [client["id"] for client in self.clients.values()
                   if client["source_type"] == "github" and client.get("release_source", "github") == "github"
                   and not client.get("historical_release") and not client.get("release_packages")]
        self.assertEqual(missing, [])

    def test_official_filenames_distinguish_client_packages_from_companions(self):
        # Positive and companion filenames from the official releases sampled on 2026-12-09.
        cases = [
            ("flclash", "v0.9.5", {"macOS": "FlClash-0.9.5-macos-arm64.dmg",
             "Windows": "FlClash-0.9.5-windows-amd64-portable.zip", "Android": "FlClash-0.9.5-android-armv7.apk",
             "Linux": "FlClash-0.9.5-linux-amd64.AppImage"}, ["FlClash-dev-0.9.5-android-arm64.apk", "manifest.json"]),
            ("clash-verge-rev", "v2.5.10", {"macOS": "Clash.Verge_2.5.10_aarch64.dmg",
             "Windows": "Clash.Verge_2.5.10_x64_fixed_webview2-setup.exe", "Linux": "Clash.Verge-2.5.10-1.armhfp.rpm"},
             ["Clash.Verge_2.5.10_arm64-setup.exe.sig", "latest.json"]),
            ("clash-nyanpasu", "v2.0.1", {"macOS": "Clash.Nyanpasu_2.0.1_x64.dmg",
             "Windows": "Clash.Nyanpasu_2.0.1_aarch64_fixed-webview_portable.zip", "Linux": "Clash.Nyanpasu_2.0.1_arm64.deb"},
             ["Clash.Nyanpasu_2.0.1_arm64-updater.exe", "Clash.Nyanpasu_518bf4984_windows-aarch64_symbols.7z"]),
            ("bettbox", "v1.20.3", {"macOS": "Bettbox-1.20.3-macos-arm64-standard.dmg",
             "Windows": "Bettbox-1.20.3-windows-amd64-compatible-portable.zip", "Android": "Bettbox-1.20.3-android-standard-universal.apk",
             "Linux": "Bettbox-1.20.3-linux-amd64-compatible-standard.rpm"}, ["sha256sums.txt"]),
            ("hiddify", "v5.9.15", {"macOS": "Hiddify-MacOS-Installer.pkg", "Windows": "Hiddify-Windows-Setup-x64.exe",
             "Android": "Hiddify-Android-arm64.apk", "iOS IPA": "Hiddify-iOS.ipa", "Linux": "Hiddify-Linux-x64.AppImage"},
             ["Hiddify-Linux-arm64.AppImage.tar.gz", "install.sh"]),
            ("nekobox-android", "1.4.2", {"Android": "NekoBox-1.4.2-x86_64.apk"}, ["NekoBox-1.4.1-x86_64.apk"]),
            ("sing-box", "v1.14.8", {"macOS": "SFM-1.14.8-Universal.pkg", "Windows": "SFW-1.14.8-arm64.exe",
             "Android": "SFA-1.14.8-universal.apk", "iOS DEB": "SFI-1.14.8-iphoneos-arm64e.deb", "Linux": "SFL-1.14.8-amd64.deb"},
             ["SFM-1.14.8.dSYMs.zip", "sing-box_1.14.8_linux_amd64.deb", "sing-box-1.14.8-windows-amd64.zip", "SFA-version-metadata.json"]),
        ]
        for cid, tag, expected, companions in cases:
            with self.subTest(client=cid):
                rules = self.clients[cid]["release_packages"]
                names = [*companions, *expected.values()]
                assets = [{"id": n, "name": name, "size": 50, "state": "uploaded"} for n, name in enumerate(names, 1)]
                release = {"tag_name": tag, "assets": assets}
                examples = uploaded_package_examples(release, rules)
                self.assertEqual({group: asset["name"] for group, asset in examples.items()}, expected)
                for asset in assets[len(companions):]:
                    asset["state"] = "starter"
                self.assertEqual(uploaded_package_examples(release, rules), {})
                if cid != "hiddify":
                    for asset in assets:
                        asset["state"] = "uploaded"
                    self.assertEqual(uploaded_package_examples(dict(release, tag_name="v99.0"), rules), {})

    def test_saved_samples_must_replay_under_current_rules(self):
        client = self.clients["flclash"]
        old = {"source": self.helper.scoped_source(client), "release": self.helper.scoped_release(client)}
        # A scoped health check also requires the configured core evidence.
        old["core_evidence"] = evidence.positive_record(None, evidence.iso(NOW), evidence.core_evidence_scope(client), state="ok")
        self.assertEqual(evidence.derive_health([client], {"clients": {"flclash": old}}, NOW)["anomalies"], [])
        good = old["release"]["package_examples"]["Windows"]
        invalid = [
            {"Windows": {**good, "name": "SHA256SUMS"}}, {"Windows": {**good, "name": "FlClash-9-windows-amd64-setup.exe"}},
            {"Linux": good}, {"unknown": good}, {"Windows": {**good, "size": 0}}, {"Windows": {**good, "id": True}},
            {"Windows": good, "Linux": {**good, "name": "FlClash-10-linux-amd64.deb"}}, {"Windows": None}, {},
        ]
        for samples in invalid:
            with self.subTest(samples=samples):
                record = copy.deepcopy(old)
                record["release"].update(package_examples=samples, asset_count=2)
                self.assertEqual(evidence.scoped_component(client, record, "release"), {})
                self.assertFalse(report.release_package_line(client, record, NOW))
                self.assertTrue(evidence.derive_health([client], {"clients": {"flclash": record}}, NOW)["anomalies"])
                record["release"]["state"] = "rollback"
                self.assertEqual(evidence.scoped_component(client, record, "release")["state"], "rollback")
                self.assertFalse(report.release_package_line(client, record, NOW))
        changed_repo = copy.deepcopy(old)
        changed_repo["source"]["repo_id"] += 1
        self.assertFalse(evidence.scoped_component(client, changed_repo, "release"))

    def test_historical_download_and_override_follow_the_pinned_tag_and_repository(self):
        original = self.clients["clashn-legacy"]
        base = f"https://github.com/{original['github_repo']}/releases"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "catalog.json"
            def load(client):
                path.write_text(json.dumps({"version": 3, "clients": [client]}), encoding="utf8")
                return catalog.load_clients(path)[0]
            for key in ("download_url", "download_page_url"):
                for url in (f"{base}/latest", f"{base}/tag/2.21", "https://example.org/download"):
                    with self.subTest(key=key, url=url), self.assertRaises(ValueError):
                        load(dict(original, **{key: url}))
            history = original["historical_release"]
            asset = history["assets"][0]
            for repeated in ({**asset, "name": "other.zip"}, {**asset, "id": asset["id"] + 1}):
                with self.subTest(repeated=repeated), self.assertRaisesRegex(ValueError, "unique"):
                    load(dict(original, historical_release={**history, "assets": [asset, repeated]}))
            client = load(dict(original, download_page_url=f"{base}/tag/2.22#assets"))
            record = {"source": self.helper.scoped_source(client, full_name="new-owner/clashN"),
                      "historical_release": evidence.positive_record(None, evidence.iso(NOW), evidence.historical_release_scope(client),
                                                                   state="ok", release_id=history["release_id"], tag=history["tag"])}
            self.assertEqual(report.links_for(client, record)[1], "https://github.com/new-owner/clashN/releases/tag/2.22#assets")
            record["source"]["state"] = "identity_mismatch"
            self.assertEqual(report.links_for(client, record), ("", ""))

    def test_archived_client_shows_last_package_and_restores_current_label_on_reactivation(self):
        client = self.clients["nekobox-android"]
        source = self.helper.scoped_source(client, state="archived", confirmed_archived=True)
        record = {"source": source, "release": self.helper.scoped_release(client)}
        observations = {"clients": {client["id"]: record}}

        def fields():
            page = report.render_readme([client], observations, NOW)
            return page.split("### NekoBox for Android\n", 1)[1].split("\n## ", 1)[0].splitlines()

        historical = "- 上次已核验发布包：Android"
        current = "- 本版已核验发布包：Android"
        self.assertIn("- 最后版本：v10", fields())
        self.assertIn(historical, fields())
        self.assertNotIn(current, fields())
        for component in ("source", "release"):
            with self.subTest(component=component), patch.dict(record[component], {"state": "identity_mismatch"}):
                self.assertNotIn(historical, fields())
                self.assertNotIn(current, fields())
        source.update(state="ok", confirmed_archived=False)
        self.assertIn(current, fields())
        self.assertNotIn(historical, fields())


class PartialPublicationTests(unittest.TestCase):
    def setUp(self):
        self.client = dict(next(c for c in catalog.load_clients() if c["id"] == "flclash"))
        self.client.pop("core_evidence")
        self.old = self.release(1, "windows-amd64-setup.exe", "macos-arm64.dmg")
        self.win = self.release(2, "windows-amd64-setup.exe")
        self.mac = self.release(2, "macos-arm64.dmg")
        self.prior, waits = self.observe([self.old], {})
        self.assertEqual(waits, 0)

    def release(self, version, *files):
        return fixtures.AuditTests.release(f"v{version}", evidence.iso(NOW - dt.timedelta(hours=4-version)), version, [
            {"id": version * 100 + n, "name": f"FlClash-{version}-{name}", "size": 150, "state": "uploaded"}
            for n, name in enumerate(files)])

    def observe(self, releases, old):
        items = iter(releases)
        calls = []
        base = "https://api.github.com/repos/" + self.client["github_repo"]
        def read(url, token=None):
            calls.append(url)
            if url == base:
                return fixtures.AuditTests().repo(self.client)
            self.assertEqual(url, base + "/releases/latest")
            reply = next(items)
            if isinstance(reply, Exception):
                raise reply
            return reply
        with patch.object(audit.time, "sleep") as wait:
            record, _, _ = audit.audit_github(self.client, old, None, NOW, read)
        self.assertEqual(calls.count(base + "/releases/latest"), len(releases))
        for i, url in enumerate(calls):
            if url.endswith("/releases/latest"):
                self.assertEqual((calls[i - 1], calls[i + 1]), (base, base))
        return record, wait.call_count

    def test_partial_upload_rechecks_once_and_uses_one_complete_response(self):
        complete = self.release(2, "macos-arm64.dmg", "windows-amd64-setup.exe")
        for second, expected in ((complete, {"macOS", "Windows"}), (self.win, {"Windows"}), (self.mac, {"macOS"})):
            with self.subTest(expected=expected):
                record, waits = self.observe([self.win, second], self.prior)
                self.assertEqual(waits, 1)
                self.assertEqual(record["release"]["version"], "v2")
                self.assertEqual(set(record["release"]["package_examples"]), expected)
                repeated, waits = self.observe([second], record)
                self.assertEqual(repeated, record)
                self.assertEqual(waits, 0)
        _, waits = self.observe([complete], self.prior)
        self.assertEqual(waits, 0)

    def test_partial_recheck_rejects_disappearance_errors_older_replica_and_tag_reuse(self):
        for second, state in ((None, "missing"), (TimeoutError(), "ok"), (self.old, "ok"), (dict(self.win, id=80), "identity_mismatch")):
            with self.subTest(second=second):
                record, waits = self.observe([self.win, second], self.prior)
                self.assertEqual(waits, 1)
                self.assertEqual(record["release"]["version"], "v1")
                self.assertEqual(record["release"]["state"], state)
                self.assertNotEqual(record["release"]["observation_state"], "fresh")
                if state == "identity_mismatch":
                    self.assertEqual(report.links_for(self.client, record)[1], "")

    def test_invalid_old_samples_and_new_package_rules_do_not_trigger_a_partial_recheck(self):
        for change in ({"package_scope": "obsolete"}, {"package_examples": {"macOS": {"id": 5, "name": "sums.txt", "size": 1}}}):
            old = copy.deepcopy(self.prior)
            old["release"].update(change)
            record, waits = self.observe([self.win], old)
            self.assertEqual(waits, 0)
            self.assertEqual(evidence.verified_package_labels(self.client, record["release"]), ("Windows",))
