import datetime as dt
import unittest

from client_directory import evidence


class PersistentFailureTests(unittest.TestCase):
    def setUp(self):
        self.start = dt.datetime(2026, 12, 1, 0, 0, tzinfo=dt.UTC)
        self.clients = [{"id": f"client{i}", "source_type": "github", "official_repo_id": i + 1,
                         "release_source": "manual", "category": "mihomo"} for i in range(25)]
        self.records = {}
        for client in self.clients:
            self.records[client["id"]] = {"source": evidence.positive_record(
                None, evidence.iso(self.start), evidence.source_scope(client), state="ok", repo_id=client["official_repo_id"])}
        self.scope = evidence.source_scope(self.clients[0])

    def fail_at(self, hours):
        now = self.start + dt.timedelta(hours=hours)
        source = self.records["client0"]["source"]
        updated = evidence.failure_record(source, evidence.iso(now), "timed out", self.scope)
        self.records["client0"]["source"] = updated
        health = evidence.derive_health(self.clients, {"clients": self.records}, now)
        return updated, health

    def test_consecutive_failures_surface_at_high_coverage_and_clear_on_recovery(self):
        for hours in (1, 7):
            _, health = self.fail_at(hours)
            self.assertEqual(health["coverage"], 0.96)
            self.assertEqual(health["anomalies"], [])
        record, health = self.fail_at(13)
        self.assertEqual(record["consecutive_failures"], 3)
        self.assertEqual(record["last_success_at"], evidence.iso(self.start))
        self.assertEqual(health["coverage"], 0.96)
        self.assertEqual(len(health["anomalies"]), 1)
        self.assertIn("client0: source failed 3 consecutive", health["anomalies"][0])
        recovery = self.start + dt.timedelta(hours=14)
        with self.assertRaisesRegex(ValueError, "client0: source"):
            evidence.health_check(self.clients, {"clients": self.records}, recovery)
        self.records["client0"]["source"] = evidence.positive_record(
            record, evidence.iso(recovery), self.scope, state="ok", repo_id=1)
        self.assertNotIn("first_error_at", self.records["client0"]["source"])
        evidence.health_check(self.clients, {"clients": self.records}, recovery)
        again, health = self.fail_at(15)
        self.assertEqual(again["consecutive_failures"], 1)
        self.assertEqual(health["anomalies"], [])

    def test_manual_repeats_do_not_advance_elapsed_time_or_double_count_a_timestamp(self):
        for hours in (1, 1, 1.1, 1.2):
            record, health = self.fail_at(hours)
            self.assertEqual(health["anomalies"], [])
        self.assertEqual(record["consecutive_failures"], 3)
        later = self.start + dt.timedelta(hours=22)
        # Merely checking the old snapshot again does not prolong the observed outage.
        evidence.health_check(self.clients, {"clients": self.records}, later)

    def test_older_snapshots_use_observed_times_and_new_scope_starts_its_own_streak(self):
        first, _ = self.fail_at(1)
        first.pop("first_error_at")  # Existing version 2 record.
        first["consecutive_failures"] = 8
        migrated, health = self.fail_at(2)
        self.assertEqual(migrated["first_error_at"], first["last_error_at"])
        self.assertEqual(health["anomalies"], [])
        fresh_scope = evidence.failure_record(migrated, migrated["last_error_at"], "temporary", "new-scope")
        self.assertEqual(fresh_scope["first_error_at"], fresh_scope["last_error_at"])
        self.assertEqual(fresh_scope["consecutive_failures"], 1)
        unverified = evidence.unverified_record(migrated, migrated["last_error_at"], self.scope, "region_missing")
        self.assertNotIn("first_error_at", unverified)
        after = evidence.failure_record(unverified, evidence.iso(self.start + dt.timedelta(hours=13)), "temporary", self.scope)
        self.assertEqual(after["consecutive_failures"], 1)

    def test_invalid_count_or_future_timestamp_restarts_the_streak(self):
        record, _ = self.fail_at(1)
        for patch in ({"consecutive_failures": True}, {"consecutive_failures": "3"},
                      {"first_error_at": evidence.iso(self.start + dt.timedelta(days=2))},
                      {"last_error_at": evidence.iso(self.start + dt.timedelta(days=2))}):
            with self.subTest(patch=patch):
                new = evidence.failure_record({**record, **patch}, evidence.iso(self.start + dt.timedelta(hours=2)), "temporary", self.scope)
                self.assertEqual(new["consecutive_failures"], 1)
                self.assertEqual(new["first_error_at"], new["last_error_at"])
