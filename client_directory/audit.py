"""Observe official GitHub repositories and App Store listings for the directory."""

from __future__ import annotations

import concurrent.futures
import copy
import datetime as dt
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Callable

from .catalog import OBSERVATION_VERSION, canonical_repository, positive_integer, publishable_version, single_line_label
from .evidence import (
    ObservationError, component_fresh, confirmed_github_latest_rollback, core_evidence_scope,
    derive_health, display_date, failure_record, fresh_timestamp, github_discovery_scope, historical_release_scope,
    iso, negative_record, parse_time, positive_record, release_packages_scope, release_scope, require_not_future,
    scoped_lkg, source_scope, unverified_record, utc_now, verified_package_labels,
)
from .manifests import ManifestMismatch, bundled_cores, declared_module, documented_cores, local_dependency, local_module_url
from .packages import uploaded_package_examples
from .transport import DiscoveryBudget, DiscoveryBudgetExceeded, GitHubAuditSession, request_json, request_text
from .winget import audit_winget_history

MAX_AUDIT_WORKERS = 6
MAX_DISCOVERY_CANDIDATES = 32
MAX_DISCOVERY_REQUESTS = 24
MAX_DISCOVERY_SECONDS = 15.0
RELEASE_RECHECK_SECONDS = 15

GITHUB_REPO_URL_RE = re.compile(
    r"https?://github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)


class CoreRepoIdentityError(ObservationError):
    """A pinned core repository changed identity or became inactive."""


class CoreFileMissing(ObservationError):
    """An identity-checked read returned 404."""


class AmbiguousReleaseAsset(ObservationError):
    """One release assigns a file name or numeric asset ID more than once."""


@dataclass
class AuditStats:
    incomplete_clients: list[str] = field(default_factory=list)
    unchanged_repo_checks: int = 0


def require_repo_schema(value: dict[str, Any]) -> None:
    owner = value.get("owner")
    if not positive_integer(value.get("id")) or not canonical_repository(value.get("full_name")):
        raise ObservationError("GitHub repository schema changed")
    if not isinstance(owner, dict) or not positive_integer(owner.get("id")):
        raise ObservationError("GitHub repository owner schema changed")
    if type(value.get("archived")) is not bool or type(value.get("disabled")) is not bool:
        raise ObservationError("GitHub repository lifecycle schema changed")
    pushed = value.get("pushed_at")
    if pushed is not None and parse_time(pushed) is None:
        raise ObservationError("GitHub repository pushed_at schema changed")


def require_release_schema(value: dict[str, Any]) -> None:
    if not positive_integer(value.get("id")) or not publishable_version(value.get("tag_name")):
        raise ObservationError("GitHub release identity schema changed")
    if parse_time(value.get("published_at")) is None:
        raise ObservationError("GitHub release published_at schema changed")
    if type(value.get("draft")) is not bool or type(value.get("prerelease")) is not bool or not isinstance(value.get("assets"), list):
        raise ObservationError("GitHub release schema incomplete")
    names: set[str] = set()
    ids: set[int] = set()
    for asset in value["assets"]:
        if (
            not isinstance(asset, dict)
            or not positive_integer(asset.get("id"))
            or not single_line_label(asset.get("name"))
            or type(asset.get("size")) is not int or asset["size"] < 0
            or not single_line_label(asset.get("state"))
        ):
            raise ObservationError("GitHub release asset schema changed")
        if asset["name"] in names or asset["id"] in ids:
            raise AmbiguousReleaseAsset("GitHub release repeats an asset name or ID")
        names.add(asset["name"])
        ids.add(asset["id"])


def usable_release_asset_count(value: dict[str, Any]) -> int:
    return sum(1 for asset in value["assets"] if asset["state"] == "uploaded" and asset["size"] > 0)


def original_tag_id(previous: dict[str, Any], tag: str) -> int | None:
    if previous.get("state") == "identity_mismatch" and previous.get("observed_conflict_tag") == tag:
        return previous.get("observed_original_release_id")
    if previous.get("version") == tag:
        return previous.get("release_id")
    if previous.get("state") in {"assets_missing", "rollback"} and previous.get("observed_version") == tag:
        return previous.get("observed_release_id")
    return None


def read_latest_release(
    repo: str, repo_id: int, previous: dict[str, Any], now: dt.datetime, token: str | None,
    request: Callable[..., dict[str, Any] | None], verify_identity: Callable[[], None],
    package_rules: dict[str, str] | None = None,
    previous_labels: tuple[str, ...] = (),
) -> tuple[dict[str, Any] | None, int | None]:
    """Recheck a publication gap once. Both reads are fenced by repository identity."""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    verify_identity()
    first = request(url, token)
    verify_identity()
    if (previous.get("state") != "ok" or previous.get("repo_id") != repo_id
            or type(previous.get("release_id")) is not int or not previous.get("version")
            or type(previous.get("asset_count")) is not int or previous["asset_count"] < 1
            or not fresh_timestamp(parse_time(previous.get("last_success_at")), now)):
        return first, None
    partial = False
    if first is not None:
        require_release_schema(first)
        if first["draft"] or first["prerelease"]:
            return first, None
        if package_rules:
            found = uploaded_package_examples(first, package_rules)
            ready = bool(found)
            partial = (ready and previous.get("observation_state") == "fresh" and first["id"] != previous["release_id"]
                       and bool(set(previous_labels).difference(found)))
        else:
            ready = usable_release_asset_count(first) > 0
        if ready and not partial:
            return first, None
        published = require_not_future(first["published_at"], now, "GitHub release published_at")
        prior_date = parse_time(previous.get("published_at"))
        expected_id = original_tag_id(previous, first["tag_name"])
        if (prior_date and published < prior_date) or (expected_id is not None and first["id"] != expected_id):
            return first, None

    time.sleep(RELEASE_RECHECK_SECONDS)
    verify_identity()
    try:
        second = request(url, token)
        if second is not None:
            require_release_schema(second)
    except (OSError, ValueError, ObservationError):
        if partial:
            raise
        # An unavailable recheck cannot erase an already observed full publication gap.
        second = first
    finally:
        verify_identity()
    if first is not None:
        if second is None:
            return (None if partial else first), None
        if first["tag_name"] == second["tag_name"]:
            return second, first["id"]
        # A stale replica serving an older complete release cannot clear the upload gap.
        if parse_time(second["published_at"]) <= published or first["id"] == second["id"]:
            if partial:
                raise ObservationError("GitHub Latest changed during the package recheck")
            return first, None
    return second, None


def app_store_lookup_url(app_id: str, now: dt.datetime) -> str:
    nonce = now.strftime("%Y%m%d%H%M%S%f")
    return f"https://itunes.apple.com/lookup?id={app_id}&country=us&cache_bust={nonce}"


def validate_app_store(value: dict[str, Any]) -> dict[str, Any] | None:
    count, entries = value.get("resultCount"), value.get("results")
    if type(count) is not int or not isinstance(entries, list):
        raise ObservationError("App Store response schema changed")
    if count != len(entries) or count not in (0, 1):
        raise ObservationError("App Store single-app lookup returned an inconsistent result set")
    if count == 0:
        return None
    first = entries[0]
    if not isinstance(first, dict):
        raise ObservationError("App Store result schema changed")
    if not positive_integer(first.get("trackId")) or not single_line_label(first.get("sellerName")):
        raise ObservationError("App Store identity schema changed")
    if not publishable_version(first.get("version")) or parse_time(first.get("currentVersionReleaseDate")) is None:
        raise ObservationError("App Store release schema changed")
    return first


def lookup_app(client: dict[str, Any], now: dt.datetime, request: Callable[..., dict[str, Any] | None]) -> dict[str, Any] | None:
    payload = request(app_store_lookup_url(client["app_store_id"], now), None)
    if payload is None:
        raise ObservationError("App Store lookup returned no JSON")
    return validate_app_store(payload)


def store_release_record(
    client: dict[str, Any], previous: dict[str, Any] | None, scope: str, stamp: str,
    entry: dict[str, Any], published: dt.datetime,
) -> tuple[dict[str, Any], list[str], bool]:
    previous_published = parse_time(scoped_lkg(previous, scope).get("published_at"))
    if previous_published and published < previous_published:
        record = negative_record(previous, stamp, scope, "rollback", observed_version=entry["version"],
                                 observed_published_at=iso(published))
        return record, [f"{client['id']}: App Store release timestamp moved backwards"], False
    record = positive_record(previous, stamp, scope, state="ok", version=entry["version"],
                             published_at=iso(published), seller=entry["sellerName"], track_id=entry["trackId"])
    return record, [], True


def audit_app_store_release(
    client: dict[str, Any],
    old: dict[str, Any],
    now: dt.datetime,
    request: Callable[..., dict[str, Any] | None],
) -> tuple[dict[str, Any], list[str], bool]:
    stamp = iso(now)
    previous = old.get("release") if isinstance(old, dict) else None
    scope = release_scope(client)
    try:
        entry = lookup_app(client, now, request)
        if entry is None:
            record = unverified_record(previous, stamp, scope, "region_missing")
            return record, [f"{client['id']}: US App Store lookup returned no app"], False
        if entry["trackId"] != int(client["app_store_id"]) or entry["sellerName"] != client["app_store_seller"]:
            record = negative_record(
                previous,
                stamp,
                scope,
                "identity_mismatch",
                observed_track_id=entry["trackId"],
                observed_seller=entry["sellerName"],
            )
            return record, [f"{client['id']}: App Store publisher identity changed"], False
        published = require_not_future(entry["currentVersionReleaseDate"], now, "App Store release")
        return store_release_record(client, previous, scope, stamp, entry, published)
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, ObservationError, ValueError) as exc:
        return failure_record(previous, stamp, str(exc), scope), [], False


def core_url_resolver(
    request: Callable[..., dict[str, Any] | None],
    token: str | None,
    required_repo: str | None = None,
) -> Callable[[str], str]:
    """Resolve immutable content URLs once per repository/ref within one audit."""
    prefix = "https://raw.githubusercontent.com/"
    resolved: dict[tuple[str, str], str] = {}

    def resolve(url: str) -> str:
        if not url.casefold().startswith(prefix) or url.casefold().startswith(prefix + "wiki/"):
            if required_repo is not None:
                raise ObservationError("core evidence URL escaped pinned repository")
            return url  # Wikis and external pages only carry a content digest.
        parts = url[len(prefix):].split("/", 3)
        if len(parts) != 4 or not all(parts):
            raise ObservationError("core evidence URL lacks a repository, revision or path")
        owner, name, ref, path = parts
        repo = f"{owner}/{name}"
        if required_repo is not None and repo.casefold() != required_repo.casefold():
            raise ObservationError("core evidence URL escaped pinned repository")
        if not canonical_repository(repo) or ".." in path.split("/"):
            raise ObservationError("invalid core repository or path")
        if re.fullmatch(r"[0-9a-fA-F]{40}", ref):
            sha = ref.lower()
        else:
            key = (repo.casefold(), ref)
            if key not in resolved:
                revision = urllib.parse.quote(urllib.parse.unquote(ref), safe="")
                commit = request(f"https://api.github.com/repos/{repo}/commits/{revision}", token)
                sha = commit.get("sha") if isinstance(commit, dict) else None
                if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
                    raise ObservationError("core evidence revision could not be resolved to a commit")
                resolved[key] = sha.lower()
            sha = resolved[key]
        return f"{prefix}{repo}/{sha}/{path}"

    return resolve


def audit_core_evidence(
    client: dict[str, Any],
    old: dict[str, Any],
    now: dt.datetime,
    fetch_text: Callable[[str], str | None],
    canonical_repo: str | None = None,
    canonical_repo_id: int | None = None,
    verify_identity: Callable[[], None] | None = None,
    resolve_evidence_url: Callable[[str], str] | None = None,
    verify_external: Callable[[str, int], None] | None = None,
    fetch_gitlink: Callable[[str], dict[str, Any] | None] | None = None,
) -> tuple[dict[str, Any] | None, list[str], bool]:
    evidence = client.get("core_evidence", [])
    if not evidence:
        return None, [], True
    stamp = iso(now)
    previous = old.get("core_evidence") if isinstance(old, dict) else None
    if canonical_repo_id is not None:
        previous_source = old.get("source") if isinstance(old, dict) else None
        previous_source = scoped_lkg(previous_source, source_scope(client))
        previous_repo_id = previous.get("repo_id") if isinstance(previous, dict) else None
        if type(previous_repo_id) is not int:
            previous_repo_id = previous_source.get("repo_id")
        if type(previous_repo_id) is int and previous_repo_id != canonical_repo_id:
            previous = None
    scope = core_evidence_scope(client)
    snapshots: list[dict[str, Any]] = []
    identity_fields: dict[str, Any] = {}
    if canonical_repo_id is not None:
        identity_fields["repo_id"] = canonical_repo_id
    if canonical_repo is not None:
        identity_fields["repo_full_name"] = canonical_repo
    configured_repo = client.get("github_repo") or client.get("app_store_core_repo", {}).get("repository")
    observed: dict[str, Any] = {}
    diagnostics: dict[str, Any] = {}
    derived: dict[str, Any] = {}

    def check_identity(url: str, external_id: int | None) -> None:
        if verify_identity is not None:
            verify_identity()
        if external_id is not None:
            if verify_external is None:
                raise ObservationError("external core evidence requires a repository identity check")
            repository = "/".join(urllib.parse.urlsplit(url).path.strip("/").split("/")[:2])
            verify_external(repository, external_id)

    def read(url: str, external_id: int | None = None) -> str:
        nonlocal observed
        check_identity(url, external_id)
        if resolve_evidence_url is not None:
            url = resolve_evidence_url(url)
        text = fetch_text(url)
        check_identity(url, external_id)
        observed = {"url": url}
        if external_id is not None:
            observed["repo_id"] = external_id
        if text is None:
            raise CoreFileMissing()
        observed["sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        snapshots.append(observed)
        return text

    def read_local_module(target: str, item: dict[str, Any]) -> str:
        nonlocal observed
        external_id = item.get("external_repo_id")
        pin = item.get("submodule_repo")
        if pin is None:
            return read(target, external_id)
        if fetch_gitlink is None:
            raise ObservationError("submodule evidence requires an immutable Git tree entry")
        owner, name, revision, path = urllib.parse.urlsplit(target).path.strip("/").split("/", 3)
        directory = path.rpartition("/")[0]
        if not directory:
            raise ManifestMismatch("repository root cannot be its own submodule")
        api = f"https://api.github.com/repos/{owner}/{name}/contents/{directory}?ref={revision}"
        check_identity(target, external_id)
        entry = fetch_gitlink(api)
        check_identity(target, external_id)
        observed = {"url": api}
        if entry is None:
            raise CoreFileMissing()
        git_url, commit = entry.get("submodule_git_url"), entry.get("sha")
        if (entry.get("type") != "submodule" or entry.get("path") != directory
                or not isinstance(git_url, str) or not isinstance(commit, str)
                or git_url.removesuffix(".git").casefold() != f"https://github.com/{pin['repository']}".casefold()
                or not re.fullmatch(r"[0-9a-fA-F]{40}", commit)):
            raise ManifestMismatch("local replacement does not point to the approved submodule and commit")
        text = read(f"https://raw.githubusercontent.com/{pin['repository']}/{commit}/go.mod", pin["id"])
        observed["gitlink_url"] = api
        return text

    try:
        for item in evidence:
            evidence_url = item["url"]
            if canonical_repo and configured_repo and canonical_repo.casefold() != configured_repo.casefold():
                for base in ("https://raw.githubusercontent.com/", "https://raw.githubusercontent.com/wiki/", "https://github.com/"):
                    configured = f"{base}{configured_repo}/"
                    if evidence_url.casefold().startswith(configured.casefold()):
                        evidence_url = f"{base}{canonical_repo}/{evidence_url[len(configured):]}"
                        break
            external_id = item.get("external_repo_id")
            text = read(evidence_url, external_id)
            if "patterns" in item:
                missing = [pattern for pattern in item["patterns"] if re.search(pattern, text, re.IGNORECASE) is None]
                if missing:
                    diagnostics["observed_missing_patterns"] = missing
                    raise ManifestMismatch("core evidence no longer matches")
            elif "tauri_bundle" in item:
                minimum = 2 if client["category"] == "multi_core" else 1
                derived["bundled_cores"] = bundled_cores(text, item["tauri_bundle"], minimum)
            elif "wiki_core_list" in item:
                derived["documented_cores"] = documented_cores(text, item["wiki_core_list"])
            elif "go_require" in item:
                module = item["go_require"]
                replacement = local_dependency(text, module)
                if replacement is not None:
                    target = read_local_module(local_module_url(observed["url"], replacement), item)
                    if declared_module(target) != module:
                        raise ManifestMismatch(f"local replacement does not declare {module}")
            elif "go_module" in item and declared_module(text) == item["go_module"]:
                continue
            else:
                raise ManifestMismatch("core manifest does not establish the configured module")
        return positive_record(previous, stamp, scope, state="ok", evidence_snapshots=snapshots, **identity_fields, **derived), [], True
    except CoreFileMissing:
        record = negative_record(previous, stamp, scope, "missing", observed_evidence=observed, **identity_fields)
        return record, [f"{client['id']}: core evidence URL returned 404"], False
    except ManifestMismatch as exc:
        record = negative_record(previous, stamp, scope, "mismatch", observed_evidence=observed,
                                 observed_reason=str(exc), **diagnostics, **identity_fields)
        return record, [f"{client['id']}: {exc}"], False
    except CoreRepoIdentityError as exc:
        record = negative_record(previous, stamp, scope, "identity_mismatch", observed_reason=str(exc))
        return record, [f"{client['id']}: {exc}"], False
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, UnicodeError, re.error, ObservationError, ValueError) as exc:
        return failure_record(previous, stamp, str(exc), scope), [], False


def audit_app_store_pinned_core_evidence(
    client: dict[str, Any],
    old: dict[str, Any],
    now: dt.datetime,
    request: Callable[..., dict[str, Any] | None],
    fetch_text: Callable[[str], str | None],
    token: str | None,
) -> tuple[dict[str, Any] | None, list[str], bool]:
    """Verify a manually pinned official core repository, not App Store copy."""
    pin = client["app_store_core_repo"]
    pin_id = pin["id"]
    stamp = iso(now)
    scope = core_evidence_scope(client)
    previous = old.get("core_evidence") if isinstance(old, dict) else None

    def repo_by_id() -> dict[str, Any]:
        metadata = request(f"https://api.github.com/repositories/{pin_id}", token)
        if metadata is None:
            raise ObservationError("pinned core repository unavailable")
        require_repo_schema(metadata)
        if metadata["id"] != pin_id or metadata["archived"] or metadata["disabled"]:
            raise CoreRepoIdentityError("pinned core repository identity or lifecycle changed")
        return metadata

    try:
        canonical_repo = repo_by_id()["full_name"]

        def verify_identity() -> None:
            if repo_by_id()["full_name"].casefold() != canonical_repo.casefold():
                raise CoreRepoIdentityError("pinned core repository moved during audit")
            # Numeric-ID metadata can lag a rename/path reuse. Check the path
            # actually used for commit resolution and raw content as well.
            current = request(f"https://api.github.com/repos/{canonical_repo}", token)
            if current is None:
                raise ObservationError("pinned core repository path unavailable")
            require_repo_schema(current)
            if (
                current["id"] != pin_id
                or current["full_name"].casefold() != canonical_repo.casefold()
                or current["archived"] or current["disabled"]
            ):
                raise CoreRepoIdentityError("pinned core repository path identity or lifecycle changed")

        return audit_core_evidence(
            client,
            old,
            now,
            fetch_text,
            canonical_repo,
            pin_id,
            verify_identity,
            core_url_resolver(request, token, required_repo=canonical_repo),
        )
    except CoreRepoIdentityError as exc:
        return negative_record(previous, stamp, scope, "identity_mismatch"), [f"{client['id']}: {exc}"], False
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, ObservationError, ValueError) as exc:
        return failure_record(previous, stamp, str(exc), scope), [], False


def audit_app_store_core_evidence(
    client: dict[str, Any],
    old: dict[str, Any],
    now: dt.datetime,
    entry: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[str], bool]:
    patterns = client.get("app_store_core_patterns")
    if not patterns:
        return None, [], True
    stamp = iso(now)
    previous = old.get("core_evidence") if isinstance(old, dict) else None
    scope = core_evidence_scope(client)
    description = entry.get("description")
    if not isinstance(description, str) or not description.strip():
        return failure_record(previous, stamp, "App Store description schema changed", scope), [], False
    missing = [pattern for pattern in patterns if re.search(pattern, description, re.IGNORECASE) is None]
    if missing:
        return negative_record(previous, stamp, scope, "mismatch", observed_missing_patterns=missing), [f"{client['id']}: App Store core description no longer matches"], False
    return positive_record(previous, stamp, scope, state="ok"), [], True


def extract_github_repositories(text: str) -> list[str]:
    repositories: dict[str, str] = {}
    for match in GITHUB_REPO_URL_RE.finditer(text):
        owner, repo = match.group(1), match.group(2).rstrip(".")
        if repo.casefold().endswith(".git"):
            repo = repo[:-4]
        if not repo:
            continue
        full_name = f"{owner}/{repo}"
        repositories.setdefault(full_name.casefold(), full_name)
    return [repositories[key] for key in sorted(repositories)]


def discovery_source_identity(source_name: str) -> str:
    if source_name == "app_store_description":
        return "app_store"
    hostname = urllib.parse.urlparse(source_name).hostname
    return hostname.casefold() if hostname else source_name.casefold()


def github_candidate_matches(config: dict[str, Any], metadata: dict[str, Any]) -> bool:
    pinned_id = config.get("target_repo_id")
    if pinned_id is not None and metadata.get("id") != pinned_id:
        return False
    topics = metadata.get("topics", [])
    topic_text = " ".join(str(topic) for topic in topics) if isinstance(topics, list) else ""
    searchable = " ".join(
        str(value)
        for value in (
            metadata.get("name", ""),
            metadata.get("full_name", ""),
            metadata.get("description", ""),
            metadata.get("homepage", ""),
            topic_text,
        )
        if value
    )
    return all(re.search(pattern, searchable, re.IGNORECASE) is not None for pattern in config["repo_patterns"])


def eligible_repository_lifecycle(metadata: dict[str, Any], previous_source: dict[str, Any], now: dt.datetime) -> bool:
    if metadata["disabled"]:
        return False
    if not metadata["archived"]:
        return True
    # A previously confirmed rebuild may report becoming archived. A first
    # claim still needs an active repository.
    previous_success = parse_time(previous_source.get("last_success_at"))
    return (
        previous_source.get("rediscovered_repo") is True
        and type(previous_source.get("repo_id")) is int and previous_source["repo_id"] == metadata["id"]
        and previous_success is not None and previous_success <= now
    )


def audit_github_discovery(
    client: dict[str, Any],
    old: dict[str, Any],
    now: dt.datetime,
    entry: dict[str, Any] | None,
    token: str | None,
    request: Callable[..., dict[str, Any] | None],
    fetch_text: Callable[[str], str | None],
) -> dict[str, Any] | None:
    config = client.get("github_discovery")
    if not config:
        return None
    stamp = iso(now)
    scope = github_discovery_scope(client)
    previous = old.get("github_discovery") if isinstance(old, dict) else None
    budget = DiscoveryBudget(MAX_DISCOVERY_REQUESTS, MAX_DISCOVERY_SECONDS)

    def budget_record(reason: str, **fields: Any) -> dict[str, Any]:
        return positive_record(
            previous,
            stamp,
            scope,
            state="candidate",
            reason=reason,
            request_count=budget.attempts,
            **fields,
        )

    def budget_reason() -> str | None:
        return budget.reason()

    def discovery_text(url: str) -> str | None:
        if fetch_text is request_text:
            return request_text(url, budget=budget)
        budget.before_attempt()
        return fetch_text(url)

    def discovery_json(url: str, token_value: str | None) -> dict[str, Any] | None:
        if request is request_json or isinstance(request, GitHubAuditSession):
            return request(url, token_value, budget=budget)
        budget.before_attempt()
        return request(url, token_value)

    source_texts: dict[str, str] = {}
    description = entry.get("description") if isinstance(entry, dict) else None
    if isinstance(description, str) and description.strip():
        source_texts["app_store_description"] = description
    fetch_errors: list[str] = []
    for url in config.get("trusted_text_urls", []):
        reason = budget_reason()
        if reason:
            return budget_record(reason)
        try:
            text = discovery_text(url)
            if text:
                source_texts[url] = text
        except DiscoveryBudgetExceeded as exc:
            return budget_record(exc.reason)
        except (OSError, urllib.error.URLError, urllib.error.HTTPError, UnicodeError, ObservationError, ValueError) as exc:
            fetch_errors.append(f"{url}: {exc}")

    # An unavailable official page could name another eligible project. Its
    # cached result remains available for display, but cannot establish uniqueness.
    if fetch_errors:
        return failure_record(previous, stamp, "; ".join(fetch_errors), scope)

    candidate_sources: dict[str, set[str]] = {}
    candidate_display_names: dict[str, str] = {}
    for source_name, text in source_texts.items():
        for full_name in extract_github_repositories(text):
            key = full_name.casefold()
            candidate_display_names.setdefault(key, full_name)
            candidate_sources.setdefault(key, set()).add(source_name)

    if not candidate_sources:
        return positive_record(previous, stamp, scope, state="none")
    if len(candidate_sources) > MAX_DISCOVERY_CANDIDATES:
        # Do not inspect an arbitrary prefix and accidentally claim that a
        # single verified repository is unique among thousands of candidates.
        return positive_record(
            previous,
            stamp,
            scope,
            state="candidate",
            reason="candidate_budget_exceeded",
            candidate_count=len(candidate_sources),
        )

    trusted_owner_ids = set(config.get("trusted_owner_ids", []))
    previous_source = scoped_lkg(old.get('source'), source_scope(client))
    verified: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    repositories: dict[int, tuple[dict[str, Any], set[str]]] = {}
    inspected_count = 0
    try:
        for key in sorted(candidate_sources):
            reason = budget_reason()
            if reason:
                return budget_record(
                    reason,
                    candidate_count=len(candidate_sources),
                    inspected_count=inspected_count,
                )
            requested_name = candidate_display_names[key]
            metadata = discovery_json(f"https://api.github.com/repos/{requested_name}", token)
            inspected_count += 1
            if metadata is None:
                candidates.append(
                    {
                        "full_name": requested_name,
                        "sources": sorted(candidate_sources[key]),
                        "reason": "missing",
                    }
                )
                continue
            require_repo_schema(metadata)
            repo_id = metadata["id"]
            if repo_id in repositories:
                previous_metadata, sources = repositories[repo_id]
                # Aliases must agree on current identity, lifecycle and project
                # evidence. A rename or ownership change during this audit is
                # incomplete evidence, not permission to choose either result.
                if previous_metadata["owner"]["id"] != metadata["owner"]["id"] or any(
                    previous_metadata.get(field) != metadata.get(field) for field in (
                        "full_name", "archived", "disabled", "name", "description", "homepage", "topics",
                    )
                ):
                    return positive_record(
                        previous, stamp, scope, state="candidate",
                        reason="repository_changed_during_alias_resolution",
                    )
                sources.update(candidate_sources[key])
            else:
                repositories[repo_id] = (metadata, set(candidate_sources[key]))

        # GitHub redirects old paths to the same repository. Merge official
        # anchors by immutable ID before applying trust and uniqueness rules.
        budget.check_deadline()
        for metadata, source_names in repositories.values():
            owner_id = metadata["owner"]["id"]
            sources = sorted(source_names)
            source_identities = sorted({discovery_source_identity(source) for source in sources})
            evidence_match = github_candidate_matches(config, metadata)
            trust_match = owner_id in trusted_owner_ids or len(source_identities) >= 2
            candidate = {
                "repo_id": metadata["id"],
                "owner_id": owner_id,
                "full_name": metadata["full_name"],
                "sources": sources,
                "source_identities": source_identities,
                "evidence_match": evidence_match,
                "trusted_owner": owner_id in trusted_owner_ids,
            }
            if not eligible_repository_lifecycle(metadata, previous_source, now):
                candidate["reason"] = "inactive"
                candidates.append(candidate)
                continue
            if not evidence_match:
                candidate["reason"] = "project_evidence_mismatch"
                candidates.append(candidate)
                continue
            if not trust_match:
                candidate["reason"] = "single_source_new_owner"
                candidates.append(candidate)
                continue
            pushed = metadata.get("pushed_at")
            if pushed is not None:
                candidate["last_activity_at"] = iso(require_not_future(pushed, now, "GitHub discovery pushed_at"))
            verified.append(candidate)
    except DiscoveryBudgetExceeded as exc:
        return budget_record(
            exc.reason,
            candidate_count=len(candidate_sources),
            inspected_count=inspected_count,
        )
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, ObservationError, ValueError, re.error) as exc:
        return failure_record(previous, stamp, str(exc), scope)

    if len(verified) == 1:
        selected = verified[0]
        selected.pop("evidence_match", None)
        selected.pop("trusted_owner", None)
        return positive_record(previous, stamp, scope, state="verified", **selected)
    if len(verified) > 1:
        candidates.extend(verified)
        return positive_record(
            previous,
            stamp,
            scope,
            state="candidate",
            reason="ambiguous_verified_candidates",
            candidates=candidates,
        )
    return positive_record(
        previous,
        stamp,
        scope,
        state="candidate",
        reason="insufficient_identity_evidence",
        candidates=candidates,
    )


def official_repository_metadata(
    repo: str, repo_id: int, previous: dict[str, Any], token: str | None,
    request: Callable[..., dict[str, Any] | None],
) -> dict[str, Any] | None:
    pinned_url = f"https://api.github.com/repositories/{repo_id}"

    def lookup(url: str) -> dict[str, Any] | None:
        metadata = request(url, token)
        if metadata is not None:
            require_repo_schema(metadata)
        return metadata

    known_name = previous.get("full_name")
    moved = (previous.get("repo_id") == repo_id and previous.get("state") in {"ok", "archived"}
             and canonical_repository(known_name) and known_name.casefold() != repo.casefold())
    if moved:
        pinned = lookup(pinned_url)
        if pinned is not None:
            return pinned
    try:
        by_path = lookup(f"https://api.github.com/repos/{repo}")
    except urllib.error.HTTPError as exc:
        # A rename can redirect to the numeric endpoint without credentials.
        if moved or not token or exc.code != 403 or exc.geturl() != pinned_url:
            raise
        pinned = lookup(pinned_url)
        if pinned is None:
            raise
        return pinned
    if moved or (by_path is not None and by_path["id"] == repo_id):
        return by_path
    pinned = lookup(pinned_url)
    return pinned if pinned is not None else by_path


def audit_github(
    client: dict[str, Any],
    old: dict[str, Any],
    token: str | None,
    now: dt.datetime,
    request: Callable[..., dict[str, Any] | None],
    fetch_text: Callable[[str], str | None] = request_text,
) -> tuple[dict[str, Any], list[str], bool]:
    stamp = iso(now)
    repo = client["github_repo"]
    previous_source = old.get("source") if isinstance(old, dict) else None
    source_scope_value = source_scope(client)
    # Older snapshots stored lifecycle only in state. Preserve that affirmative
    # observation before a 404/error changes the current fetch result.
    scoped_previous = scoped_lkg(previous_source, source_scope_value)
    if 'confirmed_archived' not in scoped_previous and scoped_previous.get('state') in {'ok', 'archived'}:
        previous_source = {
            **scoped_previous,
            'confirmed_archived': scoped_previous['state'] == 'archived',
        }
    result = copy.deepcopy(old or {})
    anomalies: list[str] = []
    ok = True
    try:
        metadata = official_repository_metadata(repo, client["official_repo_id"], scoped_previous, token, request)
        recovered_by_discovery = False
        needs_discovery = metadata is None or metadata["id"] != client["official_repo_id"]
        if client.get("github_discovery") and not needs_discovery:
            result.pop("github_discovery", None)
        if needs_discovery and client.get("github_discovery"):
            discovery = audit_github_discovery(client, old, now, None, token, request, fetch_text)
            if discovery is not None:
                result["github_discovery"] = discovery
            discovery_fresh = bool(
                discovery
                and discovery.get("state") == "verified"
                and discovery.get("observation_state") == "fresh"
                and component_fresh(client, {"github_discovery": discovery}, "github_discovery", now)
            )
            if discovery_fresh:
                # The confirmation request may fail, or its result may have
                # changed since discovery. Only a complete match renews trust.
                result["github_discovery"] = unverified_record(
                    old.get("github_discovery"), stamp, github_discovery_scope(client),
                    "repository_confirmation_incomplete",
                )
                candidate_name = discovery.get("full_name")
                candidate_repo_id = discovery.get("repo_id")
                candidate_owner_id = discovery.get("owner_id")
                if isinstance(candidate_name, str) and type(candidate_repo_id) is int and type(candidate_owner_id) is int:
                    candidate_metadata = request(f"https://api.github.com/repos/{candidate_name}", token)
                    if candidate_metadata is not None:
                        require_repo_schema(candidate_metadata)
                        if (
                            candidate_metadata["id"] == candidate_repo_id
                            and candidate_metadata["owner"]["id"] == candidate_owner_id
                            and candidate_metadata["full_name"].casefold() == candidate_name.casefold()
                            and eligible_repository_lifecycle(candidate_metadata, scoped_previous, now)
                            and github_candidate_matches(client["github_discovery"], candidate_metadata)
                        ):
                            result["github_discovery"] = discovery
                            metadata = candidate_metadata
                            recovered_by_discovery = True
        if metadata is None:
            result["source"] = negative_record(previous_source, stamp, source_scope_value, "missing")
            return result, [f"{client['id']}: official repository returned 404 by path and pinned repository ID"], False
        require_repo_schema(metadata)
        identity_mismatch = not recovered_by_discovery and metadata["id"] != client["official_repo_id"]
        if "historical_source_owner_id" in client and metadata["owner"]["id"] != client["historical_source_owner_id"]:
            identity_mismatch = True
        if identity_mismatch:
            result["source"] = negative_record(
                previous_source,
                stamp,
                source_scope_value,
                "identity_mismatch",
                observed_repo_id=metadata["id"],
                observed_owner_id=metadata["owner"]["id"],
                observed_full_name=metadata["full_name"],
            )
            return result, [f"{client['id']}: repository identity changed"], False
        canonical_repo = metadata["full_name"]
        canonical_repo_id = metadata["id"]

        def observe_source(current: dict[str, Any]) -> dict[str, Any]:
            if current["disabled"]:
                return negative_record(
                    previous_source, stamp, source_scope_value, "disabled",
                    observed_repo_id=current["id"], observed_owner_id=current["owner"]["id"],
                    observed_full_name=current["full_name"], confirmed_archived=current["archived"],
                )
            pushed_at = current.get("pushed_at")
            pushed = require_not_future(pushed_at, now, "GitHub repository pushed_at") if pushed_at is not None else None
            fields = {"rediscovered_repo": recovered_by_discovery} if client.get("github_discovery") else {}
            return positive_record(
                previous_source, stamp, source_scope_value,
                state="archived" if current["archived"] else "ok",
                repo_id=current["id"], owner_id=current["owner"]["id"], full_name=current["full_name"],
                last_activity_at=iso(pushed) if pushed is not None else None,
                confirmed_archived=current["archived"], **fields,
            )

        source_changed = False

        def verify_canonical_repo_identity() -> None:
            nonlocal source_changed
            if source_changed:
                raise ObservationError("canonical GitHub repository changed during audit")
            # Always verify the path actually used for release/content requests,
            # including after recovery through the pinned numeric repository ID.
            current = request(f"https://api.github.com/repos/{canonical_repo}", token)
            if current is None:
                raise ObservationError("canonical GitHub repository path disappeared during audit")
            require_repo_schema(current)
            if current["id"] != canonical_repo_id or current["full_name"].casefold() != canonical_repo.casefold():
                # A confirmed identity conflict is not a transient HTTP failure.
                # Persist it on source so cached successful releases cannot keep
                # exposing a path now owned by a different repository.
                source_changed = True
                result["source"] = negative_record(
                    result.get("source", previous_source), stamp, source_scope_value,
                    "identity_mismatch", observed_repo_id=current["id"],
                    observed_full_name=current["full_name"],
                )
                raise ObservationError("canonical GitHub repository path changed identity during audit")
            if current["disabled"] != metadata["disabled"] or current["archived"] != metadata["archived"]:
                source_changed = True
                result["source"] = observe_source(current)
                raise ObservationError("canonical GitHub repository lifecycle changed during audit")

        result["source"] = observe_source(metadata)
        state = result["source"]["state"]
        if metadata["disabled"]:
            return result, [f"{client['id']}: official repository disabled"], False
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, ObservationError, ValueError) as exc:
        result["source"] = failure_record(previous_source, stamp, str(exc), source_scope_value)
        return result, anomalies, False

    release_source = client.get("release_source", client["source_type"])
    if release_source == "github" and not client.get("historical_release"):
        previous_release = old.get("release") if isinstance(old, dict) else None
        release_scope_value = release_scope(client)
        previous_release_effective = previous_release
        if not client.get("release_packages") and isinstance(previous_release, dict) and "package_scope" in previous_release:
            previous_release_effective = {k: v for k, v in previous_release.items()
                                          if k not in {"package_scope", "package_examples"}}
        previous_release_scoped = scoped_lkg(previous_release, release_scope_value)
        previous_repo_id = previous_release_scoped.get("repo_id")
        if type(previous_repo_id) is not int:
            previous_source_scoped = scoped_lkg(previous_source, source_scope_value)
            previous_repo_id = previous_source_scoped.get("repo_id")
        if type(previous_repo_id) is int and previous_repo_id != canonical_repo_id:
            previous_release_effective = None
            previous_release_scoped = {}
        try:
            release, first_tag_id = read_latest_release(
                canonical_repo, canonical_repo_id, previous_release_scoped if state == "ok" else {},
                now, token, request, verify_canonical_repo_identity, client.get("release_packages"),
                verified_package_labels(client, previous_release_scoped),
            )
            if release is None:
                result["release"] = negative_record(
                    previous_release_effective,
                    stamp,
                    release_scope_value,
                    "missing",
                    observed_repo_id=canonical_repo_id,
                )
                if previous_release_scoped.get("version"):
                    anomalies.append(f"{client['id']}: previously observed latest release disappeared")
                else:
                    anomalies.append(f"{client['id']}: no latest release is available")
                ok = False
            else:
                require_release_schema(release)
                if release["draft"] or release["prerelease"]:
                    raise ObservationError("latest release unexpectedly draft/prerelease")
                published = require_not_future(release["published_at"], now, "GitHub release published_at")
                version = release["tag_name"]
                asset_count = usable_release_asset_count(release)
                release_fields: dict[str, Any] = {
                    "state": "ok", "repo_id": canonical_repo_id, "version": version,
                    "published_at": iso(published), "release_id": release["id"], "asset_count": asset_count,
                }
                usable = asset_count > 0
                if rules := client.get("release_packages"):
                    examples = uploaded_package_examples(release, rules)
                    usable = bool(examples)
                    release_fields["package_examples"] = examples
                    release_fields["package_scope"] = release_packages_scope(client, release_fields)
                old_published = parse_time(previous_release_scoped.get("published_at"))
                old_release_id = original_tag_id(previous_release_scoped, version)
                if old_release_id is None:
                    old_release_id = first_tag_id
                if type(old_release_id) is int and release["id"] != old_release_id:
                    result["release"] = negative_record(
                        previous_release_effective,
                        stamp,
                        release_scope_value,
                        "identity_mismatch",
                        observed_repo_id=canonical_repo_id,
                        observed_conflict_tag=version,
                        observed_original_release_id=old_release_id,
                        observed_release_id=release["id"],
                        observed_asset_count=asset_count,
                    )
                    anomalies.append(f"{client['id']}: latest release was recreated under the same tag")
                    ok = False
                elif old_published and published < old_published:
                    if usable and confirmed_github_latest_rollback(
                        previous_release_scoped,
                        version,
                        published,
                        release["id"],
                    ):
                        result["release"] = positive_record(
                            previous_release_effective,
                            stamp,
                            release_scope_value,
                            **release_fields,
                        )
                    else:
                        result["release"] = negative_record(
                            previous_release_effective,
                            stamp,
                            release_scope_value,
                            "rollback",
                            observed_repo_id=canonical_repo_id,
                            observed_version=version,
                            observed_published_at=iso(published),
                            observed_release_id=release["id"],
                            observed_asset_count=asset_count,
                        )
                        anomalies.append(f"{client['id']}: latest release timestamp moved backwards")
                        ok = False
                elif not usable:
                    result["release"] = negative_record(
                        previous_release_effective,
                        stamp,
                        release_scope_value,
                        "assets_missing",
                        observed_repo_id=canonical_repo_id,
                        observed_version=version,
                        observed_published_at=iso(published),
                        observed_release_id=release["id"],
                        observed_asset_count=asset_count,
                    )
                    detail = "no matching uploaded release package" if rules else "no usable uploaded assets"
                    anomalies.append(f"{client['id']}: latest release has {detail}")
                    ok = False
                else:
                    result["release"] = positive_record(
                        previous_release_effective,
                        stamp,
                        release_scope_value,
                        **release_fields,
                    )
        except (OSError, urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, ObservationError, ValueError) as exc:
            result["release"] = failure_record(previous_release_effective, stamp, str(exc), release_scope_value)
            ok = False
    elif release_source == "app_store":
        release, issues, release_ok = audit_app_store_release(client, old, now, request)
        result["release"] = release
        anomalies.extend(issues)
        ok = ok and release_ok

    history = client.get("historical_release")
    if history:
        previous_history = old.get("historical_release") if isinstance(old, dict) else None
        history_scope_value = historical_release_scope(client)
        try:
            tag = urllib.parse.quote(history["tag"], safe="")
            verify_canonical_repo_identity()
            release = request(f"https://api.github.com/repos/{canonical_repo}/releases/tags/{tag}", token)
            verify_canonical_repo_identity()
            if release is None:
                result["historical_release"] = negative_record(previous_history, stamp, history_scope_value, "missing")
                anomalies.append(f"{client['id']}: official historical release disappeared")
                ok = False
            else:
                require_release_schema(release)
                require_not_future(release["published_at"], now, "historical release published_at")
                if (release["id"] != history["release_id"] or release["tag_name"] != history["tag"]
                        or release["draft"] or release["prerelease"]):
                    result["historical_release"] = negative_record(
                        previous_history,
                        stamp,
                        history_scope_value,
                        "identity_mismatch",
                        observed_release_id=release["id"],
                        observed_tag=release["tag_name"],
                        observed_draft=release["draft"],
                        observed_prerelease=release["prerelease"],
                    )
                    anomalies.append(f"{client['id']}: historical release identity or publication status changed")
                    ok = False
                else:
                    actual_assets = {asset.get("name"): asset for asset in release["assets"] if isinstance(asset, dict)}
                    bad: list[str] = []
                    for pin in history["assets"]:
                        asset = actual_assets.get(pin["name"])
                        if not asset or asset.get("id") != pin["id"] or asset.get("size") != pin["size"] or asset.get("state") != "uploaded":
                            bad.append(pin["name"])
                    if bad:
                        result["historical_release"] = negative_record(
                            previous_history,
                            stamp,
                            history_scope_value,
                            "asset_mismatch",
                            observed_bad_assets=bad,
                        )
                        anomalies.append(f"{client['id']}: historical release assets changed")
                        ok = False
                    else:
                        result["historical_release"] = positive_record(
                            previous_history,
                            stamp,
                            history_scope_value,
                            state="ok",
                            tag=history["tag"],
                            release_id=release["id"],
                        )
        except AmbiguousReleaseAsset as exc:
            result["historical_release"] = negative_record(previous_history, stamp, history_scope_value,
                                                           "asset_mismatch", observed_reason=str(exc))
            anomalies.append(f"{client['id']}: {exc}")
            ok = False
        except (OSError, urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, ObservationError, ValueError) as exc:
            result["historical_release"] = failure_record(previous_history, stamp, str(exc), history_scope_value)
            ok = False

    def verify_external(repository: str, expected_id: int) -> None:
        metadata = request(f"https://api.github.com/repos/{repository}", token)
        if metadata is None:
            raise ObservationError("external core repository path unavailable")
        require_repo_schema(metadata)
        if metadata["id"] != expected_id or metadata["archived"] or metadata["disabled"]:
            raise CoreRepoIdentityError(
                f"external core repository {repository}: expected ID {expected_id}, found {metadata['id']}, "
                f"archived={metadata['archived']}, disabled={metadata['disabled']}"
            )

    core, issues, core_ok = audit_core_evidence(
        client,
        old,
        now,
        fetch_text,
        canonical_repo,
        canonical_repo_id,
        verify_canonical_repo_identity,
        core_url_resolver(request, token),
        verify_external,
        lambda url: request(url, token),
    )
    if core is not None:
        result["core_evidence"] = core
    anomalies.extend(issues)
    ok = ok and core_ok
    return result, anomalies, ok


def audit_app_store_source(
    client: dict[str, Any],
    old: dict[str, Any],
    now: dt.datetime,
    request: Callable[..., dict[str, Any] | None],
    fetch_text: Callable[[str], str | None] = request_text,
    token: str | None = None,
) -> tuple[dict[str, Any], list[str], bool]:
    stamp = iso(now)
    previous_source = old.get("source") if isinstance(old, dict) else None
    previous_release = old.get("release") if isinstance(old, dict) else None
    source_scope_value = source_scope(client)
    release_scope_value = release_scope(client)
    try:
        entry = lookup_app(client, now, request)
        if entry is None:
            return {
                **copy.deepcopy(old or {}),
                "source": unverified_record(previous_source, stamp, source_scope_value, "region_missing"),
                "release": unverified_record(previous_release, stamp, release_scope_value, "region_missing"),
            }, [f"{client['id']}: US App Store lookup returned no app"], False
        if entry["trackId"] != int(client["app_store_id"]) or entry["sellerName"] != client["app_store_seller"]:
            return {
                **copy.deepcopy(old or {}),
                "source": negative_record(
                    previous_source,
                    stamp,
                    source_scope_value,
                    "identity_mismatch",
                    observed_seller=entry["sellerName"],
                    observed_track_id=entry["trackId"],
                ),
                "release": negative_record(
                    previous_release,
                    stamp,
                    release_scope_value,
                    "identity_mismatch",
                    observed_seller=entry["sellerName"],
                    observed_track_id=entry["trackId"],
                ),
            }, [f"{client['id']}: App Store publisher identity changed"], False
        published = require_not_future(entry["currentVersionReleaseDate"], now, "App Store release")
        release, issues, release_ok = store_release_record(
            client, previous_release, release_scope_value, stamp, entry, published,
        )
        source = positive_record(
            previous_source,
            stamp,
            source_scope_value,
            state="ok",
            seller=entry["sellerName"],
            track_id=entry["trackId"],
            last_activity_at=iso(published),
        )
        result = {"source": source, "release": release}
        core, core_issues, core_ok = audit_app_store_core_evidence(client, old, now, entry)
        if core is None:
            if client.get("app_store_core_repo"):
                core, core_issues, core_ok = audit_app_store_pinned_core_evidence(
                    client, old, now, request, fetch_text, token
                )
            else:
                core, core_issues, core_ok = audit_core_evidence(client, old, now, fetch_text)
        if core is not None:
            result["core_evidence"] = core
        discovery = audit_github_discovery(client, old, now, entry, token, request, fetch_text)
        if discovery is not None:
            result["github_discovery"] = discovery
        issues.extend(core_issues)
        return result, issues, release_ok and core_ok
    except (OSError, urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, ObservationError, ValueError) as exc:
        return {
            # A failed lookup did not re-observe independent core/discovery evidence.
            **copy.deepcopy(old or {}),
            "source": failure_record(previous_source, stamp, str(exc), source_scope_value),
            "release": failure_record(previous_release, stamp, str(exc), release_scope_value),
        }, [], False


def audit(
    clients: list[dict[str, Any]],
    observations: dict[str, Any],
    request: Callable[..., dict[str, Any] | None] = request_json,
    fetch_text: Callable[[str], str | None] = request_text,
    now: dt.datetime | None = None,
    *,
    stats: AuditStats | None = None,
) -> dict[str, Any]:
    current = now or utc_now()
    stamp = iso(current)
    output = {key: copy.deepcopy(value) for key, value in observations.items() if key not in {"clients", "health"}}
    output["version"] = OBSERVATION_VERSION
    previous_run = parse_time(output.get("last_run_at"))
    if previous_run is None or previous_run > current or display_date(previous_run) != display_date(current):
        output["last_run_at"] = stamp
    output["clients"] = {}
    previous = observations.get("clients", {})
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if request is request_json:
        request = GitHubAuditSession(token)
    remote_clients = [client for client in clients if client["source_type"] != "manual"]

    def audit_one(client: dict[str, Any]) -> tuple[dict[str, Any], list[str], bool]:
        old = previous.get(client["id"], {})
        if client["source_type"] == "github":
            return audit_github(client, old, token, current, request, fetch_text)
        if client["source_type"] == "winget_history":
            return audit_winget_history(client, old, current, token, request)
        return audit_app_store_source(client, old, current, request, fetch_text, token)

    succeeded = 0
    incomplete = []
    if remote_clients:
        worker_count = min(MAX_AUDIT_WORKERS, len(remote_clients))
        with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="client-audit") as executor:
            # map yields in catalog order even when requests finish out of order.
            for client, (record, _, ok) in zip(remote_clients, executor.map(audit_one, remote_clients)):
                output["clients"][client["id"]] = record
                succeeded += int(ok)
                if not ok:
                    incomplete.append(client["id"])
    if stats is not None:
        stats.incomplete_clients = incomplete
        stats.unchanged_repo_checks = request.not_modified if isinstance(request, GitHubAuditSession) else 0
    output["health"] = derive_health(clients, output, current)
    output["health"]["attempted_last_run"] = len(remote_clients)
    output["health"]["succeeded_last_run"] = succeeded
    return output
