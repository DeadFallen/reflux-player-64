"""Remote ZIP64 directory inventory. Never print server strings or member names."""
import http.client
import os
import re
import sys
import urllib.parse
import zipfile

LIMIT = 100 * 1024**2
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
                if self.etag and self.etag != tag:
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
    size = sum(f.file_size for f in files)
    blocks = sum((f.file_size + 4095) // 4096 * 4096 for f in files)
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


def main():
    try:
        results = inventory(Remote(os.environ.pop("UE_DOWNLOAD_URL", "")))
    except Stop as exc:
        print(f"::error::ZIP probe: {exc}")
        return 1
    except Exception:
        print("::error::ZIP probe: transport or ZIP parsing failed")
        return 1
    for group, values in results.items():
        line = group + " " + " ".join(f"{k}={v}" for k, v in values.items())
        print("::notice::" + line)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
            print("- " + line, file=summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
