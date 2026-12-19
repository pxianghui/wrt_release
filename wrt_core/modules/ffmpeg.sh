#!/usr/bin/env bash
# Keep FFmpeg feed component support in sync with target-specific configs.

patch_ffmpeg_component_support() {
    local ffmpeg_dir="$BUILD_DIR/feeds/packages/multimedia/ffmpeg"
    local patcher="$BASE_PATH/ci/patch_ffmpeg_components.py"

    if [[ ! -d "$ffmpeg_dir" ]]; then
        echo "错误：packages feed 中未找到 FFmpeg 配方：$ffmpeg_dir" >&2
        return 1
    fi
    if [[ ! -f "$patcher" ]]; then
        echo "错误：FFmpeg 组件补丁器不存在：$patcher" >&2
        return 1
    fi

    echo "正在为 FFmpeg 配方补齐 AAC/FLAC 编码器、AAC/FLAC/WAV/MKV/WebM 封装及 swresample 支持..."
    python3 "$patcher" "$ffmpeg_dir"
}
