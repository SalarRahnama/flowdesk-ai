#!/usr/bin/env bash
set -euo pipefail

tool_dir="${1:-.toolchain}"
mkdir -p "$tool_dir/pnpm-linux"
archive="$tool_dir/pnpm-linux-x64.tar.gz"
curl --fail --silent --show-error --location \
  https://github.com/pnpm/pnpm/releases/download/v12.4.0/pnpm-linux-x64.tar.gz \
  --output "$archive"
printf '%s  %s\n' fcff7ecad46365d356718a40a88a72b4c02eae9d075d567e032697d769f3d999 "$archive" | sha256sum -c
tar -xzf "$archive" -C "$tool_dir/pnpm-linux"
install "$(find "$tool_dir/pnpm-linux" -type f -name pnpm -print -quit)" "$tool_dir/pnpm"
test "$("$tool_dir/pnpm" --version)" = 12.4.0
