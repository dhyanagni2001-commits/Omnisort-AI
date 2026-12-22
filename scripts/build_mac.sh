#!/bin/bash
# Build dist/OmniSort-<version>-arm64.zip on an Apple Silicon Mac.
# Needs Node.js, uv (https://docs.astral.sh/uv) and the Xcode command line tools. Set SKIP_TESTS=1 to leave out the tests.
set -euo pipefail
cd "$(dirname "$0")/.."

OLLAMA_VERSION=v0.40.24
OLLAMA_SHA256=c80e7b0e96d5ba001f5c3a46c4d9eab36274c8a108c1523d093f68d0550a8eb1
EMBEDDING_REPO=Qdrant/bge-small-en-v1.5-onnx-Q
EMBEDDING_REVISION=aa8f8b060edb00e03bfdd08813a2949946c8ba55

[ "$(uname -sm)" = "Darwin arm64" ] || { echo "Run this on an Apple Silicon Mac."; exit 1; }
mkdir -p build/cache build/logs
PY=.venv/bin/python

echo "Installing packages"
[ -x "$PY" ] || uv venv --python 3.12 .venv
uv pip install -q --python "$PY" -r backend/requirements-dev.txt
(cd electron-app && if [ -f package-lock.json ]; then npm ci --no-fund --no-audit; else npm install --no-fund --no-audit; fi) >build/logs/npm.log 2>&1

fetch_engine() {
  local archive="build/cache/ollama-$OLLAMA_VERSION.tgz" out=build/engine
  [ -f "$out/.$OLLAMA_VERSION-llamacpp" ] && return
  [ -f "$archive" ] || curl -fsSL --retry 3 -o "$archive.part" \
    "https://github.com/ollama/ollama/releases/download/$OLLAMA_VERSION/ollama-darwin.tgz"
  [ -f "$archive.part" ] && mv "$archive.part" "$archive"
  echo "$OLLAMA_SHA256  $archive" | shasum -a 256 -c - >/dev/null
  rm -rf "$out" && mkdir -p "$out"
  tar -xzf "$archive" -C "$out"
  # The app's models run on llama.cpp, so the MLX runner and the conversion tool are not needed.
  rm -rf "$out"/mlx* "$out"/libmlx* "$out"/libjaccl* "$out"/libollama_xgrammar* "$out"/llama-quantize
  # Keep only what an Apple Silicon Mac runs. Intel files are about a quarter of the download.
  find "$out" -type f \( -name '*.so' -o -name '*.dylib' -o -perm +111 \) | while read -r file; do
    archs=$(lipo -archs "$file" 2>/dev/null) || continue
    case " $archs " in
      " arm64 ") ;;
      *" arm64 "*) lipo -thin arm64 "$file" -output "$file.thin" && mv "$file.thin" "$file"
                   chmod 755 "$file" && codesign --force --sign - "$file" 2>/dev/null ;;
      *) rm "$file" ;;
    esac
  done
  find "$out" -type l ! -exec test -e {} \; -delete
  touch "$out/.$OLLAMA_VERSION-llamacpp"
}

fetch_embedding() {
  [ -f "build/embedding/.$EMBEDDING_REVISION" ] && return
  rm -rf build/embedding
  "$PY" -c "import sys; from huggingface_hub import snapshot_download as d; d(sys.argv[1], revision=sys.argv[2], local_dir='build/embedding')" \
    "$EMBEDDING_REPO" "$EMBEDDING_REVISION"
  rm -rf build/embedding/.cache
  touch "build/embedding/.$EMBEDDING_REVISION"
}

freeze_backend() {
  "$PY" -m PyInstaller scripts/omnisort-backend.spec --noconfirm --clean --log-level WARN \
    --distpath build/backend --workpath build/pyinstaller
}

build_keyhelper() {
  swiftc -O -target arm64-apple-macos14.0 keyhelper/main.swift -o build/keyhelper
  codesign --force --sign - build/keyhelper
}

run_tests() { [ -n "${SKIP_TESTS:-}" ] || "$PY" -m pytest -q tests; }

# These do not depend on each other, so they run together.
build_keyhelper     # First, because a test uses it.
echo "Building the backend, preparing the AI engine, and running tests"
names=(fetch_engine fetch_embedding freeze_backend run_tests) pids=()
for name in "${names[@]}"; do (set -e; "$name") >"build/logs/$name.log" 2>&1 & pids+=($!); done
failed=0
for i in "${!pids[@]}"; do
  wait "${pids[$i]}" || { failed=1; echo "FAILED: ${names[$i]}"; tail -30 "build/logs/${names[$i]}.log"; }
done
[ $failed = 0 ] || exit 1
tail -1 build/logs/run_tests.log

"$PY" scripts/collect_licenses.py >/dev/null
rsync -a --delete build/engine/ build/backend/omnisort-backend/_internal/ollama/
rsync -a --delete build/embedding/ build/backend/omnisort-backend/_internal/embedding/
cp build/keyhelper build/backend/omnisort-backend/_internal/keyhelper
# Fail here rather than ship a GPL encoder.
if find build/backend -iname '*x265*' | grep -q .; then echo "x265 must not be shipped"; exit 1; fi

echo "Packaging the app"
rm -rf dist
(cd electron-app && npm run build) >build/logs/electron.log 2>&1 || { tail -40 build/logs/electron.log; exit 1; }
codesign --verify --deep --strict dist/mac-arm64/OmniSort.app
ls -lh dist/*.zip
