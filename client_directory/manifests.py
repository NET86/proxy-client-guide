"""Read evidence from Go module and Tauri bundle manifests without running upstream code."""

from __future__ import annotations

import json
import posixpath
import re
from typing import Any, Iterator
from urllib.parse import urlsplit


class ManifestMismatch(ValueError):
    """A fetched manifest does not unambiguously establish the configured claim."""


GO_MODULE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._~-]*(?:/[A-Za-z0-9][A-Za-z0-9._~-]*)+")
GO_VERSION = re.compile(
    r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
GO_TOKEN = re.compile(r"""\s+|//.*|"[^"\\]*"|[()]|(?:[^()\s/"'`]|/(?![/*]))+""")


def go_directives(text: str) -> Iterator[tuple[str, list[str], str]]:
    """Yield directive, arguments and line comment, respecting directive blocks."""
    block = ""
    for line in text.splitlines():
        words = []
        comment = ""
        offset = 0
        while offset < len(line):
            match = GO_TOKEN.match(line, offset)
            if match is None:
                raise ManifestMismatch("unsupported quoting in go.mod")
            token = match.group()
            offset = match.end()
            if token.startswith("//"):
                comment = token[2:].strip()
                break
            if token.isspace():
                continue
            if token.startswith('"'):
                if (not words and not block) or token[1:-1] in {"(", ")"}:
                    raise ManifestMismatch("unexpected quoted directive in go.mod")
                token = token[1:-1]
            words.append(token)
        if not words:
            continue
        if block and words == [")"]:
            block = ""
        elif not block and len(words) == 2 and words[1] == "(":
            block = words[0]
        elif "(" in words or ")" in words:
            raise ManifestMismatch("malformed directive block in go.mod")
        elif block:
            yield block, words, comment
        else:
            yield words[0], words[1:], comment
    if block:
        raise ManifestMismatch("unterminated directive block in go.mod")


def declared_module(text: str) -> str:
    declarations = [args for key, args, _ in go_directives(text) if key == "module"]
    if len(declarations) != 1 or len(declarations[0]) != 1:
        raise ManifestMismatch("go.mod must declare exactly one module")
    return declarations[0][0]


def local_dependency(text: str, module: str) -> str | None:
    """Confirm a direct require. Return the local module to check for an active replace."""
    requirements = []
    replacements = {}
    excluded = set()
    declarations = []
    for key, args, comment in go_directives(text):
        if key == "module":
            declarations.append(args)
        if args[:1] != [module]:
            continue
        if key == "require":
            if len(args) != 2 or not GO_VERSION.fullmatch(args[1]) or re.match(r"indirect\b", comment):
                raise ManifestMismatch(f"{module} is not a direct versioned requirement")
            requirements.append(args[1])
        elif key == "exclude":
            if len(args) != 2 or not GO_VERSION.fullmatch(args[1]):
                raise ManifestMismatch(f"invalid exclusion for {module}")
            excluded.add(args[1])
        elif key == "replace":
            if args.count("=>") != 1:
                raise ManifestMismatch(f"invalid replacement for {module}")
            separator = args.index("=>")
            if separator not in (1, 2):
                raise ManifestMismatch(f"invalid replacement for {module}")
            version = args[1] if separator == 2 else ""
            if version and not GO_VERSION.fullmatch(version):
                raise ManifestMismatch(f"invalid replacement version for {module}")
            if version in replacements:
                raise ManifestMismatch(f"ambiguous replacement for {module}")
            replacements[version] = args[separator + 1:]
    if len(declarations) != 1 or len(declarations[0]) != 1:
        raise ManifestMismatch("go.mod must declare exactly one module")
    if len(requirements) != 1 or requirements[0] in excluded:
        raise ManifestMismatch(f"missing or ambiguous direct requirement for {module}")
    target = replacements.get(requirements[0], replacements.get(""))
    if target is None or (len(target) == 2 and target[0] == module and GO_VERSION.fullmatch(target[1])):
        return None
    if len(target) == 1 and target[0].startswith(("./", "../")):
        return target[0]
    raise ManifestMismatch(f"replacement changes the module identity of {module}")


def local_module_url(url: str, directory: str) -> str:
    parsed = urlsplit(url)
    parts = parsed.path.lstrip("/").split("/", 3)
    if (parsed.scheme != "https" or parsed.netloc != "raw.githubusercontent.com" or parsed.query or parsed.fragment
            or len(parts) != 4 or not re.fullmatch(r"[0-9a-fA-F]{40}", parts[2])):
        raise ManifestMismatch("local Go replacements require an immutable repository URL")
    if not all(re.fullmatch(r"[A-Za-z0-9_.-]+", segment) for segment in directory.split("/")):
        raise ManifestMismatch("unsupported local Go module path")
    path = posixpath.normpath(posixpath.join(posixpath.dirname(parts[3]), directory, "go.mod"))
    if path.startswith(("../", "/")) or path == parts[3]:
        raise ManifestMismatch("local Go replacement is outside the repository or refers to itself")
    return f"https://raw.githubusercontent.com/{parts[0]}/{parts[1]}/{parts[2]}/{path}"


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ManifestMismatch(f"duplicate field in bundle configuration: {key}")
        result[key] = value
    return result


def bundled_cores(text: str, rule: dict[str, Any], minimum: int) -> list[str]:
    try:
        config = json.loads(text, object_pairs_hook=_unique_fields)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ManifestMismatch("invalid Tauri bundle JSON") from exc
    bundle = config.get("bundle") if isinstance(config, dict) else None
    binaries = bundle.get("externalBin") if isinstance(bundle, dict) else None
    if not isinstance(binaries, list) or not all(isinstance(value, str) for value in binaries):
        raise ManifestMismatch("bundle.externalBin must be an array of binary paths")
    actual = set(binaries)
    if len(actual) != len(binaries):
        raise ManifestMismatch("duplicate binary in bundle.externalBin")
    stable = rule["cores"]
    companions = rule.get("companions", {})
    unknown = actual.difference(stable, companions, rule.get("helpers", []))
    if unknown:
        raise ManifestMismatch(f"unreviewed bundle binary: {min(unknown)[:120]}")
    if any(base not in actual for name, base in companions.items() if name in actual):
        raise ManifestMismatch("a companion binary is present without its stable core")
    labels = [label for binary, label in stable.items() if binary in actual]
    if len(labels) < minimum:
        raise ManifestMismatch("stable cores no longer support the reviewed category")
    return labels


WIKI_CORE = re.compile(
    r"[-*+][ \t]+(?:([A-Za-z0-9_-]+)[ \t]+core[ \t]+\[(https://github\.com/[^()\s\]]+)\]\(\2\)"
    r"|\[([A-Za-z0-9_-]+)[ \t]+core\]\((https://github\.com/[^()\s\]]+)\))", re.IGNORECASE | re.ASCII,
)


def documented_cores(text: str, rules: dict[str, Any]) -> list[str]:
    """Read the official list bounded by its title and the separate geodata section."""
    lines = [line.rstrip() for line in text.removeprefix("\ufeff").splitlines() if line.strip()]
    # Up to three leading spaces are ordinary Markdown. Four form a code example.
    lines = [line.lstrip(" ") if not line.startswith("    ") else line for line in lines]
    if not lines or lines[0] != "## 支持的核心列表" or lines.count("### GEO") != 1:
        raise ManifestMismatch("supported-core list boundaries changed")
    end = lines.index("### GEO")
    if any(not re.fullmatch(r"[-*+][ \t]+https://github\.com/[\w.-]+/[\w.-]+/?", line) for line in lines[end + 1:]):
        raise ManifestMismatch("unrecognized content after the supported-core list")
    found = set()
    section = False
    for line in lines[1:end]:
        if re.fullmatch(r"### [\w -]+", line):
            section = True
            continue
        row = WIKI_CORE.fullmatch(line)
        if not section or row is None:
            raise ManifestMismatch("unrecognized entry in the official supported-core list")
        key = (row[1] or row[3]).casefold()
        entry = rules.get(key)
        link = row[2] or row[4]
        repository = link[len("https://github.com/"):].casefold().removesuffix("/releases")
        if not entry or repository != entry["repository"].casefold() or key in found:
            raise ManifestMismatch(f"unreviewed or duplicate external core identity: {key}")
        found.add(key)
    if len(found) < 2:
        raise ManifestMismatch("official list no longer establishes multiple external cores")
    return [entry["label"] for key, entry in rules.items() if key in found]


def validate_manifest_rule(item: dict[str, Any], client: dict[str, Any]) -> None:
    name = client["name"]
    if len(set(item) - {"external_repo_id", "submodule_repo"}) != 2 or "url" not in item:
        raise ValueError(f"{name}: specify exactly one core evidence rule per URL")
    parsed = urlsplit(item["url"])
    path = parsed.path
    parts = path.strip("/").split("/", 3)
    if (parsed.netloc != "raw.githubusercontent.com" or parsed.query or parsed.fragment or len(parts) != 4
            or not all(parts) or parts[0].casefold() == "wiki" or ".." in path.split("/")):
        raise ValueError(f"{name}: manifest evidence needs a raw repository file path")
    external = client["source_type"] == "github" and "/".join(parts[:2]).casefold() != client["github_repo"].casefold()
    if external:
        if type(item.get("external_repo_id")) is not int or item["external_repo_id"] <= 0:
            raise ValueError(f"{name}: external manifest repository requires a positive external_repo_id")
    elif "external_repo_id" in item:
        raise ValueError(f"{name}: external_repo_id is only for a separate repository")
    if "go_require" in item or "go_module" in item:
        module = item.get("go_require", item.get("go_module"))
        if not path.endswith("/go.mod") or not isinstance(module, str) or not GO_MODULE.fullmatch(module):
            raise ValueError(f"{name}: Go evidence requires a go.mod URL and a canonical module name")
        return
    rule = item.get("tauri_bundle")
    if (not isinstance(rule, dict) or set(rule) - {"cores", "companions", "helpers"}
            or not path.endswith("/tauri.conf.json") or client.get("source_type") != "github"
            or not path.casefold().startswith(f"/{client['github_repo']}/".casefold())):
        raise ValueError(f"{name}: bundle evidence requires the client's own Tauri configuration")
    cores, companions, helpers = rule.get("cores"), rule.get("companions", {}), rule.get("helpers", [])
    if (not isinstance(cores, dict) or not cores or not isinstance(companions, dict) or not isinstance(helpers, list)
            or not all(isinstance(label, str) and label.strip() and label.isprintable() for label in cores.values())
            or len(set(cores.values())) != len(cores)
            or not all(isinstance(base, str) and base in cores for base in companions.values())):
        raise ValueError(f"{name}: invalid reviewed bundle cores or companions")
    names = [*cores, *companions, *helpers]
    if (not all(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", value)
                and not {".", ".."}.intersection(value.split("/")) for value in names)
            or len(set(names)) != len(names)):
        raise ValueError(f"{name}: bundle binary paths must be distinct and relative")
    if client["category"] == "multi_core":
        if len(cores) < 2:
            raise ValueError(f"{name}: multi-core bundle requires at least two reviewed cores")
    elif list(cores.values()) != [client.get("core")]:
        raise ValueError(f"{name}: bundle core must match the reviewed category and core")
