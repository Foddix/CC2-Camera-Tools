#!/usr/bin/env bash
# Build the two review executables locally. Never connect to a printer.
set -euo pipefail

if (( $# != 3 )); then
  echo "Usage: bash scripts/build-arm.sh PREPARED_SOURCE TOOLCHAIN NEW_OUTPUT" >&2
  exit 2
fi
tools=$(cd "$(dirname "$0")/.." && pwd -P)
src=$(realpath -e "$1")
export STAGING_DIR
STAGING_DIR=$(realpath -e "$2")
out=$(realpath -m "$3")
case "$src$STAGING_DIR$out" in
  *[[:space:],]*) echo "Select Linux source, toolchain and output paths without whitespace or commas" >&2; exit 2 ;;
esac
export PATH="$STAGING_DIR/bin:$PATH"
cc="$STAGING_DIR/bin/arm-openwrt-linux-gnueabi-gcc"
cxx="$STAGING_DIR/bin/arm-openwrt-linux-gnueabi-g++"
readelf="$STAGING_DIR/bin/arm-openwrt-linux-gnueabi-readelf"
lib="$src/elegoo/lib"
cam="$src/elegoo/extras/ai_camera"
openssl="$lib/openssl/bin/arm"
queue="$cam/module/offload"
arch="-mcpu=cortex-a7 -mfpu=neon-vfpv4 -mfloat-abi=hard"

test -x "$cxx"
test -f "$queue/offload_queue.cpp"
grep -q 'External detection disabled' "$cam/module/camera/ai_camera.cpp"
mkdir -m 700 -- "$out"

cmake -S "$cam" -B "$out/camera" \
  -DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=arm \
  -DCMAKE_C_COMPILER="$cc" -DCMAKE_CXX_COMPILER="$cxx" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_SKIP_RPATH=ON \
  -DCMAKE_C_FLAGS="$arch" \
  -DCMAKE_CXX_FLAGS="$arch -I$lib/curl/include -I$lib/openssl/include" \
  -DCMAKE_CXX_FLAGS_RELEASE="-O0 -DNDEBUG" \
  -DCMAKE_CXX_STANDARD_LIBRARIES="-ldl -lrt" \
  -DCMAKE_EXE_LINKER_FLAGS="-Wl,-rpath-link,$STAGING_DIR/lib -Wl,-rpath-link,$lib/ffmpeg/lib -Wl,-rpath-link,$openssl -Wl,-rpath-link,$lib/curl/bin/arm"
cmake --build "$out/camera" --target ai_camera --parallel "${JOBS:-2}"

"$cxx" -std=c++11 -Os -DNDEBUG -mcpu=cortex-a7 -mfpu=neon-vfpv4 -mfloat-abi=hard \
  -Wall -Wextra -I"$lib/nlohmann" -I"$lib/openssl/include" -I"$queue" \
  "$tools/helper/main.cpp" "$queue/offload_queue.cpp" \
  -L"$openssl" -Wl,-rpath-link,"$STAGING_DIR/lib" -Wl,-rpath-link,"$openssl" \
  -lcrypto -ldl -pthread -o "$out/cc2-offload-helper"

for artifact in "$out/camera/ai_camera" "$out/cc2-offload-helper"; do
  file "$artifact"
  sha256sum "$artifact"
  "$readelf" -d "$artifact" | grep NEEDED
  if "$readelf" -d "$artifact" | grep -E 'RPATH|RUNPATH'; then
    echo "Unexpected runtime path" >&2
    exit 1
  fi
done
