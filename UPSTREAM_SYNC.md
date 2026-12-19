# 上游同步策略与本地定制边界

本文记录 `pxianghui/wrt_release` 相对 `ZqinKing/wrt_release` 的长期维护约定，目标是每次同步都能安全吸收上游修复，同时保留本仓库的设备、插件和定制构建能力。

## 1. 上游和分支关系

- 上游仓库：`https://github.com/ZqinKing/wrt_release`
- 上游主分支：`main`
- 本仓库：`https://github.com/pxianghui/wrt_release`
- 本仓库长期集成分支：`main`

今后同步应先获取两边最新的 `main`，检查共同祖先与提交差异，再做合并。**必须把上游提交历史纳入本仓库的 Git 祖先关系**，不能只复制文件、不能只 cherry-pick 上游提交而不建立上游主线的 merge ancestry。否则下一次 GitHub Compare 仍会把已经复制过的上游提交显示为未同步。

推荐流程：

1. 更新本地/远端的 `main` 与 `upstream/main`。
2. 执行 `git merge-base main upstream/main` 和 `git log --left-right --cherry-pick main...upstream/main`，检查提交与文件清单。
3. 从本仓库 `main` 建立形如 `sync/upstream-YYYY-MM-DD` 的同步分支。
4. 以 `upstream/main` 为第二父提交，创建真正的双亲 merge commit；遇到冲突时保留本文件的本地行为，并通过测试。
5. 合并前必须检查所有 workflow 的 `pull_request` 路径过滤条件。当前 FFmpeg 工作流对 `wrt_core/deconfig/**`、`wrt_core/modules/**` 和 `build.sh` 的变更会启动完整 FFmpeg 构建，普通维护 PR 可能意外触发昂贵构建。未明确计划编译前，不要发起会命中这些条件的 PR；应先把 FFmpeg 构建改为手动/显式选择，或使用本仓库维护的静态检查和回归测试流程后再合并。
6. 合并后验证 `upstream/main` 已成为本仓库 `main` 的祖先，并确认 Compare 中本仓库不再落后于上游。
7. 记录本次上游 SHA、纳入/延后/拒绝的变更以及测试结果。

避免对 `main` 做 force-push。上游正常前进时应使用普通 merge。

## 2. 必须保留的本地功能

以下内容属于本仓库的长期维护范围。同步上游同名文件时，必须先检查是否覆盖这些功能。

### 2.1 JDCloud IPQ60xx 定制

- `wrt_core/deconfig/common/re_ss_01_custom.config` 是京东云 IPQ60xx 的定制包片段。
- `jdcloud_ipq60xx_immwrt.ini` 与 `jdcloud_ipq60xx_libwrt.ini` 默认包含 `re_ss_01_custom`。
- 其中包括 OpenClash、dufs、Cloudflare Tunnel、Samba4、存储挂载、Docker / Dockerman、独立 Docker CLI 包及 `shadow-useradd`。FFmpeg 未来计划作为固件内插件加入，暂不启用独立 IPK 方案。
- 不要把该片段重新变回未默认启用的 optional fragment，也不要只为 RE-SS-01 以外的设备随意删除该共享选择。

### 2.2 custom_feed 的本地插件集合

当前本地 feeds 同步/验证涵盖以下本地使用的包或仓库：

- OpenClash：从 small-package 同步。上游 `feed_fixes.sh` 会删除上游 LuCI feed 内的 OpenClash，因此本地 custom_feed 的来源和路径校验必须保留。
- HomeProxy：从 `immortalwrt/homeproxy` 独立仓库同步。
- Nikki：从 `nikkinikki-org/OpenWrt-nikki` 同步。
- VNT2 LuCI：从 `weicaixian86/luci-app-vnt2cli` 同步。
- AdGuardHome LuCI、MosDNS、Passwall、Netwiz、TCPing、Lucky、EasyTier、eMMC Health、Airoha NPU 等既有同步项也按本地配置与验证清单维护。
- `wrt_core/modules/verify.sh` 和 feed 测试必须检查本地实际要求的关键插件，不能仅跟随上游缩减的清单。

上游删减 `custom_feed.sh` 中“未使用包”时，不能直接整文件替换。只有先确认本仓库所有设备配置、脚本、workflow 和测试都不再引用相应包，才可以逐项移除。不要因为某个包暂时未出现在一份设备配置里，就自动删掉其他设备或用户工作流依赖。

### 2.3 FFmpeg 固件内集成（后续任务）

独立 FFmpeg IPK 方案已取消：
- Draft PR #1 已于 2026-12-19 关闭，未合并。
- 主线移除了 `.github/workflows/build_ffmpeg.yml` 独立构建 workflow。
- 已从 `re_ss_01_custom.config` 删除 `CONFIG_PACKAGE_ffmpeg=m`，不再为独立 IPK 构建选择 FFmpeg。

后续目标是将 FFmpeg 作为常规固件插件加入两个构建仓库的 IPQ60xx 插件配置：
- `pxianghui/wrt_release`：`wrt_core/deconfig/common/re_ss_01_custom.config`
- `pxianghui/OpenWRT-VIKINGYFY`：`Config/IPQ60XX-PACKAGES.txt`

在启用 `CONFIG_PACKAGE_ffmpeg=y` 前，必须先确认目标分支的 FFmpeg Makefile、Kconfig 选项和依赖。当前 OpenWrt 25.12 packages feed 的标准 `ffmpeg` 包依赖 `libffmpeg-full`；该库默认还会引入 ALSA、GnuTLS，并可能引入 libv4l、Opus、LAME 或其他音频/视频组件，固件体积和依赖与之前定制的独立 IPK 不同。因此不能简单把旧的 `m` 改成 `y` 就认为集成完成。

正式加入前应确定所需功能（视频合并、常见容器、音频编码等），评估 IPQ60xx 固件空间和依赖，优先选择体积可控的配置；再在两个仓库统一配置、检查 `make defconfig` 最终选择，并通过实际构建和设备验证。未完成评估前保持 FFmpeg 不进入默认固件。

### 2.4 网络与存储组件

保留 VNT2、OpenClash 相关配置、Dockerman 与独立 `docker=m` CLI 的依赖拆分，以及 Samba4 / block-mount 等面向实际路由器存储的设置。不要为了匹配上游包清单而将这些组件从定制配置或验证流程中移除。

### 2.5 Vantage 主题

本仓库选择 Vantage 作为默认主题，包含：
- `compile_base.config` 中的 `luci-theme-vantage` 和 `luci-app-vantage`。
- `update.sh` / `luci_fixes.sh` 中的 Vantage 同步、依赖和迁移处理。
- 不同上游的迁移补丁可能有不同上下文。同步 Vantage patch 时必须查看对应 base-files boot 脚本的当前上下文，使用零 fuzz 应用，不得无验证覆盖。

### 2.6 旧平台温度读取兼容

`wrt_core/files/misc/tempinfo` 保留了 IPQ40xx / IPQ806x 的旧 hwmon 路径处理，以及 IPQ40xx 特殊 mt76 温度读取逻辑。上游简化版本尚未验证这些旧设备行为，因此暂不覆盖。只有在对应硬件实测或可靠 fixture 验证通过后，才重新评估删减。

## 3. 本次已吸收的上游改进

本次以 `ZqinKing/wrt_release` 的上游主线为基础，选择性吸收：

- `usb.config`、`emmc.config` 增加 `block-mount`，让两个存储片段都能独立满足挂载依赖。
- `nss.config`、`nssppe.config` 与 Gemtek W1701K profile 增加 `luci-app-usteer`。
- 加入 usteer 的 nginx-mod-ubus 兼容补丁，使用零 fuzz、可重复执行检查，并增加回归测试。
- 更新 Vantage bootstrap 迁移补丁上下文。
- 加入 Rust host 预构建工具链优化：仅在 GitHub Actions 中尝试复用与 feeds 中版本匹配的 Rustup host 工具链；若检测、安装或 target 解析失败，保留原 Rust 源码构建流程；构建退出时恢复共享 staging 状态。
- 增加 Rust 预构建恢复、路径安全和 fallback 测试。
- 增加 ZTE F7015TV3 的 `luci-app-zte-mesh`。
- 移除 proxy fragment 中已过时的 Passwall Kconfig 项。
- 删除仓库没有配置引用的旧 timecontrol 下载钩子和 EasyTier 旧修复钩子。
- 在 `.gitignore` 中忽略 `imm-mt7621/`。

## 4. 本次刻意没有照搬的上游变更

### custom_feed 精简

上游清理将 OpenClash、HomeProxy、Nikki 及其他包从 custom_feed 的同步和验证中移除。本仓库仍保留这些入口，其中 OpenClash 尤其重要：上游 feed 清理函数会删除 feeds/luci 中的 OpenClash，所以若同时移除本地 custom_feed 来源，最终固件将无法获得所选的 OpenClash 包。

后续只有确认设备配置、编译片段、外部仓库入口、验证清单和测试中均无引用，且用户确认不再使用后，才可移除对应包。

### tempinfo 简化

上游新版本改为统一读取 `phy*/hwmon*/temp1_input`，并删除了对 IPQ40xx / IPQ806x 旧路径的特殊处理。本仓库先保留本地实现，直到旧平台验证完成。

## 5. 自动化验证约定

仓库测试 workflow 只执行脚本语法检查和本地测试，不触发固件编译。至少运行：

```bash
find . -type f -name '*.sh' -print0 | xargs -0 -r -n1 bash -n
bash tests/feed_sync.sh
bash tests/tempinfo.sh
bash tests/usteer.sh
bash tests/rust_host_prebuilt.sh
bash tests/fork_invariants.sh
```

`tests/feed_index.sh` 需要一个已准备好的 OpenWrt 源码树作为输入，可在有对应源码缓存的专门 QA 环境运行；它测试 feeds 索引与安装路径，不是固件编译。

每次同步还应检查：
- 两套 JDCloud IPQ60xx profile 仍加载 `re_ss_01_custom`。
- `custom_feed.sh` 的 OpenClash、HomeProxy、Nikki、VNT2 来源与 `verify.sh` 的安装路径要求一致。
- FFmpeg 独立 IPK PR #1 已关闭；main 不应再包含独立 FFmpeg workflow 或 `CONFIG_PACKAGE_ffmpeg=m`。固件内集成作为后续单独任务。
- Vantage 与 usteer patch 可以以零 fuzz 应用，且重复运行不会二次修改。
- Rust host 优化只在 Actions 环境启用，且 cleanup/fallback 测试通过。

## 6. 分支保护建议

为保护 `main`，建议在 GitHub Branch protection 或 Rulesets 中至少启用：
- 禁止强制推送。
- 禁止删除分支。

当前若仍使用自动化工具直接向 `main` 提交，则暂时不要要求 PR-only 合并或强制状态检查；待所有写入工作流都改为 feature branch + PR 后，再要求 PR 和本测试 workflow 的成功状态检查。保护设置属于 GitHub 仓库管理设置，必须在仓库 Settings 中配置。
