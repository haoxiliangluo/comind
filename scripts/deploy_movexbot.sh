#!/usr/bin/env bash
# 分发 comind 包到远端机器（分块传输 + sha256 校验 + 包内 update.sh 安装）
# 可通过环境变量覆盖：
#   COMIND_ROOT  仓库根目录（默认脚本上级目录）
#   DEPLOY_HOST  目标 SSH 主机（默认 movexbot@10.88.88.88）
set -euo pipefail

ROOT="${COMIND_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
VER="$(tr -d ' \r\n' < "$ROOT/VERSION")"
SRC="${COMIND_DIST_DIR:-$ROOT/dist-release}"
UNAME_M="${DEPLOY_ARCH:-$(uname -m)}"
PKG="comind-${VER}-linux-${UNAME_M}.tar.gz"
[ -f "$SRC/$PKG" ] || { echo "FAIL: 找不到发布包 $SRC/$PKG" >&2; exit 1; }
SHA="$(sha256sum "$SRC/$PKG" | awk '{print $1}')"
HOST="${DEPLOY_HOST:-movexbot@10.88.88.88}"
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=15)

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

echo "==> 版本 $VER sha256=$SHA ($HOST)"
ssh "${SSH_OPTS[@]}" "$HOST" "mkdir -p ~/.comind/upload && rm -f ~/.comind/upload/${PKG}.* ~/.comind/upload/${PKG}"

split -b 4M -d -a 3 "$SRC/$PKG" "$WORK/${PKG}.part."
PARTS=("$WORK/${PKG}.part."*)
N="${#PARTS[@]}"
echo "==> 分块 $N 块"

for part_path in "${PARTS[@]}"; do
    part="$(basename "$part_path")"
    local_sz="$(stat -c%s "$part_path")"
    uploaded=0
    for try in 1 2 3; do
        if scp "${SSH_OPTS[@]}" "$part_path" "$HOST:~/.comind/upload/$part" >/dev/null 2>&1; then
            remote_sz="$(ssh "${SSH_OPTS[@]}" "$HOST" "stat -c%s ~/.comind/upload/$part 2>/dev/null || echo 0")"
            if [ "$remote_sz" = "$local_sz" ]; then
                uploaded=1
                break
            fi
        fi
        echo "   重试 $part ($try)"; sleep 2
    done
    [ "$uploaded" = "1" ] || { echo "FAIL: 分块 $part 上传 3 次仍失败" >&2; exit 1; }
done

echo "==> 远端合并 + 校验"
REMOTE_SHA="$(ssh "${SSH_OPTS[@]}" "$HOST" "cd ~/.comind/upload && cat ${PKG}.part.* > $PKG && sha256sum $PKG" | awk '{print $1}')"
[ -n "$REMOTE_SHA" ] && [ "$REMOTE_SHA" = "$SHA" ] || {
    echo "FAIL: sha256 不一致（期望 $SHA，远端 ${REMOTE_SHA:-<empty>}）" >&2
    exit 1
}

echo "==> 覆盖 latest.json + 包到 ~/.comind/"
scp "${SSH_OPTS[@]}" "$SRC/latest.json" "$HOST:~/.comind/latest.json" >/dev/null
ssh "${SSH_OPTS[@]}" "$HOST" "mv ~/.comind/upload/$PKG ~/.comind/$PKG && rm -f ~/.comind/upload/${PKG}.part.* && ls -la ~/.comind/$PKG ~/.comind/latest.json"

echo "==> 包内 update.sh 安装"
ssh "${SSH_OPTS[@]}" "$HOST" "set -euo pipefail; UPD=\$(mktemp -d); trap 'rm -rf \"\$UPD\"' EXIT; tar xzf ~/.comind/$PKG -C \"\$UPD\"; d=\$(find \"\$UPD\" -mindepth 1 -maxdepth 1 -type d | head -1); cd \"\$d\"; bash update.sh"
echo "DONE"
