#!/bin/bash
# Builds the picture encoder library (and, for Android, the film library reflux_video.c): build.sh mac|android <out folder> (Windows: .github/workflows/native-libs.yml)
set -e; cd "$(dirname "$0")"; OUT="${2:?out folder}"; mkdir -p "$OUT"
SRC=(reflux_astc.cpp $(ls astcenc/Source/astcenc_*.cpp))
DEF=(-DASTCENC_NEON=1 -DASTCENC_SVE=0 -DASTCENC_SSE=0 -DASTCENC_AVX=0 -DASTCENC_POPCNT=0 -DASTCENC_F16C=0 -DNDEBUG)
FLAGS=(-O3 -std=c++17 -fPIC -shared -fvisibility=hidden "${DEF[@]}")
case "$1" in
  mac) clang++ -arch arm64 -mmacosx-version-min=12.0 "${FLAGS[@]}" "${SRC[@]}" -o "$OUT/libreflux_astc.dylib" ;;
  android)
    case "$(uname -s)" in
      Linux) HOST=linux-x86_64; SDK_DEFAULT="$HOME/Android/Sdk" ;;
      Darwin) HOST=darwin-x86_64; SDK_DEFAULT="$HOME/Library/Android/sdk" ;;
      *) echo "Unsupported Android build host" >&2; exit 1 ;;
    esac
    SDK="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-$SDK_DEFAULT}}"
    NDK="${ANDROID_NDK_HOME:-$SDK/ndk/27.2.12479018}"
    TC="$NDK/toolchains/llvm/prebuilt/$HOST"
    test -x "$TC/bin/aarch64-linux-android29-clang" || { echo "Android NDK toolchain missing: $TC" >&2; exit 1; }
    CXX="$TC/bin/aarch64-linux-android29-clang++"
    "$CXX" "${FLAGS[@]}" -static-libstdc++ -Wl,-z,max-page-size=16384 "${SRC[@]}" -o "$OUT/libreflux_astc.so"
    "$TC/bin/llvm-strip" "$OUT/libreflux_astc.so"
    # films with Android's own codecs (Android 9+ for the NDK media functions used)
    "${CXX%++}" -O2 -fPIC -shared -fvisibility=hidden -Wall -Wl,-z,max-page-size=16384 reflux_video.c -lmediandk -llog -o "$OUT/libreflux_video.so"
    "$TC/bin/llvm-strip" "$OUT/libreflux_video.so" ;;
  *) echo "mac or android"; exit 1 ;;
esac
