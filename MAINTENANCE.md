# 维护说明

这个项目用于长期、低人工维护代理客户端目录：**日常变化自动处理，高风险身份变化才人工介入**。

## 目录分层

- `data/clients.json` 保存经 PR 审核的仓库或商店身份、平台、内核证据来源与二进制名称映射。仓库当前名称和打包清单中实际出现的已知内核由 Refresh 读取。
- `data/observations.json`：Refresh 自动生成的核验状态，不手工修改 `ok`、时间戳或 scope。
- `README.md`：根据上述两份数据自动生成，不直接手改。

`scripts/build_readme.py` 是命令行入口。`client_directory/catalog.py` 校验目录和快照格式，`transport.py` 处理 HTTPS 请求，`audit.py` 核验官方来源，`manifests.py` 解析 Go 模块和 Tauri 打包清单，`evidence.py` 定义证据的适用范围与有效期，`report.py` 生成 README。

## 自动更新闭环

`.github/workflows/refresh-directory.yml` 每 6 小时运行一次；`main` 上除生成文件外的变更也会自动触发。需要额外手动维护时须单独授权。

流程只有四步：

1. 运行时检出最新 `main` 核验官方来源并生成 observations/README；排队期间触发版本过时也不浪费整轮刷新。
2. 身份冲突时隐藏入口；普通网络或区域失败标记待确认，并保留已配置入口。
3. 生成文件有变化时，用 Refresh job 的短期 `GITHUB_TOKEN` 普通 push 到 `main`。
4. 最后执行 health gate；异常状态会先写回，再让 workflow 失败。

Refresh 只写 `README.md` 和 `data/observations.json`。若检出后 `main` 又前进，本次跳过旧结果发布，下一轮仍从最新提交核验；若 push 失败但远端未前进，则保留失败状态，不强推。

发布步骤发现 `main` 已前进时，健康检查也跳过这份过时快照。当前版本核验完成后照常检查健康状态。

Refresh 的运行摘要列出本轮成功核验的客户端数、未完成的客户端，以及 GitHub 用 HTTP 304 确认仓库元数据未变的次数。相同的 README 和观测文件跳过本地重写。进入发布步骤前，用本轮核验时间和结果逐字节回读这两份文件，任一文件与预期不一致即停止发布。目录、快照和 README 必须使用不同的文件路径。

## 时间字段

- `last_run_at`：核验任务最近运行时间；同一北京时间日期内不重复更新。
- `last_success_at`：组件最近成功核验时间；失败时保留旧值，并用于 7 天有效期判断。商店查询失败或区域空结果不删除既有内核/仓库发现证据，也不刷新其成功时间；身份冲突仍屏蔽入口。
- `observed_at`：当前观测状态的时间；正常且内容未变时不随每日成功心跳更新。
- 同一客户端组件的 `first_error_at` 与 `last_error_at` 记录这段连续读取失败的起止时间。累计至少 3 次且首尾相隔至少 12 小时，健康检查即点名该组件，即使整体覆盖率仍达 95%。同一时刻重复核验只计一次。成功恢复后自动清除连续失败记录。旧快照缺少起点时，从上次实际记录的失败时间起算。
- 内核证据不匹配时，`observed_evidence` 保存本次核验的 URL 与已解码正文的 SHA-256。确认 404 时只保存 URL。上次成功的 `evidence_snapshots` 和 `last_success_at` 保留到下次核验成功。

## 自动处理

Refresh 自动处理新版本、同一 GitHub repository ID 的改名或迁移、官方仓库归档/恢复、活动时间变化和短时失败恢复。对于配置了 `github_discovery` 的 GitHub/App Store 项目，还会在原仓库身份失效后从独立官方页面（App Store 项目还可使用商店描述）发现新的 GitHub 仓库：原开发者身份一致，或至少两个不同官方来源域共同指向同一仓库且项目特征匹配时，才自动恢复为官方仓库来源。

任一已配置官方页面读取出错时，该轮不能确认候选唯一性。GitHub 来源恢复要求本轮发现成功，并再次核对候选仓库的 ID、路径、开发者、项目特征与归档状态。

近期已核验过正式发布且有可用附件的活动仓库，若官方 Latest 返回 404 或附件尚未上传完成，Refresh 会等待 15 秒，再查询同一接口一次。每次读取前后都核对仓库身份。复查仍缺失时保留上次确认的版本并报告异常。同一轮复查不能确认版本回退或同名标签重建。

新发布已有部分安装包，但暂缺上次成功核验的平台包时，也会触发这次复查。复查成功后只公布一次响应中实际存在的包。若上游确实缩减平台，同一版本的后续健康刷新无需重复等待。复查遇到网络故障或旧副本时保留上次成功证据。

Go 内核证据读取指定模块声明或直接依赖。若 `replace` 指向仓库内的目录，还会在同一提交读取目标的 `go.mod`。Hiddify 使用 Git 子模块，核验器从父仓库固定提交读取子模块指针，核对登记的子仓库和实际提交，再读取该提交的模块声明。跨仓库的读取前后都核对登记的 repository ID。成功记录保留提交地址、正文摘要和所用子模块指针的地址。

Tauri 内核证据读取官方配置的 `bundle.externalBin`。Clash Nyanpasu 以主分支为准，已登记的稳定内核可自动增减，README 随结果更新。出现未知二进制、只有预览版、或剩余内核数量不足以支持现有分类时，保留上次成功核验的清单并报告原因。每个客户端独立核验，其他客户端的可靠变化仍会写回。

v2rayN 的外部内核清单来自官方 Wiki。每一项都要同时匹配登记的内核名称和 GitHub 仓库，GEO 数据单独排除。已登记的条目增减会自动更新。未知内核、同名条目换源或清单结构变化会保留上次成功结果，并留下本次正文摘要供复查。

目录中 16 个以 GitHub Latest 为版本来源的客户端都配置了 `release_packages`。按正式发布中的完整附件名核验，文件须已上传、大小非零，带版本号的文件须对应当前标签。快照每组保存一个含 ID、名称和大小的样本，渲染和健康检查按同一规则复核。仅有签名、校验和或调试文件时，按缺少可用包处理。sing-box 按官方图形客户端文件名识别，各平台的命令行发行包不计入。Hiddify 的 iOS IPA 与 sing-box 的 iOS DEB 分别标出文件格式，商店分发情况另按目录证据展示。修改文件名规则会重新核验发布包，原仓库的发布 ID 继续用于识别同名标签重建。

正式发布与附件的 ID 必须是正整数，版本须能作为单行文字展示。同一发布内的附件名称和 ID 均须唯一。歧义数据保留上次成功版本，固定历史发布的附件有歧义时隐藏下载入口。版本读取期间发现仓库被归档或禁用，会先记录新状态并停止从这次读取确认版本。

ClashN 与 Clash Verge 的历史发布使用固定标签、发布 ID 和附件信息。目录校验要求历史下载页与覆盖地址都指向已登记仓库的确切标签。入口经首次正向核验后展示，之后继续检查标签、发布状态和附件身份。另有 7 个客户端通过 App Store 获取版本。

### 原发行渠道已下线的历史客户端

2026-12-09 复核了以下四项。它们的第三方下载仍按人工资料展示。

- **Clash for Windows** 的 Windows 历史版本可自动核验。Refresh 从微软 WinGet 仓库的固定数字 ID 查询 Fndroid 本人的已合并 PR，核对作者 ID、PR 身份、合并提交，再读取该提交下的安装清单，校验路径、包标识、版本和完整文件的 SHA-256。清单列有三个 Windows 架构的安装包摘要。原下载下线后，微软已从当前目录移除该版本。此记录不验证镜像文件。[作者的提交](https://github.com/microsoft/winget-pkgs/pull/123200) · [固定版本安装清单](https://github.com/microsoft/winget-pkgs/blob/dbbef7426349d920a81c75d6d3046481ea727e87/manifests/f/Fndroid/ClashForWindows/0.20.39/Fndroid.ClashForWindows.installer.yaml) · [WinGet 移除记录](https://github.com/microsoft/winget-pkgs/pull/124703)
- **Clash for Android** 可自动核验早期源码仓库。Refresh 同时固定 Kr328 的用户 ID 与仓库 ID。原作者在 2021 年归档了源码，复核时该仓库没有标签或 Release，原 Google Play 页面也已不可用。目录中的 2.5.12 APK 仍由第三方保存。[原作者历史源码](https://github.com/Kr328/ClashForAndroidDeprecated) · [发布记录](https://github.com/Kr328/ClashForAndroidDeprecated/releases)
- **ClashX** 保留人工维护。原作者的 GitHub 仓库和 Sparkle 更新源均返回 404。同名维护仓说明其代码来自社区副本。[原仓库](https://github.com/yichengchen/clashX) · [原更新源](https://yichengchen.github.io/clashX/appcast.xml) · [社区仓库的来源说明](https://github.com/ClashX-Pro/ClashX#project-background)
- **ClashX Pro** 保留人工维护。原项目通过 App Center 分发，微软已停止该服务。复核时旧网页仍能打开，公开分发接口未提供版本和安装清单。[原分发页](https://install.appcenter.ms/users/clashx/apps/clashx-pro/distribution_groups/public) · [微软退役公告](https://learn.microsoft.com/en-us/appcenter/retirement)

## 人工处理

以下情况修改 `data/clients.json` 并走正常 PR，不直接修改 observations：

- GitHub repository ID 或 App Store app ID/seller 与已确认身份冲突。
- 无结构化证据可判断的合并、停更或继任关系；新建仓库若既不是已信任开发者身份，也没有两个不同官方来源域共同指向，只记录候选，不自动接管。
- 新增或删除客户端，调整平台、内核分类或官方下载入口，或确认一个此前未登记的二进制所代表的内核。
- App Store 发布者迁移，需要更新固定 seller。

## 安全边界

- GitHub 固定 repository ID；owner/name 返回 404 时再按固定 repository ID 查询后才视为缺失；App Store 固定 app ID 与 sellerName。同一 GitHub 仓库改名或迁移自动跟随。
- GitHub 旧路径重定向后可能耗尽匿名配额。若 403 的最终地址正是该项目固定的数字 ID 接口，Refresh 使用认证直接查询该接口。已核验迁移的仓库在后续刷新中优先按固定 ID 查询，再检查实际用于读取的仓库路径。
- 身份冲突会隐藏下载入口；404、Latest 缺失或短期失败只标记待确认。已确认的身份冲突只能由同一 scope 的正向核验或人工更新配置恢复。
- `scope` 绑定核验所依据的身份和下载目标；相关配置变化后不沿用旧核验结果。
- 对经过人工核准的 App Store 内核源码，可用 `app_store_core_repo` 固定真实 GitHub repository ID，再以该仓库实际 commit SHA 读取 `core_evidence`；每次正文读取前后同时核对数字 ID 和实际仓库路径，路径缺失或网络失败保留旧证据但不刷新成功时间，身份或生命周期冲突记录为拒绝确认。营销文案不作为唯一内核证据。`github_discovery.target_repo_id` 仅允许指定 ID 的候选成为官方来源，防止将内核、客户端及历史仓库混淆。
- 元数据请求、最终响应及 urllib 记录的重定向链必须保持 HTTPS；降级正文和降级后的 404 不作为官方证据，保留旧有效记录并标记本次失败。正常 HTTPS 跳转不受影响。
- release/core 缓存另外绑定实际 repository ID。可信新仓库获准恢复时不继承旧仓同 tag 的 release ID；同一仓库同 tag 重发仍须人工核准。通过固定 ID 找回仓库后，实际用于发布和内容读取的路径仍须在读取前后核验；确认路径身份冲突时立即记录 source 冲突并隐藏入口，不能降格成普通网络错误。
- 普通 GitHub raw 内核证据先将 ref 解析为完整 commit SHA，再读取该不可变 URL，并记录正文 SHA-256。同仓同 ref 一轮只解析一次；解析失败不退回可变分支。静态配置明确引用其他仓库时，在该仓库内固定提交，不改写到客户端仓库。Wiki 和非仓库网页只记录正文摘要，不声称绑定主仓 commit；这些读取与前后身份检查不能提供跨 API 请求的原子快照保证。
- GitHub 官方仓库归档后转入历史；动态归档可恢复，静态 `legacy` 不自动恢复。第三方资料只用于历史项目。
- 已确认的归档生命周期与本次来源读取状态分开保存。404、网络失败及辅助页面的畸形跳转不能撤销归档或撤回已完成的其他组件观测；只有同一可信仓库的正向元数据明确显示取消归档，才恢复活动分类。目录身份或配置 scope 变化时不继承旧归档状态。同 scope、同 repository ID 的已确认重建仓库可继续读取归档状态，仍须通过当前身份、来源证据及唯一候选检查；首次认领仍拒绝归档或停用仓库。
- 不因同名、相似 README、同一官网下的多个页面或单一新来源自动替换为新仓库、fork、第三方镜像或继任项目；仓库重建只有在可信开发者身份或两个不同官方来源域交叉确认后才自动恢复。Discovery 的请求预算按真实 HTTP attempt（含重试及每一跳重定向）计数，每次发送前检查预算并按剩余 deadline 限制 timeout，最终响应体分块读取也受剩余 deadline 约束，重定向正文直接关闭而不读取，非 HTTPS 跳转在发送前拒绝；超预算只保留候选状态，不把部分结果当成完成发现。
- 主分支保持 linear history，禁止删除和强推。Refresh 只使用短期 `contents: write`，不保存长期写密钥；刷新开始与发布前核对当前 `main`；旧 SHA 的运行按 superseded 跳过，推送失败时只在确认主分支已前进后才视作 superseded，其他失败保持报错。
- CI 只允许预期的 NET86 / GitHub / github-actions 提交身份：拉取完整历史，检查 PR/Push 引入的全部提交及当前检出提交；事件元数据或提交对象缺失时拒绝通过。空白检查使用同一事件确定的变更范围，PR 从 merge-base 比较，首次 Push 从空树比较。
- 同一提交范围内，CI 还用 Git 解析提交消息的 `Co-authored-by` trailers；逐项核对共同作者的姓名与邮箱，拒绝未授权或格式不完整的声明。重复声明、大小写不同的字段名及续行不能绕过检查。
- Discovery 对返回同一 repository ID 的新旧路径先合并官方来源，再核对信任与候选唯一性；同名但不同 ID 的仓库仍分开处理。别名解析中身份、项目证据或归档状态不一致时保留失败状态，不自动认领。

普通元数据 GET 的重试、重定向和 HTTP 接收共用 45 秒预算，仓库发现继续使用整组 15 秒预算。每次接收状态行、响应头、分块和正文时都检查剩余时间，超时会关闭连接。系统 DNS 解析仍由操作系统控制。

同一轮刷新内，重复读取同一已认证的仓库元数据接口会发送 `If-None-Match`。原地址返回 304 时才复用对应正文，返回 200 时重新解析。缓存限于本轮进程，同一凭据最多保留 64 份、每份最多 64 KiB。发布版本、商店、源码和 Wiki 继续独立读取。

收到限流或暂时不可用响应时，短等待遵循 `Retry-After` 和 GitHub 配额重置时间。服务端要求等待超过 5 秒就结束本次读取。同一凭据的后续 GitHub 请求在限流期间暂停，其他来源可继续核验，下轮刷新会重新尝试。[GitHub REST API 最佳实践](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api)

## 本地验证

每个 PR 和主分支变更都会在 Ubuntu 24.04 的系统 Python 和 Python 3.14 上运行完整离线测试，覆盖两个解释器的标准库 HTTP 行为。

项目的 Python 依赖仅为标准库；现代北京时间显示使用 UTC+8，不要求主机安装 IANA 时区数据。以下离线入口包含重定向预算、HTTP/FTP 隔离及响应正文边界回归。

```bash
PYTHONPATH=tests python -m unittest discover -s tests -v
python -m compileall -q client_directory scripts
python scripts/build_readme.py --check
git diff --check
```

## 故障恢复

- 上游网络故障：等待下一次 Refresh，不手工改 observations。
- push 冲突：不强推、不自动 rebase，等待下一次 Refresh。
- workflow 或保护规则异常：通过 PR 修复，用主干 CI 核对离线检查；联网维护仍按既有触发条件执行。
- 身份冲突：保持入口隐藏，人工核对并更新静态配置。
