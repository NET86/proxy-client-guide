import io
import json
import unittest
from email.utils import formatdate
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler

from client_directory import transport as http

REPO = "https://api.github.com/repos/example/client"
NUMERIC = "https://api.github.com/repositories/42"


def response(url, repo_id=42, tag='"first"', *, payload=None, **headers):
    result = io.BytesIO(json.dumps({"id": repo_id} if payload is None else payload).encode())
    result.url = url
    result.status = 200
    result.headers = {"ETag": tag, **headers}
    return result


def error(url, code, **headers):
    return HTTPError(url, code, "fixture", headers, None)


class RepositorySessionTests(unittest.TestCase):
    def setUp(self):
        self.session = http.GitHubAuditSession("fixture")

    def test_every_check_is_online_and_304_returns_independent_verified_data(self):
        for url in (REPO, NUMERIC):
            with self.subTest(url=url):
                budget = http.DiscoveryBudget(4, 10)
                replies = [response(url), error(url, 304), response(url, 43, 'W/"next"'), error(url, 304, ETag='"next"')]
                with patch.object(http, "_open_request", side_effect=replies) as send:
                    first = self.session(url, "fixture", budget=budget)
                    first["id"] = 100
                    ids = [self.session(url, "fixture", budget=budget)["id"] for _ in range(3)]
                self.assertEqual(ids, [42, 43, 43])
                self.assertEqual(budget.attempts, 4)
                requests = [call.args[0] for call in send.call_args_list]
                self.assertEqual([r.get_header("If-none-match") for r in requests], [None, '"first"', '"first"', 'W/"next"'])
                redirected = HTTPRedirectHandler().redirect_request(requests[1], None, 302, "", {}, NUMERIC)
                self.assertIsNone(redirected.get_header("If-none-match"))
                self.assertIsNone(redirected.get_header("Authorization"))
        self.assertEqual(self.session.not_modified, 4)

    def test_cache_scope_excludes_other_credentials_endpoints_and_runs(self):
        for url in (REPO + "/releases/latest", REPO + "/commits/main", REPO + "?view=1", "https://itunes.apple.com/lookup"):
            with self.subTest(url=url), patch.object(http, "_open_request", side_effect=[response(url), response(url)]) as send:
                for _ in range(2):
                    self.session(url, "fixture")
                self.assertIsNone(send.call_args.args[0].get_header("If-none-match"))
        with patch.object(http, "_open_request", side_effect=[response(REPO) for _ in range(4)]) as send:
            self.session(REPO, "fixture")
            self.session(REPO, "other-fixture")
            self.session(REPO)
            http.GitHubAuditSession("fixture")(REPO, "fixture")
        self.assertTrue(all(call.args[0].get_header("If-none-match") is None for call in send.call_args_list))

    def test_redirects_unusable_validators_and_cache_control_force_full_reads(self):
        for first in (response(NUMERIC), response(REPO, tag="invalid"), response(REPO, Vary="*"),
                      response(REPO, **{"Cache-Control": "private, no-store"})):
            with self.subTest(headers=first.headers):
                session = http.GitHubAuditSession("fixture")
                with patch.object(http, "_open_request", side_effect=[first, error(REPO, 304)]) as send:
                    session(REPO, "fixture")
                    with self.assertRaises(HTTPError):
                        session(REPO, "fixture")
                self.assertIsNone(send.call_args.args[0].get_header("If-none-match"))

    def test_error_missing_partial_or_conflicting_validation_cannot_renew_cache(self):
        partial = response(REPO)
        partial.status = 206
        for second in (error(REPO, 403), error(REPO, 404), error(NUMERIC, 304),
                       error(REPO, 304, ETag='"different"'), partial):
            with self.subTest(second=second):
                session = http.GitHubAuditSession("fixture")
                with patch.object(http, "_open_request", side_effect=[response(REPO), second, response(REPO, 43)]) as send:
                    session(REPO, "fixture")
                    if getattr(second, "code", None) == 404:
                        self.assertIsNone(session(REPO, "fixture"))
                    else:
                        with self.assertRaises((HTTPError, http.ObservationError)):
                            session(REPO, "fixture")
                    self.assertEqual(session(REPO, "fixture")["id"], 43)
                self.assertIsNone(send.call_args.args[0].get_header("If-none-match"))
                self.assertEqual(session.not_modified, 0)

    def test_long_quota_wait_applies_to_other_authenticated_calls_and_expires(self):
        clock = [100.0]
        store = "https://itunes.apple.com/lookup"
        replies = [error(REPO, 429, **{"Retry-After": "120"}), response(store), response(NUMERIC)]
        with patch.object(http.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(http.time, "sleep") as sleep, patch.object(http, "_open_request", side_effect=replies) as send:
            with self.assertRaises(HTTPError):
                self.session(REPO, "fixture")
            with self.assertRaisesRegex(OSError, "rate limit"):
                self.session(NUMERIC, "fixture")
            self.assertEqual(self.session(store)["id"], 42)
            clock[0] += 120
            self.assertEqual(self.session(NUMERIC, "fixture")["id"], 42)
        self.assertEqual(send.call_count, 3)
        sleep.assert_not_called()

    def test_short_server_wait_respects_seconds_dates_and_quota_reset(self):
        now = 1_800_000_000.0
        clock = [now]
        def current_time():
            return clock[0]
        def sleep(seconds):
            clock[0] += seconds
        for code, headers, wait in (
            (503, {"Retry-After": "3"}, 3.0),
            (503, {"Retry-After": formatdate(now + 2, usegmt=True)}, 2.0),
            (403, {"Retry-After": "1", "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(now) + 4)}, 4.0),
        ):
            clock[0] = now
            with self.subTest(code=code, headers=headers), patch.object(http.time, "time", side_effect=current_time), \
                 patch.object(http.time, "monotonic", side_effect=current_time), \
                 patch.object(http.time, "sleep", side_effect=sleep) as waited, \
                 patch.object(http, "_open_request", side_effect=[error(REPO, code, **headers), response(REPO)]) as send:
                self.assertEqual(self.session(REPO, "fixture")["id"], 42)
            waited.assert_called_once_with(wait)
            self.assertEqual(send.call_count, 2)

    def test_permission_failure_and_wait_exceeding_discovery_deadline_do_not_retry(self):
        for err in (error(REPO, 403), error(REPO, 503, **{"Retry-After": "4"})):
            with self.subTest(err=err), patch.object(http, "_open_request", side_effect=err) as send, \
                 patch.object(http.time, "sleep") as sleep:
                with self.assertRaises(HTTPError):
                    self.session(REPO, "fixture", budget=http.DiscoveryBudget(10, 2))
                send.assert_called_once()
                sleep.assert_not_called()

    def test_anonymous_redirect_quota_does_not_block_authenticated_numeric_lookup(self):
        replies = [error(NUMERIC, 403, **{"X-RateLimit-Remaining": "0"}), response(NUMERIC)]
        with patch.object(http, "_open_request", side_effect=replies) as send:
            with self.assertRaises(HTTPError):
                self.session(REPO, "fixture")
            self.assertEqual(self.session(NUMERIC, "fixture")["id"], 42)
        self.assertEqual(send.call_count, 2)

    def test_full_audit_revalidates_all_fences_and_observes_a_changed_identity(self):
        import test_directory as fixtures

        from client_directory import audit
        helper = fixtures.AuditTests()
        client = {"id": "sample", "name": "Sample", "category": "mihomo", "source_type": "github",
                  "github_repo": "example/client", "official_repo_id": 42, "download_url": "https://github.com/example/client/releases"}
        def observe(use_etag, change):
            read_release = False
            def opener(req, **kwargs):
                nonlocal read_release
                if req.full_url == REPO + "/releases/latest":
                    self.assertIsNone(req.get_header("If-none-match"))
                    read_release = True
                    return response(req.full_url, payload=helper.release())
                self.assertEqual(req.full_url, REPO)
                changed = change and read_release
                tag = '"second"' if changed else '"first"'
                if use_etag and req.get_header("If-none-match") == tag:
                    raise error(REPO, 304, ETag=tag)
                return response(REPO, tag=tag if use_etag else "", payload=helper.repo(client, id=43 if changed else 42))
            stats = audit.AuditStats()
            with patch.dict(audit.os.environ, {"GITHUB_TOKEN": "fixture"}), patch.object(http, "_open_request", side_effect=opener) as send:
                snapshot = audit.audit([client], {"clients": {}}, now=fixtures.NOW, stats=stats)
            self.assertEqual(send.call_count, 4)
            return snapshot, stats
        full, full_stats = observe(False, False)
        conditional, stats = observe(True, False)
        self.assertEqual(full, conditional)
        self.assertEqual((full_stats.unchanged_repo_checks, stats.unchanged_repo_checks), (0, 2))
        conflicted, stats = observe(True, True)
        record = conflicted["clients"]["sample"]
        self.assertEqual(record["source"]["state"], "identity_mismatch")
        self.assertEqual(fixtures.d.links_for(client, record), ("", ""))
        self.assertEqual(stats.incomplete_clients, ["sample"])
