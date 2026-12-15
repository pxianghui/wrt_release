# RE-SS-01 定制 FFmpeg 独立编译

本方案从 wrt_release 当前为 JDCloud RE-SS-01 配置的 ImmortalWrt 源码和 feeds 中，独立编译 FFmpeg 软件包，不重编整套固件，也不修改默认固件软件包清单。

## 目标设备

- 设备：JDCloud RE-SS-01
- Target：qualcommax/ipq60xx
- 架构：aarch64_cortex-a53
- 构建配置：wrt_core/compilecfg/jdcloud_ipq60xx_immwrt.ini

## 输出软件包

| IPK | 用途 |
| --- | --- |
| ffmpeg | FFmpeg 命令行工具 |
| ffprobe | 媒体信息探测工具 |
| libffmpeg | FFmpeg 运行库 |
| libopus | Opus 编码支持 |
| lame-lib | MP3 编码支持 |

FFmpeg 保留上游完整原生容器和编解码组件集，以支持 yt-dlp 对分离音视频流进行无重新编码的合并/重新封装，并保留 MP4、WebM、Matroska 等常用容器能力。提供原生 AAC、Opus 和 MP3 音频编码选项，并保留 BZip2 压缩 Matroska 轨道读取支持（依赖 libbz2）。

该配置关闭 ALSA、SDL、DRM、V4L2、采集/输出设备、FFmpeg TLS，以及 GPL/nonfree 外部编码库；不选择 kmod。若 packages feed 带有额外的 `140-vf-deinterlace-v4l2m2m.patch`，构建脚本会在 FFmpeg 配方中追加 `--disable-filter=deinterlace_v4l2m2m`。该滤镜自身直接包含 `drm_fourcc.h`，与本项目明确关闭 DRM/V4L2 的轻量目标不兼容；禁用的是这个可选滤镜，不影响常见容器封装、stream-copy remux、AAC/Opus/MP3 音频能力。yt-dlp 本身负责 HTTPS 下载，FFmpeg 只处理本地媒体文件，因此 FFmpeg 不需要 TLS。

## 编译

在 wrt_release 仓库根目录运行：

~~~bash
bash ./build_ffmpeg.sh jdcloud_ipq60xx_immwrt
~~~

脚本使用设备 INI 中的源码地址、分支和 BUILD_DIR。若源码树或 packages feed 中的 FFmpeg 配方尚未准备好，会通过仓库正常的 build.sh debug 流程准备源码和 feeds；debug 流程不会完整编译固件。

随后脚本临时配置 FFmpeg 所需的 Kconfig 选项，执行单包构建目标：

~~~bash
make package/feeds/packages/ffmpeg/compile -j"$(nproc)" V=s
~~~

配置完成后会恢复原来的源码 .config，不会把这些选项带入下次固件编译。脚本只删除构建输出目录中本次涉及软件包的旧 IPK，不删除源码、缓存或下载文件。

## 构建产物与校验

产物保存在：

~~~text
ffmpeg-packages/jdcloud_ipq60xx_immwrt/
~~~

目录包含五个 IPK 和 BUILD_INFO.md（源码提交、packages feed 提交、FFmpeg 版本及 SHA256）。

构建结束前，校验器会检查：

1. 五个软件包全部存在，且每个软件包只出现一次。
2. 所有 IPK 的 Architecture 均为 aarch64_cortex-a53。
3. ffmpeg 和 ffprobe 依赖 libffmpeg。
4. libffmpeg 声明依赖 libopus 和 lame-lib。
5. `libffmpeg` 不声明 `Provides` 虚拟包别名，避免与固件 feeds 中同名真实包冲突（尤其是 `libffmpeg-full`）。构建前会自动清理上游旧别名，构建后再次校验。\n6. 所有五个 IPK 的直接运行依赖中均不允许出现 alsa-lib、libasound 或任何 kmod 包。

上述校验检查的是 IPK 控制文件中声明的直接依赖；安装前仍应让设备当前软件源解析完整依赖关系，不要使用 --force-depends。

## GitHub Actions

在 GitHub Actions 中运行 “Build customized FFmpeg IPKs for RE-SS-01” 工作流，产物作为保留 30 天的 artifact 上传。

## 安装示例

将五个 IPK 上传到路由器的临时目录后，按依赖顺序安装：

~~~sh
opkg install   /tmp/ffmpeg-ipks/libopus_*.ipk   /tmp/ffmpeg-ipks/lame-lib_*.ipk   /tmp/ffmpeg-ipks/libffmpeg_*.ipk   /tmp/ffmpeg-ipks/ffmpeg_*.ipk   /tmp/ffmpeg-ipks/ffprobe_*.ipk
~~~

若 opkg 提示缺少依赖或架构不匹配，请停止安装并检查构建信息及软件源，不要强制安装。构建产物按仓库当前源码和 feeds 生成，不能仅凭 CPU 架构相同就认定它与任意其他分支/固件 ABI 完全兼容。

## 实机验收

安装成功后检查：

~~~sh
ffmpeg -version
ffprobe -version
ffmpeg -hide_banner -muxers 2>/dev/null | grep -E 'matroska|mp4|webm'
ffmpeg -hide_banner -demuxers 2>/dev/null | grep -E 'matroska|mov'
~~~

然后回到 yt-dlp LuCI 页面，用支持分离音视频流的网站进行短视频测试，确认任务成功合并。再做一项音频提取测试，分别验证 MP3 和 Opus 输出。

### 自动构建触发说明

独立构建工作流已注册在仓库默认分支 `main`，并处于启用状态。向本功能 PR（`ffmpeg-merge-ipk`）推送涉及本构建脚本、校验器或本文档的提交时，会触发 GitHub Actions 的 PR 构建检查；也可以在 Actions 页面手动运行该工作流。该工作流只生成 RE-SS-01 的独立 IPK，不会编译或发布整机固件。
