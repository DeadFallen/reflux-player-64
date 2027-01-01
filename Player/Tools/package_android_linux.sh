#!/usr/bin/env bash
# Package a Development or Shipping Android ARM64 ASTC APK using an existing Linux UE install.
set -euo pipefail
shopt -s nullglob
P=$(cd "$(dirname "$0")/.." && pwd)
root=$(dirname "$P")
config=${1:-Development}
fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ "$(uname -sm)" == "Linux x86_64" ]] || fail "Expected an x86_64 Linux host"
[[ "$config" == Development || "$config" == Shipping ]] || fail "Use Development or Shipping"
engine="${UE:?Set UE to the installed Linux UE 5.8.4 root}/Engine"
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:-"$HOME/Android/Sdk"}}
ndk=${ANDROID_NDK_HOME:-"$sdk/ndk/27.2.12479018"}
tools="$sdk/build-tools/${ANDROID_BUILD_TOOLS:-36.0.0}"
readelf="$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-readelf"
libs="$P/Build/RefluxLibs"

for tool in "$engine/Build/BatchFiles/RunUAT.sh" "$engine/Binaries/Linux/UnrealPak" \
            "${JAVA_HOME:?Set JAVA_HOME to a Java 21 JDK}/bin/java" "$JAVA_HOME/bin/javac" \
            "$tools/aapt2" "$tools/apksigner" "$tools/zipalign" "$readelf"; do
    [[ -x "$tool" ]] || fail "Missing tool: $tool"
done
jdk=$("$JAVA_HOME/bin/java" -version 2>&1)
grep -E 'version "21([."])' <<< "$jdk" >/dev/null || fail "Expected Java 21"
[[ -s "$sdk/platforms/android-36/android.jar" ]] || fail "Missing Android platform 36"
grep -Ex 'Pkg.Revision[[:blank:]]*=[[:blank:]]*27\.2\.12479018[[:blank:]]*' "$ndk/source.properties"
python3 - "$engine" <<'PY'
import json
from pathlib import Path
import sys

engine = Path(sys.argv[1])
version = json.loads((engine / "Build/Build.version").read_text())
if [version[k + "Version"] for k in ("Major", "Minor", "Patch")] != [5, 8, 4]:
    sys.exit("Expected UE 5.8.4")
if not (engine / "Build/InstalledBuild.txt").is_file() or not (engine / "Binaries/Android").is_dir():
    sys.exit("Expected an installed engine with Android binaries")
PY
python3 "$root/tools/verify_android_elf.py" "$libs" --readelf "$readelf"
python3 "$P/Tools/check_clean.py"
if [[ ${CHECK_ONLY:-0} == 1 ]]; then
    echo "Linux packaging inputs verified"
    exit 0
fi

export ANDROID_HOME="$sdk" ANDROID_SDK_ROOT="$sdk" NDKROOT="$ndk" NDK_ROOT="$ndk" ANDROID_NDK_HOME="$ndk"
export PATH="$JAVA_HOME/bin:$PATH"
mkdir -p "$P/Saved" "$P/Build/AndroidApp"
work=$(mktemp -d "$P/Saved/AndroidLinux.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
log="$P/Saved/package_android_linux.log"
extract_log="$P/Saved/package_android_linux_extract.log"
python3 "$P/Tools/set_version.py"
if ! "$engine/Build/BatchFiles/RunUAT.sh" BuildCookRun -project="$P/RefluxPlayer.uproject" \
    -target=RefluxPlayer -platform=Android -cookflavor=ASTC -clientconfig="$config" \
    -build -cook -pak -stage -package -archive -archivedirectory="$work/out" \
    -unattended -nop4 -utf8output -nodebuginfo > "$log" 2>&1; then
    tail -40 "$log" >&2
    fail "BuildCookRun failed. Full log: $log"
fi
shader_errors=$(grep -aoE 'Failed to compile Material [^ ]+ for platform [A-Z0-9_]+' "$log" |
    grep -Fxv 'Failed to compile Material M_DG_Dof.M_DG_Dof for platform GLSL_ES3_1_ANDROID' |
    sort -u || true)
[[ -z "$shader_errors" ]] || fail "$shader_errors"
apks=("$work/out"/RefluxPlayer-Android-*.apk)
(( ${#apks[@]} == 1 )) || fail "Expected one universal output APK for the selected ABI"
apk=${apks[0]}
"$tools/apksigner" verify "$apk"
"$tools/zipalign" -c -P 16 4 "$apk"
badging=$("$tools/aapt2" dump badging "$apk")
for property in "package: name='com.refluxplayer.app'" "sdkVersion:'29'" \
                "targetSdkVersion:'36'" "native-code: 'arm64-v8a'"; do
    [[ "$badging" == *"$property"* ]] || fail "APK is missing $property"
done
# Inspect every native entry before reading the three Reflux payloads.
mkdir -p "$work/native"
python3 - "$apk" "$work/native" <<'PY'
from pathlib import Path
import sys
import zipfile

expected = {"libUnreal.so", "libRefluxImporter.so", "libreflux_astc.so", "libreflux_video.so"}
with zipfile.ZipFile(sys.argv[1]) as apk:
    native = [n for n in apk.namelist() if n.startswith("lib/") and n.endswith(".so")]
    names = {n.removeprefix("lib/arm64-v8a/") for n in native}
    if len(names) != len(native) or any("/" in n for n in names) or expected - names:
        sys.exit("Unexpected APK native layout")
    for library in expected - {"libUnreal.so"}:
        Path(sys.argv[2], library).write_bytes(apk.read("lib/arm64-v8a/" + library))
PY
python3 "$root/tools/verify_android_elf.py" "$work/native" --readelf "$readelf"

# Configuration uses the APK's embedded OBB and a single pak (no IoStore).
unzip -p "$apk" assets/main.obb.png > "$work/main.obb"
unzip -q "$work/main.obb" 'RefluxPlayer/Content/*' -d "$work/obb"
content="$work/obb/RefluxPlayer/Content"
paks=("$content"/Paks/*.pak)
(( ${#paks[@]} == 1 )) || fail "Expected one embedded Reflux pak; audit stops on other layouts"
mkdir -p "$work/pak"
"$engine/Binaries/Linux/UnrealPak" "${paks[0]}" -Extract "$work/pak" > "$extract_log" 2>&1
mapfile -d '' -t cooked < <(find "$work/pak" -type d -path '*/RefluxPlayer/Content' -print0)
if (( ${#cooked[@]} == 0 )) && [[ -d "$work/pak/Content" ]]; then
    cooked=("$work/pak/Content")
fi
(( ${#cooked[@]} == 1 )) || fail "Expected one cooked Content directory"
cp -a "${cooked[0]}/." "$content/"
python3 "$P/Tools/check_clean.py" "$content"
name="RefluxPlayer-$(cat "$P/Tools/version.txt")-android.apk"
mv -f -- "$apk" "$P/Build/AndroidApp/$name"
sha256sum "$P/Build/AndroidApp/$name"
