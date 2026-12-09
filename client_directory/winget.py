"""Verify a publisher's historical WinGet submission at its original merge commit."""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
from collections.abc import Callable
from typing import Any

from .evidence import (
    ObservationError,
    failure_record,
    iso,
    negative_record,
    positive_record,
    require_not_future,
    source_scope,
)

WINGET_REPO_ID = 197275551
WINGET_REPOSITORY = "microsoft/winget-pkgs"


def submission_url(number: int) -> str:
    return f"https://github.com/{WINGET_REPOSITORY}/pull/{number}"


def _matches_submission(pr: dict, pin: dict, now: dt.datetime) -> bool:
    user = pr.get("user")
    base = pr.get("base")
    repo = base.get("repo") if isinstance(base, dict) else None
    if (not isinstance(user, dict) or not isinstance(repo, dict) or type(pr.get("merged")) is not bool
            or not all(isinstance(value, str) for value in (pr.get("state"), pr.get("html_url"), repo.get("full_name")))
            or not all(type(value) is int for value in (user.get("id"), repo.get("id"), pr.get("id"), pr.get("number")))):
        raise ObservationError("Incomplete WinGet pull request metadata")
    if not pr["merged"] or pr.get("state") != "closed":
        return False
    require_not_future(pr.get("merged_at"), now, "WinGet pull request merge")
    if not isinstance(pr.get("merge_commit_sha"), str):
        raise ObservationError("Incomplete WinGet merge commit")
    return (repo["id"] == WINGET_REPO_ID and repo.get("full_name") == WINGET_REPOSITORY
            and pr["number"] == pin["pull_number"] and pr["id"] == pin["pull_id"] and user["id"] == pin["author_id"]
            and pr.get("html_url") == submission_url(pin["pull_number"]) and pr.get("merge_commit_sha") == pin["merge_commit"])


def _matches_manifest(file: dict, path: str, pin: dict) -> bool:
    encoded = file.get("content")
    if (file.get("encoding") != "base64" or not isinstance(encoded, str) or type(file.get("size")) is not int
            or not isinstance(file.get("type"), str) or not isinstance(file.get("path"), str)):
        raise ObservationError("Incomplete WinGet manifest content")
    raw = base64.b64decode("".join(encoded.splitlines()), validate=True)
    if len(raw) != file["size"]:
        raise ObservationError("Truncated WinGet manifest content")
    if (file.get("type") != "file" or file.get("path") != path
            or hashlib.sha256(raw).hexdigest() != pin["manifest_sha256"]):
        return False
    lines = raw.decode("utf-8-sig").splitlines()
    return all(lines.count(line) == 1 for line in (
        f"PackageIdentifier: {pin['package_id']}", f"PackageVersion: {pin['version']}", "ManifestType: installer"))


def audit_winget_history(
    client: dict[str, Any], old: dict[str, Any], now: dt.datetime, token: str | None,
    request: Callable[..., dict[str, Any] | None],
) -> tuple[dict[str, Any], list[str], bool]:
    pin = client["winget_history"]
    scope, stamp = source_scope(client), iso(now)
    previous = old.get("source")
    api = f"https://api.github.com/repositories/{WINGET_REPO_ID}"
    package, version = pin["package_id"], pin["version"]
    path = f"manifests/{package[0].lower()}/{package.replace('.', '/')}/{version}/{package}.installer.yaml"
    try:
        pr = request(f"{api}/pulls/{pin['pull_number']}", token)
        if pr is None:
            state = "missing"
        elif not _matches_submission(pr, pin, now):
            state = "identity_mismatch"
        else:
            file = request(f"{api}/contents/{path}?ref={pin['merge_commit']}", token)
            if file is None:
                state = "missing"
            elif not _matches_manifest(file, path, pin):
                state = "identity_mismatch"
            else:
                source = positive_record(previous, stamp, scope, state="ok", manifest=dict(pin))
                return {"source": source}, [], True
        source = negative_record(previous, stamp, scope, state)
        return {"source": source}, [f"{client['id']}: historical WinGet evidence {state}"], False
    except (OSError, ValueError, ObservationError) as exc:
        return {"source": failure_record(previous, stamp, str(exc), scope)}, [str(exc)], False
