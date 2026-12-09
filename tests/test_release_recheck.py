"""A single incomplete GitHub Latest observation can recover within the same refresh."""
import datetime as dt
import unittest
import urllib.error
from unittest.mock import patch

import test_directory as fixtures

d, NOW = fixtures.d, fixtures.NOW


class ReleaseRecheckTests(unittest.TestCase):
    def setUp(self):
        self.client = next(c for c in d.load_clients() if c["id"] == "flclash")
        self.helper = fixtures.AuditTests()
        self.previous = {
            "release": d.positive_record(None, d.iso(NOW - dt.timedelta(hours=6)), d.release_scope(self.client),
                state="ok", repo_id=self.client["official_repo_id"], release_id=100, asset_count=1,
                version="v1", published_at=d.iso(NOW - dt.timedelta(days=2))),
        }
        self.latest = self.helper.release("v2", d.iso(NOW - dt.timedelta(minutes=1)), 200)

    def observe(self, responses, previous=None, moved=False):
        calls = []
        responses = iter(responses)
        base = "https://api.github.com/repos/" + self.client["github_repo"]
        def api(url, token=None):
            if url == base:
                calls.append("repo")
                changes = {"id": 1} if moved and calls.count("latest") == 2 else {}
                return self.helper.repo(self.client, **changes)
            if url == base + "/releases/latest":
                calls.append("latest")
                value = next(responses)
                if isinstance(value, Exception):
                    raise value
                return value
            if url == base + "/commits/main":
                return {"sha": "a" * 40}
            self.fail(url)
        with patch("time.sleep") as delay:
            record, issues, ok = d.audit_github(self.client, self.previous if previous is None else previous,
                                                None, NOW, api, self.helper.evidence)
        return record, issues, ok, calls, delay.call_count

    def test_recent_official_release_recovers_from_404_or_upload_in_progress(self):
        for first in (None, dict(self.latest, assets=[])):
            with self.subTest(first=first):
                record, issues, ok, calls, waits = self.observe([first, self.latest])
                self.assertTrue(ok, issues)
                self.assertEqual(record["release"]["release_id"], 200)
                self.assertEqual(calls.count("latest"), 2)
                self.assertEqual(waits, 1)
                for idx, step in enumerate(calls):
                    if step == "latest":
                        self.assertEqual((calls[idx - 1], calls[idx + 1]), ("repo", "repo"))

    def test_persistent_gap_and_failed_recheck_keep_the_last_confirmed_version(self):
        for second in (None, TimeoutError("upstream unavailable")):
            with self.subTest(second=second):
                record, _, ok, calls, waits = self.observe([None, second])
                self.assertFalse(ok)
                release = record["release"]
                self.assertEqual(release["state"], "missing")
                self.assertEqual(release["version"], "v1")
                self.assertEqual(release["last_success_at"], self.previous["release"]["last_success_at"])
                self.assertEqual((calls.count("latest"), waits), (2, 1))

    def test_confirmation_cannot_accept_a_reassigned_repo_or_recreated_tag(self):
        record, _, ok, _, _ = self.observe([None, self.latest], moved=True)
        self.assertFalse(ok)
        self.assertEqual(record["source"]["state"], "identity_mismatch")
        recreated = dict(self.latest, id=201)
        record, _, ok, _, _ = self.observe([dict(self.latest, assets=[]), recreated])
        self.assertFalse(ok)
        self.assertEqual(record["release"]["state"], "identity_mismatch")
        self.assertEqual(d.links_for(self.client, record, NOW)[1], "")
        blocked, _, ok, calls, _ = self.observe([recreated], previous=record)
        self.assertFalse(ok)
        self.assertEqual(blocked["release"]["state"], "identity_mismatch")
        self.assertEqual(calls.count("latest"), 1)
        healed, issues, ok, _, _ = self.observe([self.latest], previous=blocked)
        self.assertTrue(ok, issues)
        self.assertEqual(healed["release"]["release_id"], 200)

    def test_stale_or_missing_second_read_cannot_clear_an_observed_upload_gap(self):
        first = dict(self.latest, assets=[])
        stale = self.helper.release("v1", self.previous["release"]["published_at"], 100)
        for second in (None, stale):
            with self.subTest(second=second):
                record, _, ok, _, _ = self.observe([first, second])
                self.assertFalse(ok)
                self.assertEqual(record["release"]["state"], "assets_missing")
                self.assertEqual(record["release"]["observed_version"], "v2")
        new = self.helper.release("v3", d.iso(NOW), 300)
        record, issues, ok, _, _ = self.observe([first, new])
        self.assertTrue(ok, issues)
        self.assertEqual(record["release"]["version"], "v3")

    def test_later_refresh_detects_recreation_of_a_previously_incomplete_release(self):
        first = dict(self.latest, assets=[])
        gap, _, ok, _, _ = self.observe([first, first])
        self.assertFalse(ok)
        record, _, ok, calls, _ = self.observe([dict(self.latest, id=201)], previous=gap)
        self.assertFalse(ok)
        self.assertEqual(record["release"]["state"], "identity_mismatch")
        self.assertEqual(record["release"]["observed_original_release_id"], 200)
        self.assertEqual(calls.count("latest"), 1)

    def test_conflicts_rollbacks_and_unverified_baselines_do_not_get_a_second_vote(self):
        recreated = dict(self.latest, tag_name="v1", assets=[])
        rollback = dict(self.latest, published_at=d.iso(NOW - dt.timedelta(days=4)), assets=[])
        for first, old, expected in ((recreated, self.previous, "identity_mismatch"),
                                     (rollback, self.previous, "rollback"), (None, {}, "missing")):
            with self.subTest(expected=expected):
                record, _, ok, calls, waits = self.observe([first], old)
                self.assertFalse(ok)
                self.assertEqual(record["release"]["state"], expected)
                self.assertEqual((calls.count("latest"), waits), (1, 0))

    def test_renamed_repo_retries_only_its_own_numeric_endpoint_after_redirect_quota(self):
        slug_url = "https://api.github.com/repos/" + self.client["github_repo"]
        numeric_url = "https://api.github.com/repositories/" + str(self.client["official_repo_id"])
        canonical = "new-owner/FlClash"
        base = "https://api.github.com/repos/" + canonical
        for final_url, allowed in ((numeric_url, True), (slug_url, False), (numeric_url + "0", False)):
            with self.subTest(url=final_url):
                urls = []
                def api(url, token):
                    self.assertEqual(token, "test")
                    urls.append(url)
                    if url == slug_url:
                        with urllib.error.HTTPError(final_url, 403, "quota exceeded", {}, None) as error:
                            raise error
                    if url in (base, numeric_url):
                        return self.helper.repo(self.client, full_name=canonical)
                    if url == base + "/releases/latest":
                        return self.latest
                    if url == base + "/commits/main":
                        return {"sha": "a" * 40}
                    self.fail(url)
                record, issues, ok = d.audit_github(self.client, self.previous, "test", NOW, api, self.helper.evidence)
                self.assertEqual(ok, allowed, issues)
                if allowed:
                    self.assertEqual(urls[:2], [slug_url, numeric_url])
                    self.assertEqual(record["source"]["full_name"], canonical)
                    self.assertEqual(record["release"]["release_id"], 200)
                    urls.clear()
                    _, issues, ok = d.audit_github(self.client, record, "test", NOW, api, self.helper.evidence)
                    self.assertTrue(ok, issues)
                    self.assertEqual(urls[0], numeric_url)
                    self.assertNotIn(slug_url, urls)
                else:
                    self.assertEqual(urls, [slug_url])
                    self.assertEqual(record["source"]["observation_state"], "error")

    def test_disappeared_moved_repo_does_not_trust_the_new_owner_of_the_old_name(self):
        client = dict(self.client)
        client.pop("github_discovery", None)
        old = {"source": d.positive_record(None, d.iso(NOW), d.source_scope(client), state="ok",
                                           full_name="new-owner/FlClash", repo_id=client["official_repo_id"])}
        def api(url, token):
            if url == "https://api.github.com/repositories/" + str(client["official_repo_id"]):
                return None
            if url == "https://api.github.com/repos/" + client["github_repo"]:
                return self.helper.repo(client, id=1)
            self.fail(url)

        record, _, ok = d.audit_github(client, old, None, NOW, api, self.helper.evidence)
        self.assertFalse(ok)
        self.assertEqual(record["source"]["state"], "identity_mismatch")
        self.assertEqual(d.links_for(client, record, NOW)[1], "")
