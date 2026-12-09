"""Scope, lifetime and health of persisted directory observations."""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
from typing import Any

from .packages import saved_examples_match

FRESH_DAYS = 7
MIN_COVERAGE = 0.95
PERSISTENT_ERROR_COUNT = 3
PERSISTENT_ERROR_SPAN = dt.timedelta(hours=12)

IDENTITY_CONFLICT_STATES = {"identity_mismatch", "asset_mismatch"}

EVIDENCE_SCOPE_VERSION = 1
FUTURE_SKEW = dt.timedelta(minutes=5)
# This directory displays modern Beijing dates, not historical IANA transitions.
DISPLAY_TIMEZONE = dt.timezone(dt.timedelta(hours=8), name="UTC+08:00")


def display_date(value: dt.datetime) -> dt.date:
    try:
        return value.astimezone(DISPLAY_TIMEZONE).date()
    except (ValueError, OverflowError):
        # Display conversion must not abort an otherwise scoped component audit.
        return value.date()


class ObservationError(RuntimeError):
    pass


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso(value: dt.datetime | None = None) -> str:
    return (value or utc_now()).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_time(value: object) -> dt.datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        if len(value) == 10:
            parsed = dt.datetime.combine(dt.date.fromisoformat(value), dt.time.min, tzinfo=dt.timezone.utc)
        else:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def require_not_future(value: object, now: dt.datetime, label: str) -> dt.datetime:
    parsed = parse_time(value)
    if parsed is None:
        raise ObservationError(f"{label} timestamp schema changed")
    if parsed > now + FUTURE_SKEW:
        raise ObservationError(f"{label} timestamp is implausibly in the future")
    return parsed


def _scope_hash(payload: dict[str, Any]) -> str:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()


def source_scope(client: dict[str, Any]) -> str:
    source_type = client["source_type"]
    payload: dict[str, Any] = {"v": EVIDENCE_SCOPE_VERSION, "component": "source", "source_type": source_type}
    if source_type == "github":
        payload.update(official_repo_id=client["official_repo_id"])
        if "historical_source_owner_id" in client:
            payload["historical_source_owner_id"] = client["historical_source_owner_id"]
        if client.get("github_discovery"):
            payload["github_discovery"] = client["github_discovery"]
    elif source_type == "winget_history":
        payload["winget_history"] = client["winget_history"]
    elif source_type == "app_store":
        payload.update(app_store_id=str(client["app_store_id"]), app_store_seller=client["app_store_seller"])
    else:
        payload.update(repository_url=client.get("repository_url", ""))
    return _scope_hash(payload)


def release_scope(client: dict[str, Any]) -> str:
    release_source = client.get("release_source", client["source_type"])
    payload: dict[str, Any] = {
        "v": EVIDENCE_SCOPE_VERSION,
        "component": "release",
        "release_source": release_source,
        "source_scope": source_scope(client),
        "download_url": client.get("download_url", ""),
    }
    if release_source == "app_store":
        payload.update(app_store_id=str(client["app_store_id"]), app_store_seller=client["app_store_seller"])
    if client.get("download_page_url"):
        payload["download_page_url"] = client["download_page_url"]
    return _scope_hash(payload)


def historical_release_scope(client: dict[str, Any]) -> str:
    payload = {
        "v": EVIDENCE_SCOPE_VERSION,
        "component": "historical_release",
        "source_scope": source_scope(client),
        "download_url": client.get("download_url", ""),
        "history": client["historical_release"],
    }
    if client.get("download_page_url"):
        payload["download_page_url"] = client["download_page_url"]
    return _scope_hash(payload)


def release_packages_scope(client: dict[str, Any], release: dict[str, Any]) -> str:
    return _scope_hash({"release": release_scope(client), "repo_id": release.get("repo_id"),
                        "release_id": release.get("release_id"), "version": release.get("version"),
                        "package_patterns": client["release_packages"]})


def verified_package_labels(client: dict[str, Any], release: dict[str, Any]) -> tuple[str, ...]:
    rules = client.get("release_packages")
    if (not rules or release.get("package_scope") != release_packages_scope(client, release)
            or not saved_examples_match(release, rules)):
        return ()
    return tuple(label for label in rules if label in release["package_examples"])


def core_evidence_scope(client: dict[str, Any]) -> str:
    payload = {
        "v": EVIDENCE_SCOPE_VERSION,
        "component": "core_evidence",
        "source_scope": source_scope(client),
        "core": client.get("core", ""),
        "evidence": client.get("core_evidence", []),
    }
    if client.get("app_store_core_patterns"):
        payload["app_store_core_patterns"] = client["app_store_core_patterns"]
    if client.get("app_store_core_repo"):
        payload["app_store_core_repo"] = client["app_store_core_repo"]
    if any("tauri_bundle" in item or "wiki_core_list" in item for item in client.get("core_evidence", [])):
        payload["category"] = client["category"]
    return _scope_hash(payload)


def github_discovery_scope(client: dict[str, Any]) -> str:
    return _scope_hash(
        {
            "v": EVIDENCE_SCOPE_VERSION,
            "component": "github_discovery",
            "source_scope": source_scope(client),
            "config": client.get("github_discovery", {}),
        }
    )


def component_scope(client: dict[str, Any], component: str) -> str:
    if component == "source":
        return source_scope(client)
    if component == "release":
        return release_scope(client)
    if component == "historical_release":
        return historical_release_scope(client)
    if component == "core_evidence":
        return core_evidence_scope(client)
    if component == "github_discovery":
        return github_discovery_scope(client)
    raise ValueError(f"unknown evidence component: {component}")


def scoped_lkg(old: dict[str, Any] | None, scope: str) -> dict[str, Any]:
    if not isinstance(old, dict) or old.get("scope") != scope:
        return {}
    return copy.deepcopy(old)


RECORD_META_KEYS = {
    "observation_state",
    "observed_at",
    "last_success_at",
    "consecutive_failures",
    "last_error_at",
    "first_error_at",
    "error",
    "unverified_reason",
}


def _business_snapshot(record: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in record.items()
        if key not in RECORD_META_KEYS and not key.startswith("observed_")
    }


def _clear_observation_diagnostics(record: dict[str, Any]) -> None:
    for key in list(record):
        if key.startswith("observed_") and key != "observed_at":
            record.pop(key, None)
    for key in ("first_error_at", "last_error_at", "error", "unverified_reason"):
        record.pop(key, None)


def failure_record(old: dict[str, Any] | None, stamp: str, error: str, scope: str) -> dict[str, Any]:
    record = scoped_lkg(old, scope)
    last = parse_time(record.get("last_error_at"))
    # Older snapshots can establish a streak starting at their most recent failure.
    first = parse_time(record.get("first_error_at")) or last
    count = record.get("consecutive_failures")
    current = parse_time(stamp)
    continuing = (record.get("observation_state") == "error" and type(count) is int and count > 0
                  and first is not None and last is not None and current is not None and first <= last <= current)
    record.setdefault("state", "unknown")
    record["scope"] = scope
    record["observation_state"] = "error"
    record["first_error_at"] = iso(first) if continuing else stamp
    record["last_error_at"] = stamp
    record["error"] = error
    record["consecutive_failures"] = count + int(last < current) if continuing else 1
    return record


def positive_record(old: dict[str, Any] | None, stamp: str, scope: str, **fields: Any) -> dict[str, Any]:
    record = scoped_lkg(old, scope)
    previous_business = _business_snapshot(record)
    previous_observation_state = record.get("observation_state")
    previous_success = parse_time(record.get("last_success_at"))
    current_stamp = parse_time(stamp)

    _clear_observation_diagnostics(record)
    record.update(fields)
    record["scope"] = scope
    current_business = _business_snapshot(record)
    same_business = previous_business == current_business
    same_day = bool(
        previous_success
        and current_stamp
        and previous_success <= current_stamp
        and display_date(previous_success) == display_date(current_stamp)
    )
    recovered = previous_observation_state in {"error", "unverified", "verified_negative"}

    record["observation_state"] = "fresh"
    record["consecutive_failures"] = 0
    if not (same_business and same_day and not recovered):
        record["last_success_at"] = stamp
    if not same_business or recovered:
        record["observed_at"] = stamp
    return record


def negative_record(old: dict[str, Any] | None, stamp: str, scope: str, state: str, **observed: Any) -> dict[str, Any]:
    record = scoped_lkg(old, scope)
    # Absence or rollback is not evidence that a known identity conflict healed.
    if record.get("state") in IDENTITY_CONFLICT_STATES and state not in IDENTITY_CONFLICT_STATES:
        diagnostics = {key: value for key, value in record.items() if key.startswith("observed_") and key != "observed_at"}
        observed = {**diagnostics, **observed, "observed_state": state}
        state = record["state"]
    _clear_observation_diagnostics(record)
    record["scope"] = scope
    record["state"] = state
    record["observation_state"] = "verified_negative"
    record["observed_at"] = stamp
    record["consecutive_failures"] = 0
    record.update(observed)
    return record


def confirmed_github_latest_rollback(
    previous: dict[str, Any],
    version: str,
    published: dt.datetime,
    release_id: int,
) -> bool:
    """Accept an older official GitHub Latest only after the same rollback is seen twice."""
    return (
        previous.get("state") == "rollback"
        and previous.get("observation_state") == "verified_negative"
        and previous.get("version") != version
        and type(previous.get("release_id")) is int
        and previous.get("release_id") != release_id
        and previous.get("observed_version") == version
        and parse_time(previous.get("observed_published_at")) == published
        and previous.get("observed_release_id") == release_id
    )


def unverified_record(old: dict[str, Any] | None, stamp: str, scope: str, reason: str) -> dict[str, Any]:
    record = scoped_lkg(old, scope)
    record.setdefault("state", "unknown")
    record["scope"] = scope
    record["observation_state"] = "unverified"
    record["observed_at"] = stamp
    record["unverified_reason"] = reason
    record.pop("first_error_at", None)
    record["consecutive_failures"] = 0
    return record


def expected_observation_components(client: dict[str, Any]) -> tuple[str, ...]:
    if client["source_type"] == "manual":
        return ()
    components = ["source"]
    if client.get("historical_release"):
        components.append("historical_release")
    elif client.get("release_source", client["source_type"]) in {"github", "app_store"}:
        components.append("release")
    if client.get("core_evidence") or client.get("app_store_core_patterns"):
        components.append("core_evidence")
    return tuple(components)


def scoped_component(client: dict[str, Any], record: dict[str, Any], name: str) -> dict[str, Any]:
    """Read only evidence belonging to this catalog configuration."""
    component = record.get(name)
    if isinstance(component, dict) and component.get("scope") == component_scope(client, name):
        if name == "source" and positive_state(name, component.get("state")):
            if client.get("source_type") == "winget_history" and (
                    component.get("state") != "ok" or component.get("manifest") != client["winget_history"]):
                return {}
            if "historical_source_owner_id" in client and (
                    component.get("repo_id") != client["official_repo_id"]
                    or component.get("owner_id") != client["historical_source_owner_id"]):
                return {}
        # A stricter package policy requires fresh evidence. Its release ID still
        # belongs to the same repository and must continue to guard against tag reuse.
        if name == "release" and client.get("release_packages") and component.get("state") == "ok":
            if not verified_package_labels(client, component):
                return {}
            source = record.get("source")
            if (isinstance(source, dict) and source.get("state") in {"ok", "archived"}
                    and source.get("scope") == source_scope(client)):
                if type(source.get("repo_id")) is not int or source["repo_id"] != component["repo_id"]:
                    return {}
        return component
    return {}


def component_is_scoped(client: dict[str, Any], record: dict[str, Any], component_name: str) -> bool:
    return bool(scoped_component(client, record, component_name))


def fresh_timestamp(last_success: dt.datetime | None, now: dt.datetime) -> bool:
    return last_success is not None and dt.timedelta(0) <= now - last_success < dt.timedelta(days=FRESH_DAYS)


def component_fresh(client: dict[str, Any], record: dict[str, Any], component_name: str, now: dt.datetime) -> bool:
    component = scoped_component(client, record, component_name)
    return fresh_timestamp(parse_time(component.get("last_success_at")), now)


def positive_state(name: str, state: object) -> bool:
    return state == "ok" or (name == "source" and state == "archived")


def component_positive(client: dict[str, Any], record: dict[str, Any], component_name: str) -> bool:
    return positive_state(component_name, scoped_component(client, record, component_name).get("state"))


def source_is_confirmed_archived(client: dict[str, Any], record: dict[str, Any]) -> bool:
    if client.get("source_type") != "github" or client.get("category") == "legacy":
        return False
    source = scoped_component(client, record, "source")
    confirmed = source.get("confirmed_archived")
    return confirmed if type(confirmed) is bool else source.get("state") == "archived"


def effective_category(client: dict[str, Any], record: dict[str, Any]) -> str:
    if client["category"] == "legacy" or source_is_confirmed_archived(client, record):
        return "legacy"
    return client["category"]


def effective_observation_components(client: dict[str, Any], record: dict[str, Any]) -> tuple[str, ...]:
    if source_is_confirmed_archived(client, record):
        # Archiving retires release/core freshness requirements, not known
        # identity conflicts in download evidence that we still expose.
        return tuple(
            name for name in expected_observation_components(client)
            if name == "source" or (
                component_is_scoped(client, record, name)
                and record[name].get("state") in IDENTITY_CONFLICT_STATES
            )
        )
    return expected_observation_components(client)


def derive_health(clients: list[dict[str, Any]], observations: dict[str, Any], now: dt.datetime | None = None) -> dict[str, Any]:
    current = now or utc_now()
    records = observations.get("clients", {}) if isinstance(observations.get("clients"), dict) else {}
    remote_clients = [client for client in clients if client["source_type"] != "manual"]
    succeeded = 0
    anomalies: list[str] = []
    for client in remote_clients:
        cid = client["id"]
        record = records.get(cid, {}) if isinstance(records.get(cid, {}), dict) else {}
        all_current = True
        for component_name in effective_observation_components(client, record):
            component = scoped_component(client, record, component_name)
            if not component:
                anomalies.append(f"{cid}: {component_name} evidence missing, invalid or scope mismatch")
                all_current = False
                continue
            state = component.get("state")
            # LKG retention is not proof this run observed the upstream.
            if component.get("observation_state") == "error":
                all_current = False
                first = parse_time(component.get("first_error_at"))
                last = parse_time(component.get("last_error_at"))
                count = component.get("consecutive_failures")
                if (type(count) is int and count >= PERSISTENT_ERROR_COUNT and first and last
                        and last <= current and last - first >= PERSISTENT_ERROR_SPAN):
                    anomalies.append(f"{cid}: {component_name} failed {count} consecutive checks over at least 12 hours")
            if not positive_state(component_name, state):
                anomalies.append(f"{cid}: unresolved {component_name} state {state}")
                all_current = False
            if component.get("observation_state") == "unverified":
                anomalies.append(f"{cid}: {component_name} observation unverified: {component.get('unverified_reason', 'unknown')}")
                all_current = False
            last_success = parse_time(component.get("last_success_at"))
            if last_success is not None and last_success > current:
                anomalies.append(f"{cid}: {component_name} last_success_at is in the future")
                all_current = False
            elif not fresh_timestamp(last_success, current):
                anomalies.append(f"{cid}: {component_name} evidence stale or never positively verified")
                all_current = False
        succeeded += int(all_current)
    attempted = len(remote_clients)
    coverage = succeeded / attempted if attempted else 1.0
    if coverage < MIN_COVERAGE:
        anomalies.append(f"audit coverage {succeeded}/{attempted} below {MIN_COVERAGE:.0%}")
    return {
        "attempted": attempted,
        "succeeded": succeeded,
        "coverage": round(coverage, 4),
        "anomalies": sorted(set(anomalies)),
    }


def health_check(clients: list[dict[str, Any]], observations: dict[str, Any], now: dt.datetime | None = None) -> None:
    health = derive_health(clients, observations, now)
    anomalies = health.get("anomalies", [])
    if anomalies:
        raise ValueError("Health anomalies: " + "; ".join(str(item) for item in anomalies))
