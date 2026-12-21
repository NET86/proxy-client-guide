"""Failures must not renew evidence or cross a reviewed identity change."""
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import test_github_rediscovery as fixtures
from client_directory import transport

NOW, d = fixtures.NOW, fixtures.d


class RefreshEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = {client["id"]: client for client in d.load_clients()}

    def test_partial_official_pages_cannot_establish_a_unique_candidate(self):
        client = copy.deepcopy(self.catalog["karing"])
        pages = ["https://one.example/links", "https://two.example/links"]
        client["github_discovery"]["trusted_text_urls"] = pages
        owner = client["github_discovery"]["trusted_owner_ids"][0]
        candidate = fixtures.GithubRediscoveryTests.repo(700, owner, "example/karing", "Karing proxy utility")

        def page(url):
            if url == pages[0]:
                return "https://github.com/example/karing"
            raise TimeoutError("official page timed out")

        record = d.audit_github_discovery(client, {}, NOW, None, None, lambda *_: candidate, page)
        self.assertEqual(record["observation_state"], "error")
        self.assertNotIn("last_success_at", record)

    def test_recent_cached_discovery_cannot_renew_a_repository_after_a_failed_read(self):
        client = self.catalog["karing"]
        owner = client["github_discovery"]["trusted_owner_ids"][0]
        candidate = fixtures.GithubRediscoveryTests.repo(700, owner, "example/karing", "Karing proxy utility")
        prior = d.iso(NOW - dt.timedelta(hours=2))
        previous = {"github_discovery": d.positive_record(
            None, prior, d.github_discovery_scope(client), state="verified",
            repo_id=candidate["id"], full_name=candidate["full_name"], owner_id=owner,
        )}
        calls = []

        def request(url, token=None):
            calls.append(url)
            if url.endswith("/example/karing"):
                return candidate
            return None

        def unavailable(_url):
            raise TimeoutError("official page timed out")

        record, _, ok = d.audit_github(client, previous, None, NOW, request, unavailable)
        self.assertFalse(ok)
        self.assertEqual(record["github_discovery"]["last_success_at"], prior)
        self.assertEqual(record["source"]["state"], "missing")
        self.assertNotIn("https://api.github.com/repos/example/karing", calls)

    def test_core_diagnostics_identify_failed_read_and_preserve_successful_snapshot(self):
        client = self.catalog["flclash"]
        previous_url = "https://raw.githubusercontent.com/chen08209/FlClash/" + "1" * 40 + "/.gitmodules"
        current_url = previous_url.replace("1" * 40, "2" * 40)
        prior = NOW - dt.timedelta(hours=1)

        def observe(old, at, body, url):
            return d.audit_core_evidence(client, old, at, lambda _: body, resolve_evidence_url=lambda _: url)[0]

        good = observe({}, prior, "url = git@github.com:concord-net/concord.git", previous_url)
        for body in (None, "different dependency"):
            with self.subTest(body=body):
                bad = observe({"core_evidence": good}, NOW, body, current_url)
                expected = {"url": current_url}
                if body is not None:
                    expected["sha256"] = hashlib.sha256(body.encode()).hexdigest()
                self.assertEqual(bad["observed_evidence"], expected)
                self.assertEqual(bad["evidence_snapshots"], good["evidence_snapshots"])
                self.assertEqual(bad["last_success_at"], d.iso(prior))
                restored = observe({"core_evidence": bad}, NOW, "url = git@github.com:concord-net/concord.git", current_url)
                self.assertNotIn("observed_evidence", restored)

    def test_store_lookup_with_inconsistent_or_ambiguous_count_retains_previous_facts(self):
        client = self.catalog["stash"]
        app = {"trackId": int(client["app_store_id"]), "sellerName": client["app_store_seller"],
               "version": "1", "currentVersionReleaseDate": d.iso(NOW)}
        def refresh(old, payload, at):
            return d.audit_app_store_source(client, old, at, lambda *_: payload)
        old, _, ok = refresh({}, {"resultCount": 1, "results": [app]}, NOW)
        self.assertTrue(ok)
        for count, entries in [(1, []), (0, [app]), (2, [app, app]), (-1, [])]:
            with self.subTest(count=count, entries=len(entries)):
                record, _, ok = refresh(old, {"resultCount": count, "results": entries}, NOW + dt.timedelta(days=1))
                self.assertFalse(ok)
                for name in ("source", "release"):
                    self.assertEqual(record[name]["observation_state"], "error")
                    self.assertEqual(record[name]["last_success_at"], d.iso(NOW))
                    self.assertEqual(record[name]["state"], "ok")

    def test_obsolete_identity_conflict_cannot_describe_the_new_catalog_entry(self):
        client = self.catalog["flclash"]
        previous = {"source": d.negative_record(None, d.iso(NOW), d.source_scope(client), "identity_mismatch")}
        changed = dict(client, official_repo_id=700, github_repo="example/flclash",
                       download_url="https://github.com/example/flclash/releases")
        self.assertEqual(d.links_for(changed, previous, NOW), ("https://github.com/example/flclash", ""))
        readme = d.render_readme([changed], {"clients": {changed["id"]: previous}}, NOW)
        self.assertIn("配置已变更，待重新核验", readme)
        self.assertNotIn("项目身份与已确认记录不一致", readme)

    def test_invalid_catalog_pins_fail_at_load_with_the_client_name(self):
        store = self.catalog["stash"]
        historical = self.catalog["clash-verge-legacy"]
        cases = [
            (store, {"app_store_id": "²"}),
            (store, {"release_source": "github"}),
            (store, {"app_store_core_patterns": ["["]}),
            (historical, {"historical_release": []}),
            (historical, {"historical_release": dict(historical["historical_release"], tag=12)}),
            (historical, {"historical_release": dict(historical["historical_release"], release_id=0)}),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.json"
            for client, changes in cases:
                with self.subTest(client=client["id"], changes=changes):
                    path.write_text(json.dumps({"version": 3, "clients": [dict(client, **changes)]}), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, client["name"]):
                        d.load_clients(path)

    def test_malformed_snapshot_identifies_the_affected_client_before_render(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "observations.json"
            for record in ([], {"source": None}):
                with self.subTest(record=record):
                    path.write_text(json.dumps({"version": 2, "clients": {"flclash": record}}), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "flclash: .*must be an object"):
                        d.load_observations(path)

    def test_nested_heading_cannot_stand_in_for_a_client_detail_section(self):
        client = self.catalog["flclash"]
        text = d.render_readme([client], {"clients": {}}, NOW)
        nested = text.replace("### FlClash\n", "#### FlClash\n")
        with self.assertRaisesRegex(ValueError, "exactly one detail section"):
            d.validate_readme(nested, [client])

    def test_core_repository_conflict_describes_the_core_verification(self):
        for state in ("verified_negative", "error"):
            warning = d.component_warning("内核说明", {"state": "identity_mismatch", "observation_state": state})
            self.assertIn("内核源码仓库", warning)
            self.assertNotIn("下载入口", warning)

    def test_oversized_declared_length_is_rejected_before_reading(self):
        response = Mock(length=transport.MAX_RESPONSE_BYTES + 1)
        with self.assertRaisesRegex(OSError, "byte limit"):
            transport.read_response(response)
        response.read.assert_not_called()
