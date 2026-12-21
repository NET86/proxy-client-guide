"""Load the reviewed client catalog and persist directory snapshots."""

from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Any

from .manifests import validate_manifest_rule

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = ROOT / "data" / "clients.json"
DEFAULT_OBSERVATIONS = ROOT / "data" / "observations.json"
DEFAULT_OUTPUT = ROOT / "README.md"

PLATFORMS = ("macos", "ios", "tvos", "windows", "android", "linux")

CATEGORY_ORDER = {"mihomo": 0, "sing_box": 1, "concord": 2, "multi_core": 3, "proprietary": 4, "legacy": 5}

OBSERVATION_VERSION = 2
GITHUB_REPOSITORY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]+")
BLOCKED_TEXT = ("orymi.net", "starlinkboost.com", "高速机场推荐")
FORBIDDEN_AUTOMATIC_REPLACEMENTS = ("flclashx", "slothclash", "clashfest")


def canonical_repository(value: object) -> bool:
    return (
        isinstance(value, str)
        and GITHUB_REPOSITORY_RE.fullmatch(value) is not None
        and value.rsplit("/", 1)[1] not in {".", ".."}
    )


def positive_integer(value: object) -> bool:
    return type(value) is int and value > 0


def historical_tag_url(url: str, repository: str, tag: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    prefix = f"/{repository}/releases/tag/"
    path = parsed.path.rstrip("/")
    return (parsed.scheme == "https" and parsed.netloc.casefold() == "github.com"
            and path[:len(prefix)].casefold() == prefix.casefold()
            and urllib.parse.unquote(path[len(prefix):]) == tag)


def single_line_label(value: object) -> bool:
    return (isinstance(value, str) and bool(value) and value == value.strip()
            and all(c.isprintable() or unicodedata.category(c) == "Zs" for c in value))


def publishable_version(value: object) -> bool:
    if not single_line_label(value):
        return False
    lower = value.casefold()
    return not any(term in lower for term in (*BLOCKED_TEXT, *FORBIDDEN_AUTOMATIC_REPLACEMENTS, "/releases/download/"))


def validate_patterns(value: object, name: str, field: str) -> None:
    if not isinstance(value, list) or not value or any(not isinstance(p, str) or not p for p in value):
        raise ValueError(f"{name}: {field} must be a non-empty string list")
    for pattern in value:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"{name}: invalid {field} pattern {pattern!r}: {exc}") from exc


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def atomic_write_text(path: Path, text: str) -> None:
    data = text.encode("utf-8")
    try:
        with path.open("rb") as existing:
            if existing.read(len(data) + 1) == data:
                return
    except (FileNotFoundError, PermissionError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def json_text(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def write_json(path: Path, value: dict[str, Any]) -> None:
    atomic_write_text(path, json_text(value))


def load_clients(path: Path = DEFAULT_CATALOG) -> list[dict[str, Any]]:
    payload = read_json(path)
    clients = payload.get("clients")
    if payload.get("version") != 3 or not isinstance(clients, list) or not clients:
        raise ValueError("clients.json must be version 3 with a non-empty clients array")
    ids: set[str] = set()
    names: set[str] = set()
    for client in clients:
        if not isinstance(client, dict):
            raise ValueError("Every client must be an object")
        cid, name = client.get("id"), client.get("name")
        if not isinstance(cid, str) or not cid or cid in ids:
            raise ValueError("Every client must have a unique non-empty id")
        if not isinstance(name, str) or not name or name in names:
            raise ValueError("Every client must have a unique non-empty name")
        if "\n" in name or "\r" in name or "|" in name:
            raise ValueError(f"{name}: client name contains Markdown table control characters")
        ids.add(cid)
        names.add(name)
        if client.get("category") not in CATEGORY_ORDER:
            raise ValueError(f"{name}: invalid category")
        if client.get("source_type") not in {"github", "app_store", "manual", "winget_history"}:
            raise ValueError(f"{name}: invalid source_type")
        platforms = client.get("platforms")
        if not isinstance(platforms, dict) or any(type(platforms.get(key)) is not bool for key in PLATFORMS):
            raise ValueError(f"{name}: every platform must be declared as boolean")
        if not any(platforms[key] for key in PLATFORMS):
            raise ValueError(f"{name}: at least one supported platform is required")
        source_type = client["source_type"]
        if source_type == "github":
            repository = client.get("github_repo")
            if not canonical_repository(repository):
                raise ValueError(f"{name}: github_repo must be a canonical owner/repository path")
            if not positive_integer(client.get("official_repo_id")):
                raise ValueError(f"{name}: GitHub source requires official_repo_id")
        release_source = client.get("release_source", source_type)
        if release_source not in {"github", "app_store", "manual", "winget_history"}:
            raise ValueError(f"{name}: invalid release_source")
        if release_source != source_type and (source_type != "github" or release_source == "winget_history"):
            raise ValueError(f"{name}: {source_type} sources require a matching release source")
        if source_type == "winget_history" or "winget_history" in client:
            pin = client.get("winget_history")
            numbers = ("pull_number", "pull_id", "author_id")
            patterns = {"merge_commit": r"[0-9a-f]{40}", "manifest_sha256": r"[0-9a-f]{64}",
                        "package_id": r"[A-Za-z0-9][A-Za-z0-9-]*(?:\.[A-Za-z0-9][A-Za-z0-9-]*)+",
                        "version": r"[0-9][A-Za-z0-9._-]{0,63}"}
            if (source_type != "winget_history" or client["category"] != "legacy" or not platforms["windows"]
                    or any(client.get(key) for key in ("download_url", "download_page_url", "core_evidence"))
                    or not isinstance(pin, dict) or set(pin) != set(numbers).union(patterns)
                    or not all(positive_integer(pin[key]) for key in numbers)
                    or not all(isinstance(pin[key], str) and re.fullmatch(pattern, pin[key]) for key, pattern in patterns.items())):
                raise ValueError(f"{name}: invalid historical WinGet manifest or download configuration")
        if "historical_source_owner_id" in client:
            if (not positive_integer(client["historical_source_owner_id"]) or source_type != "github"
                    or client["category"] != "legacy" or release_source != "manual"
                    or any(client.get(key) for key in ("download_url", "download_page_url", "github_discovery",
                                                       "historical_release", "core_evidence"))):
                raise ValueError(f"{name}: historical source-only repositories require an owner and no release channel")
        if "release_packages" in client:
            rules = client["release_packages"]
            if (source_type != "github" or release_source != "github" or client.get("historical_release")
                    or not isinstance(rules, dict) or not rules):
                raise ValueError(f"{name}: package rules require official GitHub Latest")
            for label, pattern in rules.items():
                if not isinstance(label, str) or not re.fullmatch(r"[\w][\w .-]{0,31}", label):
                    raise ValueError(f"{name}: invalid package label")
                if not isinstance(pattern, str) or not pattern:
                    raise ValueError(f"{name}: invalid package filename expression")
                validate_patterns([pattern.replace("{version}", "1.2.3")], name, "release_packages")
        if release_source == "app_store":
            if (re.fullmatch(r"[1-9][0-9]*", str(client.get("app_store_id", ""))) is None
                    or not isinstance(client.get("app_store_seller"), str) or not client["app_store_seller"].strip()):
                raise ValueError(f"{name}: App Store release source requires app id and seller pin")
        download = client.get("download_url", "")
        if download and (not isinstance(download, str) or not download.startswith("https://")):
            raise ValueError(f"{name}: download_url must be empty or HTTPS")
        if source_type == "manual" and download:
            raise ValueError(f"{name}: manual sources cannot authorize a main download URL")
        if client["category"] != "legacy":
            if source_type == "manual":
                raise ValueError(f"{name}: active directory entry requires an official source")
            if not download:
                raise ValueError(f"{name}: active directory entry requires an official download/store URL")
        if "/releases/download/" in str(download).lower():
            raise ValueError(f"{name}: direct binary download links are forbidden")
        parsed_download = urllib.parse.urlparse(download) if download else None
        if download and release_source == "github" and source_type == "github":
            expected_prefix = f"/{client['github_repo']}/releases".casefold()
            download_path = parsed_download.path.rstrip("/").casefold()
            if parsed_download.hostname != "github.com" or not (
                download_path == expected_prefix or download_path.startswith(expected_prefix + "/")
            ):
                raise ValueError(f"{name}: GitHub download_url must stay under the pinned official repository releases path")
        if download and release_source == "app_store":
            expected_app_id = f"id{client['app_store_id']}".casefold()
            app_path_segments = {segment.casefold() for segment in parsed_download.path.split("/") if segment}
            if parsed_download.hostname != "apps.apple.com" or expected_app_id not in app_path_segments:
                raise ValueError(f"{name}: App Store download_url must match the pinned app_store_id")
        for url_field in ("website_url", "repository_url", "download_page_url"):
            value = client.get(url_field)
            if value is not None:
                parsed_value = urllib.parse.urlparse(str(value))
                if parsed_value.scheme != "https" or not parsed_value.hostname:
                    raise ValueError(f"{name}: {url_field} must be an absolute HTTPS URL")
        if "backups" in client:
            raise ValueError(f"{name}: automatic backup/fork failover is forbidden")
        github_discovery = client.get("github_discovery")
        if github_discovery is not None:
            if source_type not in {"github", "app_store"} or not isinstance(github_discovery, dict):
                raise ValueError(f"{name}: github_discovery requires a GitHub/App Store source and object config")
            allowed_discovery_keys = {"trusted_text_urls", "trusted_owner_ids", "repo_patterns", "target_repo_id"}
            if set(github_discovery) - allowed_discovery_keys:
                raise ValueError(f"{name}: github_discovery contains unsupported fields")
            trusted_text_urls = github_discovery.get("trusted_text_urls", [])
            trusted_owner_ids = github_discovery.get("trusted_owner_ids", [])
            repo_patterns = github_discovery.get("repo_patterns", [])
            if not isinstance(trusted_text_urls, list) or any(not isinstance(url, str) or not url for url in trusted_text_urls):
                raise ValueError(f"{name}: github_discovery trusted_text_urls must be a string list")
            for url in trusted_text_urls:
                parsed = urllib.parse.urlparse(url)
                if parsed.scheme != "https" or not parsed.hostname or parsed.hostname.casefold() == "github.com":
                    raise ValueError(f"{name}: github_discovery trusted_text_urls must be independent HTTPS official pages")
            if (
                not isinstance(trusted_owner_ids, list)
                or any(type(owner_id) is not int or owner_id <= 0 for owner_id in trusted_owner_ids)
                or len(set(trusted_owner_ids)) != len(trusted_owner_ids)
            ):
                raise ValueError(f"{name}: github_discovery trusted_owner_ids must be unique positive integers")
            validate_patterns(repo_patterns, name, "github_discovery repo_patterns")
            if "target_repo_id" in github_discovery and (
                type(github_discovery["target_repo_id"]) is not int or github_discovery["target_repo_id"] <= 0
            ):
                raise ValueError(f"{name}: target_repo_id must be a positive GitHub repository ID")
            if not trusted_text_urls and not trusted_owner_ids:
                raise ValueError(f"{name}: github_discovery requires an independent trust path")
            if source_type == "github" and not trusted_text_urls:
                raise ValueError(f"{name}: GitHub source discovery requires at least one independent official page")
        history = client.get("historical_release")
        if history is not None:
            if (source_type != "github" or not isinstance(history, dict) or not positive_integer(history.get("release_id"))
                    or not publishable_version(history.get("tag"))):
                raise ValueError(f"{name}: invalid historical release identity")
            for url in (download, client.get("download_page_url")):
                if url and not historical_tag_url(url, client["github_repo"], history["tag"]):
                    raise ValueError(f"{name}: historical download must point to its pinned repository and tag")
            assets = history.get("assets")
            if not isinstance(assets, list) or not assets:
                raise ValueError(f"{name}: historical release requires pinned assets")
            pin_ids = set()
            pin_names = set()
            for asset in assets:
                if (
                    not isinstance(asset, dict)
                    or not single_line_label(asset.get("name"))
                    or not positive_integer(asset.get("id"))
                    or not positive_integer(asset.get("size"))
                ):
                    raise ValueError(f"{name}: invalid historical asset pin")
                if asset["id"] in pin_ids or asset["name"] in pin_names:
                    raise ValueError(f"{name}: historical asset names and IDs must be unique")
                pin_ids.add(asset["id"])
                pin_names.add(asset["name"])
        core_evidence = client.get("core_evidence", [])
        if not isinstance(core_evidence, list):
            raise ValueError(f"{name}: core_evidence must be a list")
        app_store_core_patterns = client.get("app_store_core_patterns", [])
        if "app_store_core_patterns" in client:
            if source_type != "app_store":
                raise ValueError(f"{name}: app_store_core_patterns requires source_type app_store")
            validate_patterns(app_store_core_patterns, name, "app_store_core_patterns")
        if "core_evidence" in client and "app_store_core_patterns" in client:
            raise ValueError(f"{name}: core_evidence and app_store_core_patterns cannot both be configured")
        pinned_core = client.get("app_store_core_repo")
        if pinned_core is not None:
            if source_type != "app_store" or not core_evidence or not isinstance(pinned_core, dict) or set(pinned_core) != {"id", "repository"}:
                raise ValueError(f"{name}: app_store_core_repo requires a pinned App Store core evidence repository")
            if type(pinned_core["id"]) is not int or pinned_core["id"] <= 0:
                raise ValueError(f"{name}: app_store_core_repo id must be a positive integer")
            if not canonical_repository(pinned_core["repository"]):
                raise ValueError(f"{name}: app_store_core_repo repository must be canonical")
        if source_type == "app_store" and core_evidence and pinned_core is None:
            raise ValueError(f"{name}: App Store raw core evidence requires a repository ID pin")
        if source_type == "github" and client["category"] != "legacy" and "core" in client:
            if not isinstance(core_evidence, list) or not core_evidence:
                raise ValueError(f"{name}: active GitHub core claim requires non-empty core_evidence")
        if source_type == "app_store" and "core" in client and client["core"] != "未公开":
            if not core_evidence and not app_store_core_patterns:
                raise ValueError(f"{name}: active App Store core claim requires evidence")
        core_list_sources = 0
        for evidence in core_evidence:
            if not isinstance(evidence, dict):
                raise ValueError(f"{name}: invalid core evidence")
            url, patterns = evidence.get("url"), evidence.get("patterns")
            parsed = urllib.parse.urlparse(str(url))
            if parsed.scheme != "https" or parsed.hostname != "raw.githubusercontent.com":
                raise ValueError(f"{name}: core evidence must be a raw.githubusercontent.com HTTPS URL")
            if pinned_core is not None:
                required_prefix = f"/{pinned_core['repository']}/"
                suffix = parsed.path[len(required_prefix):] if parsed.path.casefold().startswith(required_prefix.casefold()) else ""
                if parsed.query or parsed.fragment or not suffix or "/" not in suffix or ".." in suffix.split("/"):
                    raise ValueError(f"{name}: App Store core evidence must remain in the pinned repository")
            if "patterns" in evidence:
                if set(evidence) != {"url", "patterns"}:
                    raise ValueError(f"{name}: specify exactly one core evidence rule per URL")
                validate_patterns(patterns, name, "core evidence")
            elif "wiki_core_list" in evidence:
                rules = evidence["wiki_core_list"]
                if (set(evidence) != {"url", "wiki_core_list"} or source_type != "github"
                        or client["category"] != "multi_core" or url.casefold() != (
                            "https://raw.githubusercontent.com/wiki/" + client["github_repo"] + "/List-of-supported-cores.md"
                        ).casefold() or not isinstance(rules, dict) or len(rules) < 2):
                    raise ValueError(f"{name}: external core list must use the project's official supported-cores wiki")
                for key, entry in rules.items():
                    if (not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", key) or not isinstance(entry, dict)
                            or set(entry) != {"repository", "label"} or not canonical_repository(entry["repository"])
                            or not isinstance(entry["label"], str) or not re.fullmatch(r"[\w][\w .-]{0,31}", entry["label"])):
                        raise ValueError(f"{name}: invalid documented core identity")
                if len({entry["label"] for entry in rules.values()}) != len(rules):
                    raise ValueError(f"{name}: each documented core needs a distinct label")
                core_list_sources += 1
            else:
                validate_manifest_rule(evidence, client)
                if "submodule_repo" in evidence:
                    pin = evidence["submodule_repo"]
                    if (source_type != "github" or "go_require" not in evidence
                            or not isinstance(pin, dict) or set(pin) != {"id", "repository"}
                            or not positive_integer(pin["id"])
                            or not canonical_repository(pin["repository"])):
                        raise ValueError(f"{name}: Go submodule evidence requires a pinned repository and ID")
                core_list_sources += int("tauri_bundle" in evidence)
        if core_list_sources > 1:
            raise ValueError(f"{name}: declare one authoritative source for the core list")
        for archive in client.get("third_party_archives", []):
            if not isinstance(archive, dict) or not str(archive.get("url", "")).startswith("https://"):
                raise ValueError(f"{name}: invalid third-party archive")
            if "/releases/download/" in archive["url"].lower():
                raise ValueError(f"{name}: third-party archives must link release pages, not binaries")
    return clients


def empty_observations() -> dict[str, Any]:
    return {
        "version": OBSERVATION_VERSION,
        "last_run_at": None,
        "clients": {},
        "health": {
            "attempted": 0,
            "succeeded": 0,
            "coverage": 0.0,
            "anomalies": ["scoped evidence has not been established"],
        },
    }


def load_observations(path: Path = DEFAULT_OBSERVATIONS) -> dict[str, Any]:
    if not path.exists():
        return empty_observations()
    payload = read_json(path)
    if payload.get("version") == 1:
        # V1 predates evidence-scope binding. Reusing it would transfer trust
        # from a different static catalog configuration, so migration is fail-closed.
        return empty_observations()
    if payload.get("version") != OBSERVATION_VERSION or not isinstance(payload.get("clients"), dict):
        raise ValueError(f"observations.json must be version {OBSERVATION_VERSION} with a clients object")
    for cid, record in payload["clients"].items():
        if not isinstance(record, dict):
            raise ValueError(f"{cid}: observation record must be an object")
        for name in ("source", "release", "core_evidence", "historical_release", "github_discovery"):
            if name in record and not isinstance(record[name], dict):
                raise ValueError(f"{cid}: {name} observation must be an object")
    return payload
