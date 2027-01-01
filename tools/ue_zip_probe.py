"""Remote ZIP64 directory inventory. Never print server strings or member names."""
import argparse
import collections
import http.client
import json
import os
import posixpath
import re
import stat
import sys
import urllib.parse
import zipfile

LIMIT = 100 * 1024**2
BLOCK = 4096
MAX_DESCRIPTOR = 2 * 1024**2
MAX_DESCRIPTORS = 64
SPACE = 98396491776  # Ubuntu run 52956660008, after checkout


class Stop(Exception):
    """Only fixed messages and numeric status codes may be used here."""


class Remote:
    def __init__(self, url):
        self.url = urllib.parse.urlsplit(url.strip())
        if self.url.scheme != "https" or not self.url.hostname or self.url.username is not None:
            raise Stop("missing or invalid HTTPS secret")
        self.used = self.pos = self.size = 0
        self.etag = None
        self.fetch(0, 1)
        if self.size <= LIMIT:
            raise Stop("unexpectedly small object")

    def fetch(self, start, length):
        if length <= 0 or start < 0 or self.used + length > LIMIT:
            raise Stop("invalid range or metadata budget exceeded")
        end = start + length - 1
        headers = {"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"}
        if self.etag and not self.etag.startswith("W/"):
            headers["If-Match"] = self.etag
        # http.client never follows redirects. Close without reading any error body.
        conn = http.client.HTTPSConnection(self.url.hostname, self.url.port, timeout=40)
        try:
            target = self.url.path or "/"
            if self.url.query:
                target += "?" + self.url.query
            conn.request("GET", target, headers=headers)
            with conn.getresponse() as r:
                if r.status != 206:
                    raise Stop(f"HTTP {int(r.status)} stopped")
                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", r.getheader("Content-Range", ""))
                if not match:
                    raise Stop("invalid Content-Range")
                a, b, total = map(int, match.groups())
                if (a != start or b != end or b >= total or self.size not in (0, total)
                        or r.getheader("Content-Encoding", "identity") != "identity"
                        or r.getheader("Content-Length", str(length)) != str(length)):
                    raise Stop("range mismatch")
                tag = r.getheader("ETag")
                if self.size and self.etag != tag:
                    raise Stop("object changed")
                self.etag, self.size = tag, total
                self.used += length
                data = r.read(length)
                if len(data) != length:
                    raise Stop("short response")
                return data
        finally:
            conn.close()

    def tell(self):
        return self.pos

    def seekable(self):
        return True

    def seek(self, offset, whence=0):
        pos = (0, self.pos, self.size)[whence] + offset
        if not 0 <= pos <= self.size:
            raise Stop("invalid ZIP offset")
        self.pos = pos
        return pos

    def read(self, n=-1):
        left = self.size - self.pos
        n = left if n < 0 else min(left, n)
        if not n:
            return b""
        data = self.fetch(self.pos, n)
        self.pos += n
        return data


def inventory(remote):
    # ZipFile reads EOCD, ZIP64 locator and central directory. Never open members.
    with zipfile.ZipFile(remote) as archive:
        files = [f for f in archive.infolist() if not f.is_dir()]
    return basic(remote, files)


def basic(remote, files):
    size = sum(f.file_size for f in files)
    blocks = sum(rounded(f.file_size) for f in files)
    names = ["/" + f.filename.replace("\\", "/").lower() for f in files]

    def count(pattern):
        regex = re.compile(pattern)
        return sum(bool(regex.search(n)) for n in names)

    return {
        "bytes": dict(archive=remote.size, metadata=remote.used, files=len(files),
                      uncompressed=size, rounded_4k=blocks),
        "space": dict(remaining_with_zip=SPACE-blocks-remote.size, remaining_without_zip=SPACE-blocks),
        "host": dict(UnrealPak=count(r"/binaries/linux/unrealpak$"),
                     RunUAT=count(r"/build/batchfiles/runuat\.sh$"),
                     UAT=count(r"/automationtool\.dll$"), UBT=count(r"/unrealbuildtool\.dll$"),
                     editor=count(r"/binaries/linux/unrealeditor$"),
                     shader_worker=count(r"/binaries/linux/shadercompileworker$")),
        "android": dict(target=count(r"/binaries/linux/[^/]*androidtargetplatform[^/]*\.so$"),
                        modules=count(r"/binaries/linux/[^/]*android[^/]*\.so$"),
                        binaries=count(r"/binaries/android/"), receipts=count(r"/binaries/android/.*\.target$"),
                        arm64=count(r"/android/.*(arm64|aarch64)"),
                        precompiled=count(r"/intermediate/build/android/.*\.precompiled$")),
        "libraries": dict(android_libs=count(r"/android/.*\.(a|so)$"),
                          arm64_libs=count(r"/android/.*(arm64|aarch64).*\.(a|so)$"),
                          engine_libs=count(r"/intermediate/build/android/.*\.(a|o)$"),
                          electra=count(r"/electra[^/]*/.*/android/"),
                          project_libs=count(r"/libreflux(importer|_astc|_video)\.so$")),
        "texture": dict(astc=count("astc"), android_astc=count("android[_-]?astc"),
                        linux_astc=count(r"/linux/.*astc|astc.*/linux/"),
                        texture_module=count(r"/binaries/linux/[^/]*textureformatastc[^/]*\.so$")),
    }


def rounded(size):
    return (size + BLOCK - 1) // BLOCK * BLOCK


def profile(archive, prefix, dependencies=frozenset()):
    """Estimate a candidate installation from the directory alone."""
    nodes, required_dirs, excluded_paths = set(), set(), set()
    sizes = dict.fromkeys(("kept_files", "kept_bytes", "kept_blocks_bytes",
                           "excluded_files", "excluded_bytes", "excluded_blocks_bytes",
                           "links", "rescued_files", "rescued_bytes"), 0)
    layout = collections.Counter()
    excluded = {"Templates": "templates", "FeaturePacks": "feature_packs", "Samples": "samples"}
    for entry in archive.infolist():
        path = entry.filename.removesuffix("/")
        parts = path.split("/")
        if (entry.orig_filename != entry.filename or "\\" in path or ":" in path
                or any(part in {"", ".", ".."} for part in parts) or path in nodes):
            raise Stop("invalid or duplicate ZIP path")
        nodes.add(path)
        kind = stat.S_IFMT(entry.external_attr >> 16)
        if entry.is_dir():
            if kind not in (0, stat.S_IFDIR):
                raise Stop("invalid ZIP directory kind")
            continue
        if kind not in (0, stat.S_IFREG, stat.S_IFLNK):
            raise Stop("unsupported ZIP member kind")
        relative = path[len(prefix):] if prefix is not None and path.startswith(prefix) else ""
        top, separator, _ = relative.partition("/")
        category = excluded.get(top) if separator else None
        if category and path in dependencies:
            sizes["rescued_files"] += 1
            sizes["rescued_bytes"] += entry.file_size
            category = None
        group = "excluded" if category else "kept"
        sizes[group + "_files"] += 1
        sizes[group + "_bytes"] += entry.file_size
        sizes[group + "_blocks_bytes"] += rounded(entry.file_size)
        if category:
            excluded_paths.add(path)
            layout[category + "_bytes"] += entry.file_size
        else:
            sizes["links"] += int(kind == stat.S_IFLNK)
            parent = posixpath.dirname(path)
            while parent and parent not in required_dirs:
                required_dirs.add(parent)
                parent = posixpath.dirname(parent)
    regular_paths = {e.filename for e in archive.infolist() if not e.is_dir()}
    for path in nodes:
        parent = posixpath.dirname(path)
        while parent:
            if parent in regular_paths:
                raise Stop("ZIP entry has a non-directory parent")
            parent = posixpath.dirname(parent)
    sizes["directory_allowance_bytes"] = len(required_dirs) * BLOCK
    sizes["estimate_bytes"] = sizes["kept_blocks_bytes"] + sizes["directory_allowance_bytes"]
    sizes["remaining_before_build_bytes"] = SPACE - sizes["estimate_bytes"]
    sizes["recognized_root"] = int(prefix is not None)
    return sizes, {key + "_bytes": layout[key + "_bytes"] for key in excluded.values()}, excluded_paths


def engine_prefix(names):
    suffix = "Engine/Build/Build.version"
    roots = [name[:-len(suffix)] for name in names
             if name == suffix or name.endswith("/" + suffix)]
    return roots[0] if len(roots) == 1 else None


def inspect_build(archive, prefix):
    """Inspect bounded descriptors and resolve references against exact ZIP paths."""
    archive_names = {f.filename: f for f in archive.infolist() if not f.is_dir()}
    files = {name[len(prefix):]: f for name, f in archive_names.items()
             if name.startswith(prefix)} if prefix is not None else {}
    names = sorted(files)
    stream = archive.fp
    info = collections.Counter()
    modules = collections.Counter()
    receipts = collections.Counter()
    references = collections.defaultdict(list)

    def content(name):
        item = files.get(name)
        if item is None:
            return ""
        # Local header, filename, extra fields and compressed descriptor. Open
        # only after reserving enough budget for all of them.
        wire_bound = item.compress_size + 30 + 2 * 65535
        if (item.file_size > MAX_DESCRIPTOR or item.compress_size > MAX_DESCRIPTOR
                or info["read"] >= MAX_DESCRIPTORS
                or (isinstance(stream, Remote) and stream.used + wire_bound > LIMIT)):
            info["skipped"] += 1
            return ""
        info["read"] += 1
        with archive.open(item) as source:
            return source.read(item.file_size + 1).decode("utf-8-sig", "replace")

    def descriptor(name):
        raw = content(name)
        if not raw:
            if name in files and files[name].file_size == 0:
                info["invalid_json"] += 1
            return {}
        try:
            result = json.loads(raw)
        except ValueError:
            info["invalid_json"] += 1
            return {}
        if not isinstance(result, dict):
            info["invalid_json"] += 1
            return {}
        return result

    def reference(path, directory, group, kept_key, *, nonempty=False):
        if not isinstance(path, str):
            return False
        path = path.replace("\\", "/")
        if path.startswith("$(EngineDir)/"):
            path = "Engine/" + path[len("$(EngineDir)/"):]
        elif not path.startswith("Engine/"):
            path = posixpath.join(directory, path)
        item = files.get(posixpath.normpath(path))
        if item is None or (nonempty and not item.file_size):
            return False
        references[group, kept_key].append(item.filename)
        return True

    info["marker"] = int("Engine/Build/InstalledBuild.txt" in files)
    version = descriptor("Engine/Build/Build.version")
    info["ue584"] = int([version.get(k+"Version") for k in ("Major", "Minor", "Patch")] == [5, 8, 4])
    info["cmd"] = int("Engine/Binaries/Linux/UnrealEditor-Cmd" in files)
    info["strong_tag"] = int(isinstance(stream, Remote) and bool(stream.etag)
                             and not stream.etag.startswith("W/"))
    # Platform extensions may register installed configurations outside BaseEngine.ini.
    inis = [name for name in names if name == "Engine/Config/BaseEngine.ini"
            or (name.startswith("Engine/Platforms/Android/Config/") and name.endswith("Engine.ini"))]
    for name in inis:
        raw = content(name)
        info["platform_info"] += int(bool(re.search(
            r"^\s*\[InstalledPlatform(?:Info|s)\]", raw, re.I | re.M)))
        for line in raw.splitlines():
            if not re.match(r"^\s*[+.]?InstalledPlatformConfigurations\s*=", line, re.I):
                continue
            if not re.search(r'\bPlatformName\s*=\s*"?Android"?(?=\s*[,)]|\s*$)', line, re.I):
                continue
            info["android_ini"] += 1
            info["dev"] += int("development" in line.lower())
            info["arm64"] += int(bool(re.search("arm64|aarch64", line, re.I)))
            required = re.search(r'\bRequiredFile\s*=\s*"([^"]+)"', line, re.I)
            if required:
                info["required_files"] += 1
                info["required_present"] += int(reference(required[1], "", "build", "required_kept"))

    main_manifest = "Engine/Binaries/Linux/UnrealEditor.modules"
    manifests = [name for name in names if name.endswith(".modules") and "/Binaries/Linux/" in name]
    # Plugin and platform-extension manifests can contribute independently of UnrealEditor.modules.
    relevant = [name for name in manifests if name != main_manifest
                and re.search("android|astc|targetplatform", name, re.I)]
    modules["linux_manifests"] = len(manifests)
    modules["candidate_manifests"] = len(relevant) + int(main_manifest in files)
    for name in ([main_manifest] if main_manifest in files else []) + relevant:
        manifest = descriptor(name).get("Modules")
        if not isinstance(manifest, dict):
            info["invalid_json"] += 1
            continue
        if name == main_manifest:
            modules["editor"] = len(manifest)
        for key, path in manifest.items():
            key = key.lower()
            if "android" not in key and "astc" not in key:
                continue
            modules["declared"] += 1
            if reference(path, posixpath.dirname(name), "modules", "kept", nonempty=True):
                modules["resolved"] += 1
                modules["exact_target_platform"] += int(key == "androidtargetplatform")
                if key in {"androidtargetplatformcontrols", "androidtargetplatformsettings",
                           "androidplatformeditor", "androiddevicedetection",
                           "androidruntimesettings", "androidplatformfeatures", "textureformatastc"}:
                    modules[key] += 1
                for token in ("android", "platform", "controls", "settings", "target", "astc", "texture"):
                    modules[token] += int(token in key)

    target_names = [name for name in names if name.endswith(".target") and
                    ("/Binaries/Android/" in name or "/Build/Android/" in name)]
    receipts["candidates"] = len(target_names)
    for name in target_names:
        doc = descriptor(name)
        if doc.get("Platform") != "Android":
            continue
        receipts["valid"] += 1
        development = doc.get("Configuration") == "Development"
        arch = str(doc.get("Architecture", doc.get("Architectures", "")))
        arm64 = bool(re.search(r"\b(?:arm64|aarch64)\b", arch, re.I))
        receipts["dev"] += int(development)
        receipts["arm64"] += int(arm64)
        receipts["dev_arm64"] += int(development and arm64)
        populated_fields = 0
        for field in ("BuildProducts", "RuntimeDependencies"):
            products = doc.get(field, [])
            if not isinstance(products, list) or not all(isinstance(item, dict) for item in products):
                info["invalid_json"] += 1
                continue
            populated_fields += bool(products)
            for product in products:
                receipts[field + "_paths"] += 1
                receipts[field + "_present"] += int(reference(
                    product.get("Path"), posixpath.dirname(name), "receipts", field + "_kept"))
        receipts["dev_arm64_with_outputs"] += int(development and arm64 and populated_fields == 2)

    core = [name for name in names if "/Intermediate/Build/Android/" in name
            and name.endswith("/Core.precompiled") and "/Development/" in name]
    receipts["core_candidates"] = len(core)
    for name in core:
        outputs = descriptor(name).get("OutputFiles", [])
        if not isinstance(outputs, list) or not outputs:
            info["invalid_json"] += 1
            continue
        receipts["core_outputs"] += len(outputs)
        receipts["core_present"] += sum(reference(
            path, posixpath.dirname(name), "receipts", "core_kept", nonempty=True) for path in outputs)
    return dict(build=info, modules=modules, receipts=receipts), references


def require_android_components(archive, prefix, inspection):
    """Reject an installed ZIP with incomplete Linux to Android build metadata."""
    build = inspection["build"]
    if build["skipped"] or build["invalid_json"]:
        raise Stop("UE build descriptor inspection is incomplete")

    host_paths = (
        "Engine/Binaries/Linux/UnrealEditor",
        "Engine/Binaries/Linux/UnrealEditor-Cmd",
        "Engine/Binaries/Linux/ShaderCompileWorker",
        "Engine/Binaries/Linux/UnrealPak",
        "Engine/Binaries/DotNET/UnrealBuildTool/UnrealBuildTool.dll",
        "Engine/Binaries/DotNET/AutomationTool/AutomationTool.dll",
        "Engine/Build/BatchFiles/RunUAT.sh",
    )
    names = {entry.filename for entry in archive.infolist() if not entry.is_dir() and entry.file_size}
    if any(prefix + path not in names for path in host_paths):
        raise Stop("UE Linux host tools are incomplete")
    if not (build["platform_info"] and build["dev"]
            and build["required_files"] == build["required_present"] > 0):
        raise Stop("UE installed Android platform declarations are incomplete")

    modules = inspection["modules"]
    if (modules["resolved"] != modules["declared"] or not all(modules[name] for name in (
        "editor", "exact_target_platform", "androidtargetplatformcontrols",
        "androidtargetplatformsettings", "textureformatastc",
    ))):
        raise Stop("UE Linux Android target or ASTC modules are incomplete")

    receipts = inspection["receipts"]
    if not (receipts["valid"] == receipts["candidates"] and receipts["dev_arm64_with_outputs"]
            and receipts["BuildProducts_paths"] == receipts["BuildProducts_present"] > 0
            and receipts["RuntimeDependencies_paths"] == receipts["RuntimeDependencies_present"] > 0):
        raise Stop("UE Android Development ARM64 receipts or dependencies are incomplete")
    if not receipts["core_outputs"] == receipts["core_present"] > 0:
        raise Stop("UE Android Development Core precompiled outputs are incomplete")


def dry_run(remote):
    with zipfile.ZipFile(remote) as archive:
        files = [f for f in archive.infolist() if not f.is_dir()]
        prefix = engine_prefix(f.filename for f in files)
        results = basic(remote, files)
        build, references = inspect_build(archive, prefix)
        dependencies = {path for paths in references.values() for path in paths}
        sizes, excluded, excluded_paths = profile(archive, prefix, dependencies)
        for group, key, present_key in (
            ("build", "required_kept", "required_present"),
            ("modules", "kept", "resolved"),
            ("receipts", "BuildProducts_kept", "BuildProducts_present"),
            ("receipts", "RuntimeDependencies_kept", "RuntimeDependencies_present"),
            ("receipts", "core_kept", "core_present"),
        ):
            paths = references.get((group, key), ())
            build[group][key] = sum(path not in excluded_paths for path in paths)
            build[group][present_key] += 0
        results.update(build)
        results.update(profile=sizes, excluded=excluded)
        results["bytes"]["metadata"] = remote.used
        return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="inspect and estimate without extracting (default)")
    parser.parse_args()
    try:
        results = dry_run(Remote(os.environ.pop("UE_DOWNLOAD_URL", "")))
    except Stop as exc:
        print(f"::error::ZIP probe: {exc}")
        return 1
    except Exception:
        print("::error::ZIP probe: transport or archive failure")
        return 1
    for group, values in results.items():
        line = group + " " + " ".join(f"{key}={value}" for key, value in values.items())
        print("::notice::" + line)
        if "GITHUB_STEP_SUMMARY" in os.environ:
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
                print("- " + line, file=summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
