#!/usr/bin/env bash
# Prepare the CI side-by-side NDK, optionally with the Android 36 SDK.
set -euo pipefail

case ${1:-} in
    ""|--with-sdk36) ;;
    *) echo "Usage: $0 [--with-sdk36]" >&2; exit 2 ;;
esac
test "$#" -le 1
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:-/usr/local/lib/android/sdk}}
revision=27.2.12479018
ndk="$sdk/ndk/$revision"
manager=
shopt -s nullglob
for candidate in "$sdk/cmdline-tools/latest/bin/sdkmanager" "$sdk"/cmdline-tools/*/bin/sdkmanager "$sdk/tools/bin/sdkmanager"; do
    if [[ -x "$candidate" ]]; then
        manager=$candidate
        break
    fi
done
if [[ -z "$manager" ]]; then
    manager=$(command -v sdkmanager || true)
fi
if [[ -z "$manager" ]]; then
    python3 "$(dirname "$0")/install_android_cli.py" "$sdk"
    manager="$sdk/cmdline-tools/latest/bin/sdkmanager"
fi
test -x "$manager"
notice() { printf '::notice::%s\n' "$*"; }
notice "sdkmanager=${manager#"$sdk/"} version=$("$manager" --sdk_root="$sdk" --version | awk 'NF {version=$0} END {print version}')"
packages=()
if [[ ! -x "$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android29-clang" ]]; then
    packages+=("ndk;$revision")
fi
if [[ ${1:-} == --with-sdk36 ]]; then
    if [[ ! -s "$sdk/platforms/android-36/android.jar" ]]; then
        packages+=("platforms;android-36")
    fi
    if [[ ! -x "$sdk/build-tools/36.0.0/aapt2" || ! -x "$sdk/build-tools/36.0.0/apksigner" ||
          ! -x "$sdk/build-tools/36.0.0/zipalign" ]]; then
        packages+=("build-tools;36.0.0")
    fi
fi
if (( ${#packages[@]} )); then
    # Hosted images normally have the Android SDK licenses installed.
    "$manager" --sdk_root="$sdk" --install "${packages[@]}"
fi
grep -Ex 'Pkg.Revision[[:blank:]]*=[[:blank:]]*27\.2\.12479018[[:blank:]]*' "$ndk/source.properties"
test -x "$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android29-clang"
if [[ ${1:-} == --with-sdk36 ]]; then
    test -s "$sdk/platforms/android-36/android.jar"
    for tool in aapt2 apksigner zipalign; do
        test -x "$sdk/build-tools/36.0.0/$tool"
    done
    notice "android_platform=36 build_tools=36.0.0"
fi
notice "ndk=$revision host=linux-x86_64"
printf 'ANDROID_HOME=%s\nANDROID_SDK_ROOT=%s\nANDROID_NDK_HOME=%s\n' "$sdk" "$sdk" "$ndk" >> "${GITHUB_ENV:?}"
