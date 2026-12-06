#!/usr/bin/env bash
# simple-mind-map 发布打包脚本（开发机运行）
# 用法: scripts/release.sh [BASE_URL]
#   BASE_URL 可选：内网/HTTP 分发地址（如 http://download.example.com/comind），
#   不传则 latest.json 里 url 用相对路径（配合本地目录分发）。
# 产出: dist-release/
#   comind-<VER>-linux-<ARCH>.tar.gz   发布包（含 comind-server 二进制 + 前端资源 + skills/mcp + install/update/service）
#   latest.json                        版本清单（version/sha256/url）
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
VER="$(tr -d ' \r\n' < VERSION)"
BASE_URL="${1:-}"
BASE_URL="${BASE_URL%/}"
UNAME_M="$(uname -m)"
PKG_NAME="comind-${VER}-linux-${UNAME_M}"

echo "==> [1/4] 构建前端 (web/)"
(cd web && npm run build)

echo "==> [2/4] PyInstaller 打包后端 (onedir)"
rm -rf build dist/comind-server
pyinstaller --noconfirm --clean \
    --name comind-server --onedir \
    --exclude-module numpy --exclude-module matplotlib --exclude-module PyQt6 --exclude-module PyQt5 \
    --exclude-module pygame --exclude-module jedi --exclude-module IPython --exclude-module zstandard \
    --exclude-module pandas --exclude-module scipy --exclude-module PIL --exclude-module skimage \
    --exclude-module cairo --exclude-module gi --exclude-module tkinter --exclude-module pytest \
    --add-data "dist:dist" \
    --add-data "ai-assistant:ai-assistant" \
    --add-data "pi-ext:pi-ext" \
    --add-data "vendor:vendor" \
    --add-data "index.html:." \
    --add-data "map-switcher.js:." \
    --add-data "VERSION:." \
    backend.py

echo "==> [3/4] 组发布目录 + 打 tar.gz"
REL="dist-release"
STAGE="$REL/$PKG_NAME"
rm -rf "$STAGE" "$REL/$PKG_NAME.tar.gz" "$REL/latest.json"
mkdir -p "$STAGE/scripts"
cp -r dist/comind-server "$STAGE/comind-server"
cp comind.service "$STAGE/comind.service"
cp install.sh "$STAGE/install.sh"
cp update.sh "$STAGE/update.sh"
cp VERSION "$STAGE/VERSION"   # 顶层版本文件，供 install/update 对比
if [ -d skills ]; then
    cp -r skills "$STAGE/skills"
fi
if [ -d mcp ]; then
    mkdir -p "$STAGE/mcp"
    for f in mcp/*.py mcp/README.md; do
        [ -f "$f" ] && cp "$f" "$STAGE/mcp/"
    done
fi
[ -f scripts/install-pi-resources.sh ] && cp scripts/install-pi-resources.sh "$STAGE/scripts/"
[ -f scripts/install_pi_resources.py ] && cp scripts/install_pi_resources.py "$STAGE/scripts/"
chmod +x "$STAGE/install.sh" "$STAGE/update.sh" "$STAGE/scripts/install-pi-resources.sh" 2>/dev/null || true
(cd "$REL" && tar czf "$PKG_NAME.tar.gz" "$PKG_NAME")
SHA="$(sha256sum "$REL/$PKG_NAME.tar.gz" | awk '{print $1}')"

echo "==> [4/4] 生成 latest.json"
if [ -n "$BASE_URL" ]; then
    URL="$BASE_URL/$PKG_NAME.tar.gz"
else
    URL="$PKG_NAME.tar.gz"
fi
if command -v python3 >/dev/null 2>&1; then
    python3 - "$VER" "$URL" "$SHA" "$REL/latest.json" <<'PY'
import json, sys
ver, url, sha, out_path = sys.argv[1:5]
with open(out_path, "w", encoding="utf-8") as f:
    json.dump({"version": ver, "url": url, "sha256": sha}, f)
    f.write("\n")
PY
else
    cat > "$REL/latest.json" <<EOF
{"version":"$VER","url":"$URL","sha256":"$SHA"}
EOF
fi

SIZE="$(du -h "$REL/$PKG_NAME.tar.gz" | cut -f1)"
echo ""
echo "完成 ✓  版本 $VER"
echo "  发布包:  $ROOT/$REL/$PKG_NAME.tar.gz ($SIZE)"
echo "  latest:  $ROOT/$REL/latest.json"
echo ""
echo "分发方式:"
echo "  1) GitHub Releases: 上传 tar.gz，latest.json 的 url 改为下载直链"
echo "  2) 内网服务器:      python3 -m http.server 8000 -d dist-release，BASE_URL=http://IP:8000"
echo "  3) 本地目录:        scp dist-release/* 到目标机 ~/.comind/"
