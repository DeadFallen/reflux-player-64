#!/usr/bin/env bash
# Package a Development or Shipping Android ARM64 ASTC APK using an existing Linux UE install.
set -euo pipefail
shopt -s nullglob
P=$(cd "$(dirname "$0")/.." && pwd)
root=$(dirname "$P")
config=${1:-Development}
fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ "$(uname -sm)" == "Linux x86_64" ]] || fail "Expected an x86_64 Linux host"
publish="$P/Build/AndroidApp/Linux"
if [[ ${CHECK_ONLY:-0} != 1 ]]; then
    # Serialize Linux packagers and withdraw previous outputs before preflight.
    mkdir -p "$P/Saved"
    exec 9>"$P/Saved/AndroidLinux.lock"
    flock -n 9 || fail "An Android Linux packaging run is already active"
    [[ ! -L "$publish" ]] || fail "Linux output directory must not be a symlink"
    mkdir -p "$publish"
    previous=("$publish"/*.apk "$P/Build/AndroidApp"/RefluxPlayer-*-android.apk)
    if (( ${#previous[@]} )); then
        retired=$(mktemp -d "$P/Saved/AndroidLinux.previous.XXXXXX")
        # Also withdraw outputs from the old Linux layout. Keep the files for manual use.
        mkdir "$retired/current-layout" "$retired/old-layout"
        for artifact in "${previous[@]}"; do
            if [[ "$artifact" == "$publish/"* ]]; then
                mv -- "$artifact" "$retired/current-layout/"
            else
                mv -- "$artifact" "$retired/old-layout/"
            fi
        done
        printf 'Previous APKs moved to %s\n' "$retired"
    fi
fi
[[ "$config" == Development || "$config" == Shipping ]] || fail "Use Development or Shipping"
engine="${UE:?Set UE to the installed Linux UE 5.8.4 root}/Engine"
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:-"$HOME/Android/Sdk"}}
ndk=${ANDROID_NDK_HOME:-"$sdk/ndk/27.2.12479018"}
tools="$sdk/build-tools/${ANDROID_BUILD_TOOLS:-36.0.0}"
ndk_bin="$ndk/toolchains/llvm/prebuilt/linux-x86_64/bin"
readelf="$ndk_bin/llvm-readelf"
strip="$ndk_bin/llvm-strip"
libs="$P/Build/RefluxLibs"

for tool in "$engine/Build/BatchFiles/RunUAT.sh" "$engine/Binaries/Linux/UnrealPak" \
            "${JAVA_HOME:?Set JAVA_HOME to a Java 21 JDK}/bin/java" "$JAVA_HOME/bin/javac" \
            "$tools/aapt2" "$tools/apksigner" "$tools/zipalign" "$readelf" "$strip"; do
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
work=$(mktemp -d "$P/Saved/AndroidLinux.XXXXXX")
pending=
trap 'rm -rf -- "$work"; if [[ -n "$pending" ]]; then rm -f -- "$pending"; fi' EXIT
log="$P/Saved/package_android_linux.log"
extract_log="$P/Saved/package_android_linux_extract.log"
disk_guard() {
    local phase=$1
    shift
    python3 "$root/tools/e050_watch_disk.py" --phase "$phase" --path "$work" --path "$publish" \
        --path "${GRADLE_USER_HOME:-$HOME/.gradle}" --path "${TMPDIR:-/tmp}" -- "$@"
}
turnkey_log="$P/Saved/package_android_linux_turnkey.log"
if ! disk_guard turnkey "$engine/Build/BatchFiles/RunUAT.sh" Turnkey \
    -command=VerifySdk -platform=Android -project="$P/RefluxPlayer.uproject" \
    -unattended -nop4 -utf8output > "$turnkey_log" 2>&1; then
    tail -30 "$turnkey_log" >&2
    fail "Turnkey VerifySdk failed. Full log: $turnkey_log"
fi
# Turnkey can exit successfully after reporting an invalid SDK.
awk '
    /(^|[[:space:]])Android:[[:space:]]*\(Status=/ {
        found++
        if ($0 !~ /Android:[[:space:]]*\(Status=Valid[,)]/) invalid++
    }
    END {exit (!found || invalid)}
' "$turnkey_log" || fail "Turnkey did not report a valid Android SDK. Full log: $turnkey_log"

python3 "$root/tools/verify_android_apk.py" snapshot "$libs" "$work/native.json" --strip "$strip"
python3 "$P/Tools/set_version.py"
if ! disk_guard uat "$engine/Build/BatchFiles/RunUAT.sh" BuildCookRun -project="$P/RefluxPlayer.uproject" \
    -target=RefluxPlayer -platform=Android -cookflavor=ASTC -clientconfig="$config" \
    -build -cook -pak -stage -stagingdirectory="$work/stage" -package -archive -archivedirectory="$work/out" \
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
python3 "$root/tools/verify_android_apk.py" audit "$apk" "$work/native.json" --readelf "$readelf"

# Configuration uses the APK's embedded OBB and a single pak (no IoStore).
disk_guard obb unzip -p "$apk" assets/main.obb.png > "$work/main.obb" 2> "$extract_log"
disk_guard obb unzip -q "$work/main.obb" 'RefluxPlayer/Content/*' -d "$work/obb" >> "$extract_log" 2>&1
content="$work/obb/RefluxPlayer/Content"
paks=("$content"/Paks/*.pak)
(( ${#paks[@]} == 1 )) || fail "Expected one embedded Reflux pak; audit stops on other layouts"
mkdir -p "$work/pak"
disk_guard pak "$engine/Binaries/Linux/UnrealPak" "${paks[0]}" -Extract "$work/pak" >> "$extract_log" 2>&1
mapfile -d '' -t cooked < <(find "$work/pak" -type d -path '*/RefluxPlayer/Content' -print0)
if (( ${#cooked[@]} == 0 )) && [[ -d "$work/pak/Content" ]]; then
    cooked=("$work/pak/Content")
fi
(( ${#cooked[@]} == 1 )) || fail "Expected one cooked Content directory"
disk_guard audit-copy cp -a "${cooked[0]}/." "$content/" >> "$extract_log" 2>&1
python3 "$P/Tools/check_clean.py" "$content"
version=$(cat "$P/Tools/version.txt")
[[ "$version" =~ ^[0-9]+([.][0-9]+)+([+-][A-Za-z0-9.-]+)?$ ]] || fail "Invalid APK version"
name="RefluxPlayer-$version-android.apk"
hash=$(sha256sum "$apk")
# Move to a hidden pending filename on the destination filesystem, then rename.
pending=$(mktemp "$publish/.apk.XXXXXX")
disk_guard publish mv -f -- "$apk" "$pending" >> "$extract_log" 2>&1
mv -T -- "$pending" "$publish/$name"
pending=
printf '%s  %s\n' "${hash%% *}" "$publish/$name"
