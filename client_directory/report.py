"""Render the public directory from reviewed catalog facts and scoped observations."""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from dataclasses import dataclass
import urllib.parse
from typing import Any

from .catalog import BLOCKED_TEXT, CATEGORY_ORDER, FORBIDDEN_AUTOMATIC_REPLACEMENTS, PLATFORMS, canonical_repository, publishable_version
from .evidence import (
    IDENTITY_CONFLICT_STATES, fresh_timestamp, positive_state, scoped_component,
    display_date, effective_category, effective_observation_components,
    expected_observation_components, parse_time, source_is_confirmed_archived, utc_now, verified_package_labels,
)
from .winget import submission_url

ACTIVE_DAYS = 180
RECENT_DAYS = 365

STATUS_RANK = {"🟢": 0, "🟡": 1, "🕒": 2, "❓": 3, "🔴": 4}
STATUS_LABELS = {
    "🟢": "🟢 近半年有更新",
    "🟡": "🟡 最近更新距今半年至一年",
    "🕒": "🕒 最近更新距今一年以上",
    "❓": "❓ 待确认",
    "🔴": "🔴 历史项目",
}

CATEGORY_TITLES = {
    "mihomo": "Mihomo / Clash 内核客户端",
    "sing_box": "sing-box 内核客户端",
    "multi_core": "多内核客户端",
    "proprietary": "闭源客户端",
    "legacy": "历史项目",
}


def activity_status(client: dict[str, Any], record: dict[str, Any], now: dt.datetime | None = None) -> tuple[str, str]:
    if client["category"] == "legacy":
        return "🔴", "历史项目"
    if source_is_confirmed_archived(client, record):
        source = record.get('source', {})
        if source.get('state') != 'archived' or source.get('observation_state') == 'error':
            return '❓', '已确认归档，来源待重新核验'
        return "🔴", "官方仓库已归档"
    current = now or utc_now()
    for component_name in expected_observation_components(client):
        component = scoped_component(client, record, component_name)
        if not component:
            return "❓", "配置已变更，待重新核验"
        if component.get("observation_state") == "unverified":
            return "❓", "核验结果不明确"
        if component.get("observation_state") == "error":
            return "❓", "核验暂时失败"
        if not positive_state(component_name, component.get("state")):
            return "❓", "来源或版本异常"
        if not fresh_timestamp(parse_time(component.get("last_success_at")), current):
            return "❓", "超过 7 天未成功核验"
    source = record.get("source", {})
    activity_candidates = [
        parse_time(source.get("last_activity_at")),
        parse_time(record.get("release", {}).get("published_at")),
    ]
    activities = [value for value in activity_candidates if value is not None and value <= current]
    if not activities:
        return "❓", "缺少可靠更新时间"
    age = current - max(activities)
    if age <= dt.timedelta(days=ACTIVE_DAYS):
        return "🟢", "近半年有更新"
    if age <= dt.timedelta(days=RECENT_DAYS):
        return "🟡", "最近更新距今半年至一年"
    return "🕒", "最近更新距今一年以上"


def links_for(client: dict[str, Any], record: dict[str, Any], now: dt.datetime | None = None) -> tuple[str, str]:
    source_type = client["source_type"]
    if source_type == "manual":
        return client.get("repository_url", ""), ""

    source = scoped_component(client, record, "source")
    if source_type == "winget_history":
        success = parse_time(source.get("last_success_at"))
        if source.get("state") == "ok" and success and success <= (now or utc_now()):
            return submission_url(client["winget_history"]["pull_number"]), ""
        return "", ""
    if "historical_source_owner_id" in client:
        full_name = source.get("full_name")
        success = parse_time(source.get("last_success_at"))
        if positive_state("source", source.get("state")) and canonical_repository(full_name) and success and success <= (now or utc_now()):
            return f"https://github.com/{full_name}", ""
        return "", ""
    if source.get("state") == "identity_mismatch":
        return "", ""
    download = client.get("download_url", "") if source else ""
    if download and client.get("download_page_url"):
        download = client["download_page_url"]
    if source_type == "github":
        full_name = source.get("full_name") or client["github_repo"]
        repository = f"https://github.com/{full_name}"
        prefix = f"https://github.com/{client['github_repo']}/"
        if download.casefold().startswith(prefix.casefold()):
            download = f"{repository}/{download[len(prefix):]}"
    else:
        repository = client.get("website_url", "")
        if client.get("github_discovery"):
            discovery = scoped_component(client, record, "github_discovery")
            if discovery.get("state") == "verified" and isinstance(discovery.get("full_name"), str):
                repository = f"https://github.com/{discovery['full_name']}"

    if client.get("historical_release"):
        release = scoped_component(client, record, "historical_release")
        pin = client["historical_release"]
        if (release.get("state") in IDENTITY_CONFLICT_STATES or release.get("release_id") != pin["release_id"]
                or release.get("tag") != pin["tag"] or parse_time(release.get("last_success_at")) is None):
            download = ""
    elif client.get("release_source", source_type) in {"github", "app_store"}:
        release = scoped_component(client, record, "release")
        if not release or release.get("state") == "identity_mismatch":
            download = ""
    return repository, download


def icon(value: bool) -> str:
    return "✅" if value else "❌"


def markdown_link(label: str, url: str) -> str:
    label = re.sub(r"([\\\[\]])", r"\\\1", label)
    return f"[{label}]({url})" if url else "—"


def version_label(value: object) -> str | None:
    if not publishable_version(value):
        return None
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+-]*", value) and not value.lower().startswith("www."):
        return value
    longest = max((len(run) for run in re.findall(r"`+", value)), default=0)
    fence = "`" * (longest + 1)
    return f"{fence} {value} {fence}"


def status_display(status: str) -> str:
    return STATUS_LABELS.get(status, status)


def status_detail(status: str, reason: str) -> str:
    display = status_display(status)
    label = display.split(" ", 1)[1] if " " in display else display
    return display if reason == label else f"{display}｜{reason}"


def platform_names(client: dict[str, Any]) -> tuple[str, ...]:
    labels = {
        "macos": "macOS",
        "ios": "iOS",
        "tvos": "tvOS",
        "windows": "Windows",
        "android": "Android",
        "linux": "Linux",
    }
    return tuple(labels[key] for key in PLATFORMS if client["platforms"][key])


def platform_summary(client: dict[str, Any]) -> str:
    return " / ".join(platform_names(client))


def evidence_summary(
    clients: list[dict[str, Any]],
    observations: dict[str, Any],
    now: dt.datetime | None = None,
) -> str:
    current = now or utc_now()
    times: list[dt.datetime] = []
    missing = 0
    records = observations.get("clients", {})
    for client in clients:
        record = records.get(client["id"], {})
        for component_name in effective_observation_components(client, record):
            component = scoped_component(client, record, component_name)
            if not component:
                missing += 1
                continue
            timestamp = parse_time(component.get("last_success_at"))
            if timestamp is None or timestamp > current:
                missing += 1
            else:
                times.append(timestamp)
    if not times:
        return "核验：暂无成功记录。"
    earliest = display_date(min(times)).isoformat()
    latest = display_date(max(times)).isoformat()
    suffix = f"；{missing} 项待成功核验" if missing else ""
    if earliest == latest:
        return f"核验：最近成功日期 {latest}{suffix}（北京时间，下同）。"
    return f"核验：成功记录 {earliest} 至 {latest}{suffix}（北京时间，下同）。"


def core_description(client: dict[str, Any], record: dict[str, Any], now: dt.datetime) -> str:
    fallback = client.get("core", "")
    if client["category"] != "multi_core":
        return fallback
    for item in client.get("core_evidence", []):
        if "tauri_bundle" in item:
            field = "bundled_cores"
            allowed = list(item["tauri_bundle"]["cores"].values())
            break
        if "wiki_core_list" in item:
            field = "documented_cores"
            allowed = [entry["label"] for entry in item["wiki_core_list"].values()]
            break
    else:
        return fallback
    evidence = scoped_component(client, record, "core_evidence")
    source = scoped_component(client, record, "source")
    labels = evidence.get(field)
    success = parse_time(evidence.get("last_success_at"))
    if (not isinstance(labels, list) or len(labels) < 2 or success is None or success > now
            or type(source.get("repo_id")) is not int or source["repo_id"] != evidence.get("repo_id")
            or source.get("state") == "identity_mismatch"):
        return "多内核（清单待核验）"
    approved = [label for label in allowed if label in labels]
    if len(approved) != len(labels):
        return "多内核（清单待核验）"
    text = f"多内核（{' / '.join(approved)}）"
    if (evidence.get("state") != "ok" or source.get("state") not in {"ok", "archived"}
            or evidence.get("observation_state") != "fresh" or source.get("observation_state") != "fresh"
            or not fresh_timestamp(parse_time(source.get("last_success_at")), now)
            or not fresh_timestamp(success, now)):
        text += "（上次成功核验）"
    return text


def release_package_line(client: dict[str, Any], record: dict[str, Any], now: dt.datetime) -> str:
    if not client.get("release_packages"):
        return ""
    release = scoped_component(client, record, "release")
    source = scoped_component(client, record, "source")
    if (type(source.get("repo_id")) is not int or release.get("repo_id") != source["repo_id"]
            or source.get("state") == "identity_mismatch" or release.get("state") in IDENTITY_CONFLICT_STATES):
        return ""
    labels = verified_package_labels(client, release)
    if not labels:
        return ""
    current = all(component.get("observation_state") == "fresh" and component.get("state") == "ok"
                  and fresh_timestamp(parse_time(component.get("last_success_at")), now) for component in (source, release))
    title = "本版已核验发布包" if current else "上次已核验发布包"
    return f"- {title}：{' / '.join(labels)}"


def component_warning(component_name: str, component: dict[str, Any]) -> str | None:
    state = component.get("state", "unknown")
    unresolved = state not in {"ok", "archived", "manual"}
    pending = " 未确认恢复。" if unresolved else ""
    if component_name == "内核说明" and state == "identity_mismatch":
        return "内核源码仓库身份或状态已变更，待重新确认。"
    if state in IDENTITY_CONFLICT_STATES and component.get("observation_state") in {"error", "unverified"}:
        return f"{component_name}核验未完成；身份异常未确认恢复，下载入口保持隐藏。"
    if component.get("observation_state") == "error":
        last_success = parse_time(component.get("last_success_at"))
        if last_success:
            return (
                f"{component_name}核验失败；"
                f"最近成功核验 {display_date(last_success).isoformat()}。"
                f"保留已确认记录。{pending}"
            )
        return f"{component_name}核验失败。{pending}"
    if component.get("observation_state") == "unverified":
        reason = component.get("unverified_reason", "unknown")
        if reason == "region_missing":
            return f"{component_name}在指定 App Store 区域无结果；保留已配置入口。{pending}"
        return f"{component_name}核验结果不明确；保留已配置入口。{pending}"
    state = component.get("state")
    messages = {
        ("WinGet 历史记录", "missing"): "原作者提交记录或该提交中的安装清单暂不可用。",
        ("WinGet 历史记录", "identity_mismatch"): "原作者、合并记录或安装清单与已核验证据不一致，历史版本待确认。",
        ("历史源码", "missing"): "原作者历史源码仓库暂不可用。",
        ("历史源码", "disabled"): "原作者历史源码仓库已关闭。",
        ("历史源码", "identity_mismatch"): "历史源码仓库或所有者身份已变化，原官方来源待确认。",
        ("项目来源", "missing"): "项目来源暂不可用；保留已配置入口。",
        ("项目来源", "disabled"): "项目来源已关闭；保留已配置入口。",
        ("项目来源", "identity_mismatch"): "项目身份与已确认记录不一致；下载入口已隐藏。",
        ("项目来源", "region_missing"): "指定 App Store 区域无结果。",
        ("版本", "missing"): "已确认版本不可用；保留原记录。",
        ("版本", "rollback"): "版本时间早于已确认记录；保留原记录。",
        ("版本", "identity_mismatch"): "版本身份与已确认记录不一致；下载入口已隐藏。",
        ("版本", "assets_missing"): "版本页可用但缺少安装文件；待确认。",
        ("版本", "region_missing"): "指定 App Store 区域无版本结果。",
        ("历史版本", "missing"): "原官方下载页暂不可用，待核验。",
        ("历史版本", "identity_mismatch"): "历史版本身份不一致；下载入口已隐藏。",
        ("历史版本", "asset_mismatch"): "历史版本安装文件发生变化；下载入口已隐藏。",
        ("内核说明", "missing"): "内核说明不可用；保留原记录。",
        ("内核说明", "mismatch"): "内核说明发生变化；保留原记录。",
    }
    return messages.get((component_name, state))


@dataclass(frozen=True)
class DirectoryRow:
    client: dict[str, Any]
    record: dict[str, Any]
    category: str
    status: str
    reason: str
    repository: str
    download: str

    @classmethod
    def from_record(cls, client: dict[str, Any], record: dict[str, Any], now: dt.datetime) -> DirectoryRow:
        status, reason = activity_status(client, record, now)
        repository, download = links_for(client, record, now)
        return cls(client, record, effective_category(client, record), status, reason, repository, download)

    @property
    def anchor(self) -> str:
        client_id = self.client["id"]
        if re.fullmatch(r"[a-z0-9-]+", client_id):
            return f"client-{client_id}"
        return "client-id_" + client_id.encode().hex()

    def detail_link(self) -> str:
        return markdown_link(self.client["name"], "#" + self.anchor)

    def table_order(self) -> tuple[Any, ...]:
        return (
            STATUS_RANK[self.status],
            *(-int(self.client["platforms"][key]) for key in PLATFORMS),
            self.client["name"].casefold(),
        )


def sort_key(client: dict[str, Any], record: dict[str, Any], now: dt.datetime) -> tuple[Any, ...]:
    row = DirectoryRow.from_record(client, record, now)
    return (CATEGORY_ORDER[row.category], *row.table_order())


def device_index(rows: list[DirectoryRow]) -> list[str]:
    groups: dict[tuple[str, ...], list[str]] = {}
    for row in sorted(rows, key=lambda item: item.client["name"].casefold()):
        if row.category != "legacy" and row.status != "❓" and row.download:
            systems = platform_names(row.client)
            groups.setdefault(systems, []).append(row.detail_link())
    if not groups:
        return []
    lines = [
        "## 按设备查找代理客户端",
        "",
        "每行列出支持同一组系统、且官方下载来源已核验的客户端。点击名称查看版本和下载地址。",
        "",
        "| 支持的系统 | 客户端 |",
        "| --- | --- |",
    ]
    for systems in sorted(groups, key=lambda item: (len(item), item)):
        lines.append(f"| {'、'.join(systems)} | {'、'.join(groups[systems])} |")
    return [*lines, ""]


def render_readme(clients: list[dict[str, Any]], observations: dict[str, Any], now: dt.datetime | None = None) -> str:
    current = now or utc_now()
    records = observations.get("clients", {})
    lines = [
        "# Clash、Mihomo 与 sing-box 代理客户端下载指南",
        "",
        '<a name="代理客户端导航"></a>',
        "",
        "<!-- 本 README 由 scripts/build_readme.py 从 data/clients.json 与 data/observations.json 生成。 -->",
        "",
        "查找适用于 Windows、Mac（macOS）、Linux、安卓（Android）、iPhone（iOS）和 Apple TV（tvOS）的代理客户端。"
        "比较支持平台、内核和维护状态，再前往原项目的 GitHub 发布页、官网或 App Store 下载。",
        "",
        evidence_summary(clients, observations, current),
        "",
    ]
    rows = [DirectoryRow.from_record(client, records.get(client["id"], {}), current) for client in clients]
    groups: dict[str, list[DirectoryRow]] = {category: [] for category in CATEGORY_ORDER}
    for row in rows:
        groups[row.category].append(row)
    lines.extend(device_index(rows))
    if groups["legacy"]:
        lines.extend(["停更或归档客户端的旧版本和来源记录见[历史项目](#历史项目)。", ""])
    lines.extend([
        "> 🟢 近半年有更新，🟡 最近更新距今半年至一年，🕒 最近更新距今一年以上，❓ 待确认，🔴 历史项目。",
        "",
    ])
    for category, group in groups.items():
        if not group:
            continue
        lines.extend([f"## {CATEGORY_TITLES[category]}", ""])
        if category == "legacy":
            lines.extend(["表中列出可追溯的原项目来源。第三方下载仅作历史资料，未与原官方版本核对。", ""])
        lines.extend([
            "| 客户端 | 状态 | macOS | iOS | tvOS | Windows | Android | Linux | 官方来源 | 下载 |",
            "| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | --- | --- |",
        ])
        for row in sorted(group, key=DirectoryRow.table_order):
            client = row.client
            repository, download = row.repository, row.download
            if category == "legacy":
                source_label = "原官方仓库" if client["source_type"] == "github" else "原项目"
                if client["source_type"] == "winget_history":
                    source_label = "作者提交记录"
            else:
                source_host = urllib.parse.urlparse(repository).hostname if repository else None
                source_label = "官方仓库" if client["source_type"] == "github" or source_host == "github.com" else "官网"
            if category == "legacy" and client["source_type"] == "github":
                download_label = "原官方下载页"
            elif urllib.parse.urlparse(download).hostname == "apps.apple.com":
                download_label = "App Store"
            elif row.status == "❓":
                download_label = "下载页"
            else:
                download_label = "官方下载"
            platform = client["platforms"]
            lines.append(
                f"| {row.detail_link()} | {row.status} | {icon(platform['macos'])} | {icon(platform['ios'])} | {icon(platform['tvos'])} | "
                f"{icon(platform['windows'])} | {icon(platform['android'])} | {icon(platform['linux'])} | "
                f"{markdown_link(source_label, repository)} | {markdown_link(client['name'] + ' ' + download_label, download)} |"
            )
        lines.append("")
    lines.extend([
        "## 项目详情",
        "",
    ])
    for row in sorted(rows, key=lambda item: (CATEGORY_ORDER[item.category], item.client["name"].casefold())):
        client, record = row.client, row.record
        rendered_category = row.category
        repository, download = row.repository, row.download
        notes = [
            str(value).rstrip("。；")
            for value in (client.get("compatibility_note"), client.get("source_note"))
            if value
        ]
        if source_is_confirmed_archived(client, record):
            notes.append("GitHub 官方仓库已归档，已自动归入历史项目")
        note_text = "；".join(notes) + "。" if notes else ""
        warnings: list[str] = []
        component_labels = {
            "source": "项目来源",
            "release": "版本",
            "historical_release": "历史版本",
            "core_evidence": "内核说明",
        }
        if client["source_type"] == "winget_history":
            component_labels["source"] = "WinGet 历史记录"
        elif "historical_source_owner_id" in client:
            component_labels["source"] = "历史源码"
        for component_key in effective_observation_components(client, record):
            component_label = component_labels[component_key]
            component = scoped_component(client, record, component_key)
            if component:
                warning = component_warning(component_label, component)
                if warning:
                    warnings.append(warning.rstrip("。；"))
        if client.get("github_discovery"):
            discovery = scoped_component(client, record, "github_discovery")
            if discovery.get("state") == "candidate":
                warnings.append("发现 GitHub 候选仓库，但身份未达到自动确认门槛")
            elif discovery.get("observation_state") == "error" and discovery.get("state") == "verified":
                warnings.append("GitHub 仓库发现核验暂时失败，保留上次确认来源")
        verification = f"{'；'.join(warnings)}。" if warnings else ""

        lines.extend([
            f'<a name="{row.anchor}"></a>',
            "",
            f"### {client['name']}",
            "",
            f"- 分类：{CATEGORY_TITLES[rendered_category]}",
            f"- 状态：{status_detail(row.status, row.reason)}",
            f"- 平台：{platform_summary(client)}",
        ])
        core = core_description(client, record, current)
        if core:
            lines.append(f"- 内核：{core}")
        elif rendered_category != "legacy":
            lines.append("- 内核：未确认")
        if rendered_category == "legacy":
            historical = scoped_component(client, record, "historical_release") if client.get("historical_release") else {}
            historical_version = historical.get("tag")
            version_title = "已核验历史版本" if client.get("historical_release") else "最后版本"
            if client["source_type"] == "winget_history" and repository:
                source = scoped_component(client, record, "source")
                historical_version = source["manifest"]["version"]
                fresh = source.get("observation_state") == "fresh" and fresh_timestamp(parse_time(source.get("last_success_at")), current)
                version_title = "已核验 Windows 历史版本" if fresh else "上次核验的 Windows 历史版本"
            if not historical_version and source_is_confirmed_archived(client, record):
                release = scoped_component(client, record, "release")
                if positive_state("release", release.get("state")):
                    historical_version = release.get("version")
            archives = client.get("third_party_archives", [])
            if repository:
                title = "原作者 WinGet 记录" if client["source_type"] == "winget_history" else "原官方来源"
                lines.append(f"- {title}：{markdown_link(repository, repository)}")
            if download:
                lines.append(f"- 原官方下载：{markdown_link(download, download)}")
            if rendered_version := version_label(historical_version):
                lines.append(f"- {version_title}：{rendered_version}")
                if packages := release_package_line(client, record, current):
                    lines.append(packages)
            if note_text:
                lines.append(f"- 说明：{note_text}")
            if archives:
                archive_text = "；".join(markdown_link(archive["url"], archive["url"]) for archive in archives)
                lines.append(f"- 第三方下载：{archive_text}")
            if verification:
                lines.append(f"- 核验：{verification}")
        else:
            release = scoped_component(client, record, "release")
            version_text = "待确认"
            published = parse_time(release.get("published_at"))
            rendered_version = version_label(release.get("version"))
            if rendered_version and published:
                version_text = f"{rendered_version}（{display_date(published).isoformat()}）"
            lines.extend([
                f"- 官方来源：{markdown_link(repository, repository) if repository else '待确认'}",
                f"- 下载：{markdown_link(download, download) if download else '待确认'}",
                f"- 版本：{version_text}",
            ])
            packages = release_package_line(client, record, current)
            if packages:
                lines.append(packages)
            website_url = client.get("website_url", "")
            if client["source_type"] == "app_store" and website_url and repository != website_url:
                lines.append(f"- 官网：{markdown_link(website_url, website_url)}")
            if note_text:
                lines.append(f"- 说明：{note_text}")
            if verification:
                lines.append(f"- 核验：{verification}")
        lines.append("")
    lines.extend([
        "## 收录原则",
        "",
        "- 在用客户端须有明确的用途、支持平台，以及可核验的官方下载入口。只有第三方镜像或身份待确认的项目不会新增到在用目录。",
        "- “官方仓库”指项目公开的代码仓库。开源许可请查阅各项目的许可证。“闭源客户端”表示项目未公开客户端源码。",
        "- 官方 GitHub 仓库归档后，客户端自动移入历史项目。",
        "- 历史条目保留原作者和发布记录，仅在收录有误、与目录无关或重复时移除。",
        "",
        "## 核验规则",
        "",
        "- 根据 GitHub 仓库编号或 App Store 应用编号和发布者核对来源身份。仓库改名或迁移后自动跟随，身份冲突时隐藏下载入口并标记为待确认。",
        "- 原仓库编号失效后，有独立官方来源的项目可自动查找新仓库。只有原开发者身份一致，或两个不同的官方域名均指向同一仓库时，才确认新地址。",
        "- 网络错误、GitHub 暂无最新发布或指定地区的 App Store 查不到应用时，标记为待确认，保留此前的官方入口。更改来源配置后需重新核验。",
        "- 配置了官方打包清单的多内核客户端会自动更新已识别的内核。遇到未知组件时，详情会标出上次成功核验的清单。",
        "- “本版已核验发布包”列出同一次官方 GitHub 发布查询中确认的安装包或 Web 包。新版本暂缺上次核验到的平台包时会复查一次。平台栏也包括通过商店等其他渠道提供的版本。",
        "- 历史项目保留原项目链接，同名分支、继任项目或镜像不会自动替换原来源。",
        "- 官方最新版本回退时，先保留已确认版本。连续两次查到同一旧版本后才更新。",
        "- 核验范围包括发布来源和版本信息。安装包安全性需另行验证。[来源与版权说明](NOTICE.md)",
        "",
    ])
    return "\n".join(lines).rstrip() + "\n"


def validate_readme(text: str, clients: list[dict[str, Any]]) -> None:
    lower = text.lower()
    leaked = [value for value in BLOCKED_TEXT if value.lower() in lower]
    if leaked:
        raise ValueError(f"Blocked advertising text leaked: {', '.join(leaked)}")
    if "/releases/download/" in lower:
        raise ValueError("Direct binary links are forbidden")
    for replacement in FORBIDDEN_AUTOMATIC_REPLACEMENTS:
        if replacement in lower:
            raise ValueError(f"Derivative fork leaked into directory: {replacement}")
    # Internal maintenance vocabulary is checked only in controlled policy
    # copy. Remote version/repository strings are factual data and must not
    # block publication merely because they contain words such as "lookup".
    sections = re.split(r"(?m)^## ", text)
    policy = [section for section in sections[1:] if section.partition("\n")[0] in {"收录原则", "核验规则"}]
    controlled_copy = "\n".join([sections[0], *policy]) if len(policy) == 2 else text
    for jargon in ("`LKG`", "`scope`", "`pin`", "canonical `", " unverified ", " failover", "lookup", "报警"):
        if jargon in controlled_copy:
            raise ValueError(f"Maintenance jargon leaked into README: {jargon}")
    headings = Counter(line[4:] for line in text.splitlines() if line.startswith("### "))
    for client in clients:
        if headings[client["name"]] != 1:
            raise ValueError(f"README must contain exactly one detail section for {client['name']}")
