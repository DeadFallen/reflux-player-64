#!/bin/bash
# Builds what Reflux Player for Android needs to make the pack on the phone: the importer as a native library
# (libRefluxImporter.so, .NET NativeAOT for linux-bionic-arm64), the picture encoder and the film library.
#   tools/build_android.sh <out folder>
# Needs the Android NDK (ANDROID_NDK_HOME, or NDK 27.2.12479018 in the Android SDK) and the .NET 10 SDK.
set -e; cd "$(dirname "$0")/.."; OUT="$(mkdir -p "${1:?out folder}" && cd "$1" && pwd)"
case "$(uname -s)" in
  Linux) HOST=linux-x86_64; SDK_DEFAULT="$HOME/Android/Sdk" ;;
  Darwin) HOST=darwin-x86_64; SDK_DEFAULT="$HOME/Library/Android/sdk" ;;
  *) echo "Unsupported Android build host" >&2; exit 1 ;;
esac
SDK="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-$SDK_DEFAULT}}"
NDK="${ANDROID_NDK_HOME:-$SDK/ndk/27.2.12479018}"
TC="$NDK/toolchains/llvm/prebuilt/$HOST"
test -x "$TC/bin/aarch64-linux-android29-clang" || { echo "Android NDK toolchain missing: $TC" >&2; exit 1; }
native/build.sh android "$OUT"
W="$(mktemp -d)"; trap 'rm -rf "$W" "$W.log"' EXIT
PATH="$TC/bin:$PATH" dotnet publish Importer -c Release -r linux-bionic-arm64 -p:PublishAot=true -p:NativeLib=Shared \
  -p:DisableUnsupportedError=true -p:PublishAotUsingRuntimePack=true -p:TrimMode=partial -p:SysRoot="$TC/sysroot" \
  -p:CppCompilerAndLinker="$TC/bin/aarch64-linux-android29-clang" -p:ObjCopyName="$TC/bin/llvm-objcopy" \
  -p:LinkerFlavor=lld -p:StripSymbols=true -o "$W" > "$W.log" 2>&1 || { grep -E "error" "$W.log" | head -20; exit 1; }
cp "$W/RefluxImporter.so" "$OUT/libRefluxImporter.so"
ls -la "$OUT"
