#!/usr/bin/env python3
"""Audit authoritative client sources and deterministically render README.

The directory deliberately separates static, human-reviewed catalog facts from
remote observations. Transient network failures never overwrite a last known
good business fact. Confirmed identity failures suppress unsafe download links.
No active client can automatically fail over to a different fork/product.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

# A file invocation starts in scripts/. The package lives at the repository root.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Keep the established Python entry points available alongside the CLI.
from client_directory.audit import (
    MAX_AUDIT_WORKERS, MAX_DISCOVERY_CANDIDATES, MAX_DISCOVERY_REQUESTS, MAX_DISCOVERY_SECONDS,
    AuditStats, CoreRepoIdentityError, app_store_lookup_url, audit, audit_app_store_core_evidence,
    audit_app_store_pinned_core_evidence, audit_app_store_release, audit_app_store_source,
    audit_core_evidence, audit_github, audit_github_discovery, discovery_source_identity,
    extract_github_repositories, github_candidate_matches, require_release_schema,
    require_repo_schema, usable_release_asset_count, validate_app_store,
)
from client_directory.catalog import (
    CATEGORY_ORDER, DEFAULT_CATALOG, DEFAULT_OBSERVATIONS, DEFAULT_OUTPUT,
    OBSERVATION_VERSION, PLATFORMS, ROOT, atomic_write_text,
    empty_observations, json_text, load_clients, load_observations, read_json, write_json,
)
from client_directory.evidence import (
    DISPLAY_TIMEZONE, EVIDENCE_SCOPE_VERSION, FRESH_DAYS, FUTURE_SKEW, IDENTITY_CONFLICT_STATES,
    MIN_COVERAGE, ObservationError, component_fresh, component_is_scoped, component_positive,
    component_scope, confirmed_github_latest_rollback, core_evidence_scope, derive_health,
    display_date, effective_category, effective_observation_components, expected_observation_components,
    failure_record, github_discovery_scope, health_check, historical_release_scope, iso,
    negative_record, parse_time, positive_record, release_scope, require_not_future,
    scoped_lkg, source_is_confirmed_archived, source_scope, unverified_record, utc_now,
)
from client_directory.report import (
    ACTIVE_DAYS, BLOCKED_TEXT, CATEGORY_TITLES, FORBIDDEN_AUTOMATIC_REPLACEMENTS,
    RECENT_DAYS, STATUS_LABELS, STATUS_RANK, activity_status, component_warning,
    evidence_summary, icon, links_for, markdown_link, platform_summary, render_readme,
    sort_key, status_detail, status_display, validate_readme,
)
from client_directory.transport import (
    MAX_RESPONSE_BYTES, REQUEST_ATTEMPTS, RESPONSE_CHUNK_BYTES, TRANSIENT_HTTP_CODES,
    DiscoveryBudget, DiscoveryBudgetExceeded, read_response, request_json, request_text,
    require_https_metadata_url, require_https_response,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--observations", type=Path, default=DEFAULT_OBSERVATIONS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--audit", action="store_true", help="Refresh authoritative observations before rendering")
    parser.add_argument("--check", action="store_true", help="Fail if the generated README differs from --output")
    parser.add_argument("--health-check", action="store_true", help="Fail if the latest audit contains anomalies")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if len({path.resolve() for path in (args.catalog, args.observations, args.output)}) != 3:
        raise ValueError("Catalog, observations and README must use separate paths")
    clients = load_clients(args.catalog)
    observations = load_observations(args.observations)
    current = utc_now()
    if args.audit:
        stats = AuditStats()
        observations = audit(clients, observations, now=current, stats=stats)
        health = observations["health"]
        summary = [
            f"成功核验 {health['succeeded_last_run']}/{health['attempted_last_run']} 个客户端。",
            f"GitHub 通过 HTTP 304 确认仓库元数据未变 {stats.unchanged_repo_checks} 次。",
        ]
        if stats.incomplete_clients:
            summary.append("未完成核验的客户端：" + "、".join(stats.incomplete_clients) + "。")
        print("\n".join(summary))
        if destination := os.environ.get("GITHUB_STEP_SUMMARY"):
            try:
                with Path(destination).open("a", encoding="utf-8") as handle:
                    handle.write("\n\n".join(summary) + "\n")
            except OSError as exc:
                print(f"Could not write the Actions job summary: {exc}", file=sys.stderr)
    rendered = render_readme(clients, observations, current)
    validate_readme(rendered, clients)
    if args.health_check:
        health_check(clients, observations, current)
    if args.check and (not args.output.exists() or args.output.read_bytes() != rendered.encode("utf-8")):
        print(f"{args.output} is not up to date.", file=sys.stderr)
        return 1
    if args.audit:
        snapshot = json_text(observations)
        atomic_write_text(args.observations, snapshot)
    if not args.check:
        atomic_write_text(args.output, rendered)
    # Compare the pair to this audit, before the workflow can stage it. Rendering
    # again with a later wall clock could cross a freshness or activity boundary.
    if args.audit and (args.observations.read_bytes() != snapshot.encode("utf-8")
                       or args.output.read_bytes() != rendered.encode("utf-8")):
        raise ValueError("Generated files differ from the verified audit snapshot")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
