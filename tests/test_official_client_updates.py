"""Exercise release packages, documented external cores and verified historical releases."""

import copy
import datetime as dt
import unittest
from unittest.mock import patch

import test_directory as fixtures

from client_directory.audit import uploaded_package_examples

d, NOW = fixtures.d, fixtures.NOW


class OfficialClientUpdatesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.clients = {c["id"]: c for c in d.load_clients()}
        cls.helper = fixtures.AuditTests()

    def observe(self, client, payloads, previous=None, day=0):
        responses = iter(payloads)
        base = "https://api.github.com/repos/" + client["github_repo"]

        def api(url, token=None):
            if url == base:
                return self.helper.repo(client)
            if url == base + "/releases/latest" or url.startswith(base + "/releases/tags/"):
                return next(responses)
            self.fail(url)

        with patch("time.sleep") as delay:
            record, issues, ok = d.audit_github(
                client, previous or {}, None, NOW + dt.timedelta(days=day), api, lambda url: self.fail(url)
            )
        return record, issues, ok, delay.call_count

    def test_release_packages_follow_real_variants_and_require_an_uploaded_matching_installer(self):
        client = dict(self.clients["asteriskmeta"])
        client.pop("core_evidence")

        def release(version, rid, names):
            assets = [
                {"id": rid * 10 + i, "state": "uploaded", "size": 70, "name": name}
                for i, name in enumerate(names)
            ]
            return self.helper.release("v" + version, d.iso(NOW), rid, assets)

        a = release("1.2.23", 10, ["AsteriskMETA_1.2.23-424-arm64-v8a.apk"])
        b = release(
            "1.2.24",
            11,
            ["AsteriskMETA_1.2.24-meow-450-arm64-v8a.apk", "AsteriskMETA_1.2.24-450-arm64-v8a.apk"],
        )
        first, errors, ok, _ = self.observe(client, [a])
        self.assertTrue(ok, errors)
        self.assertEqual(list(first["release"]["package_examples"]), ["默认版 APK"])
        partial = release(
            "1.2.24",
            11,
            [
                "SHA256SUMS",
                "AsteriskMETA_1.2.24-450-arm64-v8a.apk.sig",
                "AsteriskMETA_1.2.23-424-arm64-v8a.apk",
                "AsteriskMETA_1.2.24-450-x86.apk",
            ],
        )
        partial["assets"][-1]["size"] = 0
        record, errors, ok, waits = self.observe(client, [partial, b], first, day=1)
        self.assertTrue(ok, errors)
        self.assertEqual(waits, 1)
        self.assertEqual(set(record["release"]["package_examples"]), {"默认版 APK", "Meow 版 APK"})
        self.assertIn(
            "本版已核验发布包：默认版 APK / Meow 版 APK",
            d.render_readme([client], {"clients": {client["id"]: record}}, NOW + dt.timedelta(days=1)),
        )
        bad, _, ok, _ = self.observe(client, [partial, partial], record, day=2)
        self.assertFalse(ok)
        self.assertEqual(bad["release"]["state"], "assets_missing")
        self.assertEqual(bad["release"]["last_success_at"], record["release"]["last_success_at"])
        changed = copy.deepcopy(client)
        changed["release_packages"]["其他"] = r"new\.zip"
        self.assertNotIn(
            "\n- 本版已核验发布包：",
            d.render_readme([changed], {"clients": {client["id"]: record}}, NOW + dt.timedelta(days=1)),
        )
        conflict, _, ok, _ = self.observe(changed, [dict(b, id=12)], record, day=2)
        self.assertFalse(ok)
        self.assertEqual(conflict["release"]["state"], "identity_mismatch")

    def test_package_selection_quotes_versions_excludes_ambiguous_files_and_is_order_independent(self):
        rules = {"macOS": r"Product-{version}-(arm|x64)\.dmg", "测试包": r"Product-{version}-debug\.dmg"}

        def asset(name, aid, state="uploaded"):
            return {"id": aid, "name": name, "size": 100, "state": state}

        assets = [
            asset("Product-1.2-x64.dmg", 4),
            asset("Product-1.2-arm.dmg", 2),
            asset("Product-1x2-debug.dmg", 5),
            asset("Product-1.2-debug.dmg", 6, "new"),
        ]
        release = {"tag_name": "v1.2", "assets": assets}
        examples = uploaded_package_examples(release, rules)
        self.assertEqual(examples, {"macOS": {"id": 2, "name": "Product-1.2-arm.dmg", "size": 100}})
        release["assets"] = list(reversed(assets))
        self.assertEqual(uploaded_package_examples(release, rules), examples)
        self.assertEqual(uploaded_package_examples(release, {**rules, "其他": rules["macOS"]}), {})

    def test_old_packages_cannot_follow_another_release_or_survive_an_unchecked_refresh(self):
        client = dict(self.clients["clashx-meta"])
        client.pop("core_evidence")
        asset = {"id": 100, "name": "ClashX.Meta.zip", "size": 100, "state": "uploaded"}
        release = self.helper.release("v1", d.iso(NOW), 1, [asset])
        record, issues, ok, _ = self.observe(client, [release])
        self.assertTrue(ok, issues)
        modified = copy.deepcopy(record)
        modified["release"]["release_id"] = 2
        readme = d.render_readme([client], {"clients": {client["id"]: modified}}, NOW)
        self.assertNotIn("\n- 本版已核验发布包：", readme)
        without_rule = dict(client)
        without_rule.pop("release_packages")
        refreshed, issues, ok, _ = self.observe(without_rule, [release], record, day=1)
        self.assertTrue(ok, issues)
        self.assertNotIn("package_examples", refreshed["release"])
        readme = d.render_readme([client], {"clients": {client["id"]: refreshed}}, NOW + dt.timedelta(days=1))
        self.assertNotIn("\n- 本版已核验发布包：", readme)

    def test_catalog_rejects_unusable_package_rules_and_unbound_wikis(self):
        app = self.clients["clashx-meta"]
        multi = self.clients["v2rayn"]
        wiki = multi["core_evidence"][0]
        wrong_source = dict(wiki, url=wiki["url"].replace("/2dust/", "/other/"))
        same_label = {**wiki["wiki_core_list"], "another": wiki["wiki_core_list"]["xray"]}
        for client in (
            {**app, "release_packages": {"macOS": "("}},
            {**app, "release_packages": {}},
            {**self.clients["clashn-legacy"], "release_packages": {"Windows": ".*"}},
            {**multi, "core_evidence": [wrong_source]},
            {**multi, "core_evidence": [dict(wiki, wiki_core_list=same_label)]},
        ):
            with (
                self.subTest(client=client["id"]),
                patch("client_directory.catalog.read_json", return_value={"version": 3, "clients": [client]}),
                self.assertRaises(ValueError),
            ):
                d.load_clients()

    def test_documented_cores_follow_reviewed_links_and_preserve_success_on_changed_or_unknown_identity(self):
        client = self.clients["v2rayn"]

        def page(entries):
            return (
                "## 支持的核心列表\n\n### V2ray 系列\n\n"
                + "\n".join(
                    f"- {name} core [https://github.com/{repo}/releases](https://github.com/{repo}/releases)"
                    for name, repo in entries
                )
                + "\n\n### GEO\n\n- https://github.com/2dust/sing-box-rules\n"
            )

        baseline = [("Xray", "XTLS/Xray-core"), ("v2fly", "v2fly/v2ray-core")]

        def audit(body, previous=None, day=0):
            return d.audit_core_evidence(
                client,
                previous or {},
                NOW + dt.timedelta(days=day),
                lambda _: body,
                client["github_repo"],
                client["official_repo_id"],
            )

        first, issues, ok = audit(page(baseline))
        self.assertTrue(ok, issues)
        self.assertEqual(first["documented_cores"], ["Xray", "v2fly"])
        reformatted = "\ufeff" + page(baseline).replace(
            "- Xray core [https://github.com/XTLS/Xray-core/releases]", "  * [Xray core]"
        )
        same, issues, ok = audit(reformatted)
        self.assertTrue(ok, issues)
        self.assertEqual(same["documented_cores"], first["documented_cores"])
        next_record, issues, ok = audit(
            page([baseline[0], ("sing_box", "SagerNet/sing-box")]), {"core_evidence": first}, 1
        )
        self.assertTrue(ok, issues)
        self.assertEqual(next_record["documented_cores"], ["Xray", "sing-box"])
        for body in (
            page(baseline + [("New", "2dust/new")]),
            page([("Xray", "other/core"), baseline[1]]),
            page(baseline).split("### GEO")[0],
            page(baseline).replace("- Xray", "> - Xray"),
            page(baseline).replace("- Xray", "    - Xray"),
            page(baseline) + "### Other cores\n",
            page([baseline[0]]),
        ):
            with self.subTest(body=body):
                bad, _, ok = audit(body, {"core_evidence": next_record}, 2)
                self.assertFalse(ok)
                self.assertEqual(bad["documented_cores"], next_record["documented_cores"])
                self.assertEqual(bad["last_success_at"], next_record["last_success_at"])

    def test_clashn_history_verifies_tag_release_and_asset_before_showing_download(self):
        client = self.clients["clashn-legacy"]
        pin = client["historical_release"]
        good = self.helper.release(
            pin["tag"], "2024-04-28T04:25:18Z", pin["release_id"], [dict(pin["assets"][0], state="uploaded")]
        )
        record, issues, ok, _ = self.observe(client, [good])
        self.assertTrue(ok, issues)
        self.assertEqual(record["historical_release"]["tag"], "2.22")
        self.assertEqual(d.links_for(client, record, NOW)[1], client["download_url"])
        self.assertEqual(d.activity_status(client, record, NOW)[0], "🔴")
        for payload in (
            None,
            dict(good, tag_name="other"),
            dict(good, id=1),
            dict(good, draft=True),
            dict(good, prerelease=True),
            dict(good, assets=[dict(good["assets"][0], id=1)]),
        ):
            with self.subTest(payload=payload):
                failed, _, ok, _ = self.observe(client, [payload])
                self.assertFalse(ok)
                self.assertEqual(d.links_for(client, failed, NOW)[1], "")
