#!/usr/bin/env bash
# Prepare the CI SDK side-by-side NDK. No UE or Gradle dependencies.
set -euo pipefail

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
if [[ ! -x "$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android29-clang" ]]; then
    # Hosted images normally have the Android SDK licenses installed.
    "$manager" --sdk_root="$sdk" --install "ndk;$revision"
fi
grep -Ex 'Pkg.Revision[[:blank:]]*=[[:blank:]]*27\.2\.12479018[[:blank:]]*' "$ndk/source.properties"
test -x "$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android29-clang"
notice "ndk=$revision host=linux-x86_64"
printf 'ANDROID_HOME=%s\nANDROID_SDK_ROOT=%s\nANDROID_NDK_HOME=%s\n' "$sdk" "$sdk" "$ndk" >> "${GITHUB_ENV:?}"
