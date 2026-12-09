# Clash、Mihomo 与 sing-box 代理客户端下载指南

<a name="代理客户端导航"></a>

<!-- 本 README 由 scripts/build_readme.py 从 data/clients.json 与 data/observations.json 生成。 -->

查找适用于 Windows、Mac（macOS）、Linux、安卓（Android）、iPhone（iOS）和 Apple TV（tvOS）的代理客户端。比较支持平台、内核和维护状态，再前往原项目的 GitHub 发布页、官网或 App Store 下载。

核验：最近成功日期 2026-12-09（北京时间，下同）。

## 按设备查找代理客户端

每行列出支持同一组系统、且官方下载来源已核验的客户端。点击名称查看版本和下载地址。

| 支持的系统 | 客户端 |
| --- | --- |
| Android | [AsteriskMETA](#client-asteriskmeta)、[Clash Meta for Android](#client-clash-meta-android) |
| macOS | [ClashX Meta](#client-clashx-meta) |
| macOS、iOS | [Egern](#client-egern) |
| macOS、Windows、Linux | [Clash Nyanpasu](#client-clash-nyanpasu)、[Clash Verge Rev](#client-clash-verge-rev)、[Clash-Party](#client-clash-party)、[MetaCubeXD](#client-metacubexd)、[Sparkle](#client-sparkle)、[v2rayN](#client-v2rayn) |
| macOS、iOS、tvOS | [Clash](#client-hako)、[Loon](#client-loon)、[Quantumult X](#client-quantumult-x)、[Shadowrocket](#client-shadowrocket)、[Surge](#client-surge) |
| macOS、Windows、Android、Linux | [Bettbox](#client-bettbox)、[FlClash](#client-flclash) |
| macOS、iOS、Windows、Android、Linux | [ClashMi](#client-clashmi)、[Hiddify](#client-hiddify) |
| macOS、iOS、tvOS、Windows、Android | [Stash](#client-stash) |
| macOS、iOS、tvOS、Windows、Android、Linux | [Karing](#client-karing)、[sing-box](#client-sing-box) |

停更或归档客户端的旧版本和来源记录见[历史项目](#历史项目)。

> 🟢 近半年有更新，🟡 最近更新距今半年至一年，🕒 最近更新距今一年以上，❓ 待确认，🔴 历史项目。

## Mihomo / Clash 内核客户端

| 客户端 | 状态 | macOS | iOS | tvOS | Windows | Android | Linux | 官方来源 | 下载 |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | --- | --- |
| [Clash](#client-hako) | 🟢 | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | [官方仓库](https://github.com/ProjectClash/Clash) | [Clash App Store](https://apps.apple.com/app/id6794257189) |
| [ClashMi](#client-clashmi) | 🟢 | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | [官方仓库](https://github.com/KaringX/clashmi) | [ClashMi 官方下载](https://github.com/KaringX/clashmi/releases) |
| [Bettbox](#client-bettbox) | 🟢 | ✅ | ❌ | ❌ | ✅ | ✅ | ✅ | [官方仓库](https://github.com/appshubcc/Bettbox) | [Bettbox 官方下载](https://github.com/appshubcc/Bettbox/releases) |
| [FlClash](#client-flclash) | 🟢 | ✅ | ❌ | ❌ | ✅ | ✅ | ✅ | [官方仓库](https://github.com/concord-net/FlClash) | [FlClash 官方下载](https://github.com/concord-net/FlClash/releases) |
| [Clash Verge Rev](#client-clash-verge-rev) | 🟢 | ✅ | ❌ | ❌ | ✅ | ❌ | ✅ | [官方仓库](https://github.com/clash-verge-rev/clash-verge-rev) | [Clash Verge Rev 官方下载](https://github.com/clash-verge-rev/clash-verge-rev/releases) |
| [MetaCubeXD](#client-metacubexd) | 🟢 | ✅ | ❌ | ❌ | ✅ | ❌ | ✅ | [官方仓库](https://github.com/MetaCubeX/metacubexd) | [MetaCubeXD 官方下载](https://github.com/MetaCubeX/metacubexd/releases) |
| [Sparkle](#client-sparkle) | 🟢 | ✅ | ❌ | ❌ | ✅ | ❌ | ✅ | [官方仓库](https://github.com/xishang0128/sparkle) | [Sparkle 官方下载](https://github.com/xishang0128/sparkle/releases) |
| [ClashX Meta](#client-clashx-meta) | 🟢 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | [官方仓库](https://github.com/MetaCubeX/ClashX.Meta) | [ClashX Meta 官方下载](https://github.com/MetaCubeX/ClashX.Meta/releases) |
| [Clash Meta for Android](#client-clash-meta-android) | 🟢 | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | [官方仓库](https://github.com/MetaCubeX/ClashMetaForAndroid) | [Clash Meta for Android 官方下载](https://github.com/MetaCubeX/ClashMetaForAndroid/releases) |

## sing-box 内核客户端

| 客户端 | 状态 | macOS | iOS | tvOS | Windows | Android | Linux | 官方来源 | 下载 |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | --- | --- |
| [Karing](#client-karing) | 🟢 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | [官方仓库](https://github.com/KaringX/karing) | [Karing 官方下载](https://github.com/KaringX/karing/releases) |
| [sing-box](#client-sing-box) | 🟢 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | [官方仓库](https://github.com/SagerNet/sing-box) | [sing-box 官方下载](https://github.com/SagerNet/sing-box/releases) |
| [Hiddify](#client-hiddify) | 🟢 | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | [官方仓库](https://github.com/hiddify/hiddify-app) | [Hiddify 官方下载](https://github.com/hiddify/hiddify-app/releases) |

## 多内核客户端

| 客户端 | 状态 | macOS | iOS | tvOS | Windows | Android | Linux | 官方来源 | 下载 |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | --- | --- |
| [Clash Nyanpasu](#client-clash-nyanpasu) | 🟢 | ✅ | ❌ | ❌ | ✅ | ❌ | ✅ | [官方仓库](https://github.com/libnyanpasu/clash-nyanpasu) | [Clash Nyanpasu 官方下载](https://github.com/libnyanpasu/clash-nyanpasu/releases) |
| [Clash-Party](#client-clash-party) | 🟢 | ✅ | ❌ | ❌ | ✅ | ❌ | ✅ | [官方仓库](https://github.com/mihomo-party-org/clash-party) | [Clash-Party 官方下载](https://github.com/mihomo-party-org/clash-party/releases) |
| [v2rayN](#client-v2rayn) | 🟢 | ✅ | ❌ | ❌ | ✅ | ❌ | ✅ | [官方仓库](https://github.com/2dust/v2rayN) | [v2rayN 官方下载](https://github.com/2dust/v2rayN/releases) |
| [AsteriskMETA](#client-asteriskmeta) | 🟢 | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | [官方仓库](https://github.com/Asterisk4Magisk/AsteriskMETA) | [AsteriskMETA 官方下载](https://github.com/Asterisk4Magisk/AsteriskMETA/releases) |

## 闭源客户端

| 客户端 | 状态 | macOS | iOS | tvOS | Windows | Android | Linux | 官方来源 | 下载 |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | --- | --- |
| [Stash](#client-stash) | 🟢 | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ | [官网](https://stash.ws/) | [Stash 官方下载](https://stash.ws/download) |
| [Loon](#client-loon) | 🟢 | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | [官网](https://docs.nsloon.com/) | [Loon App Store](https://apps.apple.com/us/app/id1373567447) |
| [Quantumult X](#client-quantumult-x) | 🟢 | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | [官网](https://quantumult.app/) | [Quantumult X App Store](https://apps.apple.com/us/app/id1443988620) |
| [Shadowrocket](#client-shadowrocket) | 🟢 | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | [官网](https://shadowlaunch.com/) | [Shadowrocket App Store](https://apps.apple.com/us/app/shadowrocket/id932747118) |
| [Surge](#client-surge) | 🟢 | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ | [官网](https://nssurge.com/) | [Surge App Store](https://apps.apple.com/us/app/surge-5/id1442620678) |
| [Egern](#client-egern) | 🟢 | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ | [官网](https://egernapp.com/) | [Egern App Store](https://apps.apple.com/us/app/id1616105820) |

## 历史项目

表中列出可追溯的原项目来源。第三方下载仅作历史资料，未与原官方版本核对。

| 客户端 | 状态 | macOS | iOS | tvOS | Windows | Android | Linux | 官方来源 | 下载 |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | --- | --- |
| [Clash for Windows](#client-cfw-legacy) | 🔴 | ✅ | ❌ | ❌ | ✅ | ❌ | ✅ | [作者提交记录](https://github.com/microsoft/winget-pkgs/pull/123200) | — |
| [Clash Verge](#client-clash-verge-legacy) | 🔴 | ✅ | ❌ | ❌ | ✅ | ❌ | ✅ | [原官方仓库](https://github.com/zzzgydi/clash-verge) | [Clash Verge 原官方下载页](https://github.com/zzzgydi/clash-verge/releases/tag/v1.3.8) |
| [ClashX](#client-clashx-legacy) | 🔴 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | — | — |
| [ClashX Pro](#client-clashx-pro-legacy) | 🔴 | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | — | — |
| [ClashN](#client-clashn-legacy) | 🔴 | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | [原官方仓库](https://github.com/2dust/clashN) | [ClashN 原官方下载页](https://github.com/2dust/clashN/releases/tag/2.22) |
| [Clash for Android](#client-cfa-legacy) | 🔴 | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | [原官方仓库](https://github.com/Kr328/ClashForAndroidDeprecated) | — |
| [NekoBox for Android](#client-nekobox-android) | 🔴 | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | [原官方仓库](https://github.com/MatsuriDayo/NekoBoxForAndroid) | [NekoBox for Android 原官方下载页](https://github.com/MatsuriDayo/NekoBoxForAndroid/releases) |

## 项目详情

<a name="client-bettbox"></a>

### Bettbox

- 分类：Mihomo / Clash 内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / Windows / Android / Linux
- 内核：Mihomo
- 官方来源：[https://github.com/appshubcc/Bettbox](https://github.com/appshubcc/Bettbox)
- 下载：[https://github.com/appshubcc/Bettbox/releases](https://github.com/appshubcc/Bettbox/releases)
- 版本：v1.20.3（2026-12-02）
- 本版已核验发布包：macOS / Windows / Android / Linux

<a name="client-hako"></a>

### Clash

- 分类：Mihomo / Clash 内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / iOS / tvOS
- 内核：Clash（基于 Mihomo）
- 官方来源：[https://github.com/ProjectClash/Clash](https://github.com/ProjectClash/Clash)
- 下载：[https://apps.apple.com/app/id6794257189](https://apps.apple.com/app/id6794257189)
- 版本：1.0.20（2026-12-07）
- 官网：[https://clash.md/](https://clash.md/)
- 说明：原 Hako 已更名为 Clash。旧源码仓库已归档，现由 ProjectClash 维护内核与 Apple 平台客户端源码。

<a name="client-clash-meta-android"></a>

### Clash Meta for Android

- 分类：Mihomo / Clash 内核客户端
- 状态：🟢 近半年有更新
- 平台：Android
- 内核：Mihomo
- 官方来源：[https://github.com/MetaCubeX/ClashMetaForAndroid](https://github.com/MetaCubeX/ClashMetaForAndroid)
- 下载：[https://github.com/MetaCubeX/ClashMetaForAndroid/releases](https://github.com/MetaCubeX/ClashMetaForAndroid/releases)
- 版本：v2.11.37（2026-11-11）
- 本版已核验发布包：Android
- 说明：Clash Meta for Android 简称 CMFA，基于 xuhaoyang/ClashForAndroid 开发，由 MetaCubeX 维护。

<a name="client-clash-verge-rev"></a>

### Clash Verge Rev

- 分类：Mihomo / Clash 内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / Windows / Linux
- 内核：Mihomo
- 官方来源：[https://github.com/clash-verge-rev/clash-verge-rev](https://github.com/clash-verge-rev/clash-verge-rev)
- 下载：[https://github.com/clash-verge-rev/clash-verge-rev/releases](https://github.com/clash-verge-rev/clash-verge-rev/releases)
- 版本：v2.5.10（2026-11-03）
- 本版已核验发布包：macOS / Windows / Linux

<a name="client-clashmi"></a>

### ClashMi

- 分类：Mihomo / Clash 内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / iOS / Windows / Android / Linux
- 内核：Mihomo
- 官方来源：[https://github.com/KaringX/clashmi](https://github.com/KaringX/clashmi)
- 下载：[https://github.com/KaringX/clashmi/releases](https://github.com/KaringX/clashmi/releases)
- 版本：v1.0.34.2003（2026-12-07）
- 本版已核验发布包：macOS / Windows / Android / Linux

<a name="client-clashx-meta"></a>

### ClashX Meta

- 分类：Mihomo / Clash 内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS
- 内核：Clash
- 官方来源：[https://github.com/MetaCubeX/ClashX.Meta](https://github.com/MetaCubeX/ClashX.Meta)
- 下载：[https://github.com/MetaCubeX/ClashX.Meta/releases](https://github.com/MetaCubeX/ClashX.Meta/releases)
- 版本：v1.4.48（2026-11-13）
- 本版已核验发布包：macOS

<a name="client-flclash"></a>

### FlClash

- 分类：Mihomo / Clash 内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / Windows / Android / Linux
- 内核：Mihomo
- 官方来源：[https://github.com/concord-net/FlClash](https://github.com/concord-net/FlClash)
- 下载：[https://github.com/concord-net/FlClash/releases](https://github.com/concord-net/FlClash/releases)
- 版本：v0.9.5（2026-11-26）
- 本版已核验发布包：macOS / Windows / Android / Linux

<a name="client-metacubexd"></a>

### MetaCubeXD

- 分类：Mihomo / Clash 内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / Windows / Linux
- 内核：Mihomo
- 官方来源：[https://github.com/MetaCubeX/metacubexd](https://github.com/MetaCubeX/metacubexd)
- 下载：[https://github.com/MetaCubeX/metacubexd/releases](https://github.com/MetaCubeX/metacubexd/releases)
- 版本：v1.278.1（2026-12-01）
- 本版已核验发布包：macOS / Windows / Linux / Web 界面

<a name="client-sparkle"></a>

### Sparkle

- 分类：Mihomo / Clash 内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / Windows / Linux
- 内核：Mihomo
- 官方来源：[https://github.com/xishang0128/sparkle](https://github.com/xishang0128/sparkle)
- 下载：[https://github.com/xishang0128/sparkle/releases](https://github.com/xishang0128/sparkle/releases)
- 版本：1.26.11（2026-12-01）
- 本版已核验发布包：macOS / Windows / Linux

<a name="client-hiddify"></a>

### Hiddify

- 分类：sing-box 内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / iOS / Windows / Android / Linux
- 内核：sing-box
- 官方来源：[https://github.com/hiddify/hiddify-app](https://github.com/hiddify/hiddify-app)
- 下载：[https://github.com/hiddify/hiddify-app/releases](https://github.com/hiddify/hiddify-app/releases)
- 版本：v5.9.15（2026-11-19）
- 本版已核验发布包：macOS / Windows / Android / iOS IPA / Linux

<a name="client-karing"></a>

### Karing

- 分类：sing-box 内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / iOS / tvOS / Windows / Android / Linux
- 内核：sing-box
- 官方来源：[https://github.com/KaringX/karing](https://github.com/KaringX/karing)
- 下载：[https://github.com/KaringX/karing/releases](https://github.com/KaringX/karing/releases)
- 版本：v1.2.26.2934（2026-11-19）
- 本版已核验发布包：macOS / Windows / Android / Linux
- 说明：支持完整 Clash 和部分 Clash.Meta 配置。

<a name="client-sing-box"></a>

### sing-box

- 分类：sing-box 内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / iOS / tvOS / Windows / Android / Linux
- 内核：sing-box
- 官方来源：[https://github.com/SagerNet/sing-box](https://github.com/SagerNet/sing-box)
- 下载：[https://github.com/SagerNet/sing-box/releases](https://github.com/SagerNet/sing-box/releases)
- 版本：v1.14.8（2026-12-06）
- 本版已核验发布包：macOS / Windows / Android / iOS DEB / Linux

<a name="client-asteriskmeta"></a>

### AsteriskMETA

- 分类：多内核客户端
- 状态：🟢 近半年有更新
- 平台：Android
- 内核：多内核（Mihomo / Meow）
- 官方来源：[https://github.com/Asterisk4Magisk/AsteriskMETA](https://github.com/Asterisk4Magisk/AsteriskMETA)
- 下载：[https://github.com/Asterisk4Magisk/AsteriskMETA/releases](https://github.com/Asterisk4Magisk/AsteriskMETA/releases)
- 版本：v1.3.3（2026-12-07）
- 本版已核验发布包：默认版 APK / Meow 版 APK
- 说明：每个 APK 仅内置一个内核；带 -meow 后缀的版本使用 Meow，覆盖安装可切换内核。

<a name="client-clash-nyanpasu"></a>

### Clash Nyanpasu

- 分类：多内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / Windows / Linux
- 内核：多内核（Mihomo / Clash Rust / Meow）
- 官方来源：[https://github.com/libnyanpasu/clash-nyanpasu](https://github.com/libnyanpasu/clash-nyanpasu)
- 下载：[https://github.com/libnyanpasu/clash-nyanpasu/releases](https://github.com/libnyanpasu/clash-nyanpasu/releases)
- 版本：v2.0.1（2026-10-31）
- 本版已核验发布包：macOS / Windows / Linux
- 说明：内核列表以官方主分支为准；已发布的 v2.0.1 仍包含 Clash Premium。

<a name="client-clash-party"></a>

### Clash-Party

- 分类：多内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / Windows / Linux
- 内核：多内核（Mihomo / Smart Core）
- 官方来源：[https://github.com/mihomo-party-org/clash-party](https://github.com/mihomo-party-org/clash-party)
- 下载：[https://github.com/mihomo-party-org/clash-party/releases](https://github.com/mihomo-party-org/clash-party/releases)
- 版本：v2.0.5（2026-11-20）
- 本版已核验发布包：macOS / Windows / Linux

<a name="client-v2rayn"></a>

### v2rayN

- 分类：多内核客户端
- 状态：🟢 近半年有更新
- 平台：macOS / Windows / Linux
- 内核：多内核（Xray / v2fly / Mihomo / sing-box / Hysteria 2 / NaiveProxy / TUIC / Juicity / Brook / OverTLS / ShadowQUIC）
- 官方来源：[https://github.com/2dust/v2rayN](https://github.com/2dust/v2rayN)
- 下载：[https://github.com/2dust/v2rayN/releases](https://github.com/2dust/v2rayN/releases)
- 版本：7.25.6（2026-10-11）
- 本版已核验发布包：macOS / Windows / Linux
- 说明：按官方支持列表展示可选外部内核。

<a name="client-egern"></a>

### Egern

- 分类：闭源客户端
- 状态：🟢 近半年有更新
- 平台：macOS / iOS
- 内核：未公开
- 官方来源：[https://egernapp.com/](https://egernapp.com/)
- 下载：[https://apps.apple.com/us/app/id1616105820](https://apps.apple.com/us/app/id1616105820)
- 版本：2.21.0（2026-11-05）

<a name="client-loon"></a>

### Loon

- 分类：闭源客户端
- 状态：🟢 近半年有更新
- 平台：macOS / iOS / tvOS
- 内核：未公开
- 官方来源：[https://docs.nsloon.com/](https://docs.nsloon.com/)
- 下载：[https://apps.apple.com/us/app/id1373567447](https://apps.apple.com/us/app/id1373567447)
- 版本：3.5.3（2026-10-30）

<a name="client-quantumult-x"></a>

### Quantumult X

- 分类：闭源客户端
- 状态：🟢 近半年有更新
- 平台：macOS / iOS / tvOS
- 内核：未公开
- 官方来源：[https://quantumult.app/](https://quantumult.app/)
- 下载：[https://apps.apple.com/us/app/id1443988620](https://apps.apple.com/us/app/id1443988620)
- 版本：1.9.0（2026-12-03）

<a name="client-shadowrocket"></a>

### Shadowrocket

- 分类：闭源客户端
- 状态：🟢 近半年有更新
- 平台：macOS / iOS / tvOS
- 内核：未公开
- 官方来源：[https://shadowlaunch.com/](https://shadowlaunch.com/)
- 下载：[https://apps.apple.com/us/app/shadowrocket/id932747118](https://apps.apple.com/us/app/shadowrocket/id932747118)
- 版本：2.2.93（2026-10-29）

<a name="client-stash"></a>

### Stash

- 分类：闭源客户端
- 状态：🟢 近半年有更新
- 平台：macOS / iOS / tvOS / Windows / Android
- 内核：未公开
- 官方来源：[https://stash.ws/](https://stash.ws/)
- 下载：[https://stash.ws/download](https://stash.ws/download)
- 版本：5.0.0（2026-11-15）
- 说明：完整兼容 Clash Premium 配置格式。

<a name="client-surge"></a>

### Surge

- 分类：闭源客户端
- 状态：🟢 近半年有更新
- 平台：macOS / iOS / tvOS
- 内核：未公开
- 官方来源：[https://nssurge.com/](https://nssurge.com/)
- 下载：[https://apps.apple.com/us/app/surge-5/id1442620678](https://apps.apple.com/us/app/surge-5/id1442620678)
- 版本：6.0.1（2026-11-19）

<a name="client-cfa-legacy"></a>

### Clash for Android

- 分类：历史项目
- 状态：🔴 历史项目
- 平台：Android
- 原官方来源：[https://github.com/Kr328/ClashForAndroidDeprecated](https://github.com/Kr328/ClashForAndroidDeprecated)
- 说明：原作者在 2021 年归档了这份早期源码。核验覆盖源码仓库，2.5.12 APK 来自第三方存档。
- 第三方下载：[https://github.com/clashdownload/Clash_for_Android/releases/tag/2.5.12](https://github.com/clashdownload/Clash_for_Android/releases/tag/2.5.12)

<a name="client-cfw-legacy"></a>

### Clash for Windows

- 分类：历史项目
- 状态：🔴 历史项目
- 平台：macOS / Windows / Linux
- 原作者 WinGet 记录：[https://github.com/microsoft/winget-pkgs/pull/123200](https://github.com/microsoft/winget-pkgs/pull/123200)
- 已核验 Windows 历史版本：0.20.39
- 说明：原作者向微软 WinGet 提交了 Windows 安装清单，内含 x86、x64 和 ARM64 的 SHA-256。原下载仓库已不可用。
- 第三方下载：[https://github.com/clashdownload/Clash_for_Windows/releases/tag/0.20.39](https://github.com/clashdownload/Clash_for_Windows/releases/tag/0.20.39)

<a name="client-clash-verge-legacy"></a>

### Clash Verge

- 分类：历史项目
- 状态：🔴 历史项目
- 平台：macOS / Windows / Linux
- 原官方来源：[https://github.com/zzzgydi/clash-verge](https://github.com/zzzgydi/clash-verge)
- 原官方下载：[https://github.com/zzzgydi/clash-verge/releases/tag/v1.3.8](https://github.com/zzzgydi/clash-verge/releases/tag/v1.3.8)
- 已核验历史版本：v1.3.8

<a name="client-clashn-legacy"></a>

### ClashN

- 分类：历史项目
- 状态：🔴 历史项目
- 平台：Windows
- 内核：Mihomo
- 原官方来源：[https://github.com/2dust/clashN](https://github.com/2dust/clashN)
- 原官方下载：[https://github.com/2dust/clashN/releases/tag/2.22](https://github.com/2dust/clashN/releases/tag/2.22)
- 已核验历史版本：2.22
- 说明：原作者在仓库中说明，ClashN 的功能计划并入 v2rayN。

<a name="client-clashx-legacy"></a>

### ClashX

- 分类：历史项目
- 状态：🔴 历史项目
- 平台：macOS
- 说明：原仓库和原作者的 Sparkle 更新源均已无法取得发布记录。
- 第三方下载：[https://github.com/clashbk/clashx/releases/tag/1.96.2](https://github.com/clashbk/clashx/releases/tag/1.96.2)

<a name="client-clashx-pro-legacy"></a>

### ClashX Pro

- 分类：历史项目
- 状态：🔴 历史项目
- 平台：macOS
- 说明：微软已停用原 App Center 分发服务。现有历史包未找到可对应的原作者发布记录。
- 第三方下载：[https://github.com/clashdownload/ClashX_Pro/releases/tag/1.97.0.4](https://github.com/clashdownload/ClashX_Pro/releases/tag/1.97.0.4)

<a name="client-nekobox-android"></a>

### NekoBox for Android

- 分类：历史项目
- 状态：🔴 历史项目｜官方仓库已归档
- 平台：Android
- 内核：sing-box
- 原官方来源：[https://github.com/MatsuriDayo/NekoBoxForAndroid](https://github.com/MatsuriDayo/NekoBoxForAndroid)
- 原官方下载：[https://github.com/MatsuriDayo/NekoBoxForAndroid/releases](https://github.com/MatsuriDayo/NekoBoxForAndroid/releases)
- 最后版本：1.4.2
- 上次已核验发布包：Android
- 说明：Google Play 版本自 2024 年 5 月起不再由原项目维护；GitHub 官方仓库已归档，已自动归入历史项目。

## 收录原则

- 在用客户端须有明确的用途、支持平台，以及可核验的官方下载入口。只有第三方镜像或身份待确认的项目不会新增到在用目录。
- “官方仓库”指项目公开的代码仓库。开源许可请查阅各项目的许可证。“闭源客户端”表示项目未公开客户端源码。
- 官方 GitHub 仓库归档后，客户端自动移入历史项目。
- 历史条目保留原作者和发布记录，仅在收录有误、与目录无关或重复时移除。

## 核验规则

- 根据 GitHub 仓库编号或 App Store 应用编号和发布者核对来源身份。仓库改名或迁移后自动跟随，身份冲突时隐藏下载入口并标记为待确认。
- 原仓库编号失效后，有独立官方来源的项目可自动查找新仓库。只有原开发者身份一致，或两个不同的官方域名均指向同一仓库时，才确认新地址。
- 网络错误、GitHub 暂无最新发布或指定地区的 App Store 查不到应用时，标记为待确认，保留此前的官方入口。更改来源配置后需重新核验。
- 配置了官方打包清单的多内核客户端会自动更新已识别的内核。遇到未知组件时，详情会标出上次成功核验的清单。
- “本版已核验发布包”列出同一次官方 GitHub 发布查询中确认的安装包或 Web 包。新版本暂缺上次核验到的平台包时会复查一次。平台栏也包括通过商店等其他渠道提供的版本。
- 历史项目保留原项目链接，同名分支、继任项目或镜像不会自动替换原来源。
- 官方最新版本回退时，先保留已确认版本。连续两次查到同一旧版本后才更新。
- 核验范围包括发布来源和版本信息。安装包安全性需另行验证。[来源与版权说明](NOTICE.md)
