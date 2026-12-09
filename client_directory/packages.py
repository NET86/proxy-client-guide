"""Match release attachments and recheck the retained samples with the same rules."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from .catalog import positive_integer, publishable_version, single_line_label


def _select_examples(tag: str, assets: Iterable[dict[str, Any]], rules: dict[str, str]) -> dict[str, Any]:
    version = re.sub(r"^v(?=[0-9])", "", tag)
    patterns = {label: re.compile(expr.replace("{version}", re.escape(version)), re.ASCII | re.IGNORECASE)
                for label, expr in rules.items()}
    examples = {}
    for asset in sorted(assets, key=lambda item: (item["name"], item["id"])):
        labels = [label for label, pattern in patterns.items() if pattern.fullmatch(asset["name"])]
        if len(labels) == 1 and labels[0] not in examples:
            examples[labels[0]] = {key: asset[key] for key in ("id", "name", "size")}
    return {label: examples[label] for label in rules if label in examples}


def uploaded_package_examples(release: dict[str, Any], rules: dict[str, str]) -> dict[str, Any]:
    uploaded = (asset for asset in release["assets"] if asset["state"] == "uploaded"
                and positive_integer(asset["id"]) and positive_integer(asset["size"]))
    return _select_examples(release["tag_name"], uploaded, rules)


def saved_examples_match(release: dict[str, Any], rules: dict[str, str]) -> bool:
    examples = release.get("package_examples")
    if (not isinstance(examples, dict) or not examples or not examples.keys() <= rules.keys()
            or not publishable_version(release.get("version"))
            or not all(positive_integer(release.get(key)) for key in ("repo_id", "release_id", "asset_count"))
            or len(examples) > release["asset_count"]):
        return False
    ids = set()
    names = set()
    for asset in examples.values():
        if (not isinstance(asset, dict) or not positive_integer(asset.get("id"))
                or not positive_integer(asset.get("size")) or not single_line_label(asset.get("name"))
                or asset["id"] in ids or asset["name"] in names):
            return False
        ids.add(asset["id"])
        names.add(asset["name"])
    return _select_examples(release["version"], examples.values(), rules) == examples
