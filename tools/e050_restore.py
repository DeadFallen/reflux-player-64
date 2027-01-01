"""Restore a verified UE ZIP into a private work tree before publication."""
import argparse
from dataclasses import dataclass
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
import zipfile

from e050_disk import DiskBudget, DiskBudgetError, UE_RESERVE
from ue_zip_probe import Stop, engine_prefix, inspect_build, profile, require_android_components

BLOCK = 4096
COPY = 4 * 1024**2
# Historical planning bounds from E-050.2. The streaming reader may use less.
RESTORE_BUFFERS = 1024**3 + 100 * 1024**2


def rounded(value):
    return (value + BLOCK - 1) // BLOCK * BLOCK


@dataclass
class RestorePlan:
    members: list
    directories: list
    prefix: str
    sizes: dict

    @property
    def inodes(self):
        # The private wrapper and install root are created in addition to the tree.
        return len(self.members) + len(self.directories) + 2


def prepare(archive, *, require_android=False):
    prefix = engine_prefix(f.filename for f in archive.infolist() if not f.is_dir())
    if prefix is None:
        raise Stop("Expected a single UE archive root")
    build, references = inspect_build(archive, prefix)
    if not build["build"]["ue584"] or not build["build"]["marker"]:
        raise Stop("Expected an installed UE 5.8.4 archive")
    if require_android:
        require_android_components(archive, prefix, build)
    keep = {path for paths in references.values() for path in paths}
    complete = not (build["build"]["skipped"] or build["build"]["invalid_json"])
    sizes, _, excluded = profile(archive, prefix if complete else None, keep)
    sizes["recognized_root"] = 1
    members = [entry for entry in archive.infolist() if not entry.is_dir() and entry.filename not in excluded]
    if any(not entry.filename.startswith(prefix) for entry in members):
        raise Stop("ZIP contains files outside its UE wrapper")
    members.sort(key=lambda member: member.header_offset)
    directories = {parent for member in members for parent in PurePosixPath(member.filename).parents
                   if parent != PurePosixPath(".")}
    return RestorePlan(members, sorted(directories), prefix, sizes)


def unpack(archive, plan, tree, budget):
    remaining_bytes = plan.sizes["estimate_bytes"]
    remaining_inodes = plan.inodes - 2
    for directory in plan.directories:
        (tree / directory).mkdir()
        remaining_bytes -= BLOCK
        remaining_inodes -= 1
        budget.check(remaining_bytes, remaining_inodes)

    links = []
    for member in plan.members:
        path = tree / member.filename
        mode = member.external_attr >> 16
        if stat.S_ISLNK(mode):
            if member.file_size > BLOCK:
                raise Stop("Oversized ZIP symlink target")
            with archive.open(member) as source:
                target = os.fsdecode(source.read(BLOCK + 1))
            if not target or target.startswith("/") or "\\" in target or "\x00" in target:
                raise Stop("Invalid ZIP symlink target")
            links.append((path, target, rounded(member.file_size)))
            continue
        with archive.open(member) as source, path.open("xb", buffering=0) as out:
            remaining_inodes -= 1
            written = 0
            while chunk := source.read(COPY):
                count = out.write(chunk)
                if count != len(chunk):
                    raise Stop("Short write while restoring UE")
                remaining_bytes -= rounded(written + count) - rounded(written)
                written += count
                budget.check(remaining_bytes, remaining_inodes)
            if written != member.file_size:
                raise Stop("ZIP member size mismatch")
        path.chmod(0o644 | (mode & 0o111))
        budget.check(remaining_bytes, remaining_inodes)

    # No symlink participates in writing files. Reject dangling, cyclic and
    # escaping symlinks while the install tree is still private.
    for path, target, allowance in links:
        path.symlink_to(target)
        remaining_inodes -= 1
        remaining_bytes -= allowance
        budget.check(remaining_bytes, remaining_inodes)
    for path, _, _ in links:
        if not path.resolve(strict=True).is_relative_to((tree / plan.prefix).resolve()):
            raise Stop("ZIP symlink leaves the installation root")


def restore(archive, plan, destination, verify_source, *, reserve_bytes=UE_RESERVE,
            buffers=RESTORE_BUFFERS):
    """Finalize source integrity before placing the verified installation at destination."""
    destination = Path(destination)
    parent = destination.parent.resolve(strict=True)
    destination = parent / destination.name
    lock = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.path.lexists(destination):
            raise Stop("UE destination already exists")
        budget = DiskBudget(parent, reserve_bytes=reserve_bytes + buffers)
        budget.check(plan.sizes["estimate_bytes"] + 2 * BLOCK, plan.inodes)
        with tempfile.TemporaryDirectory(prefix=".e050-restore-", dir=parent) as work:
            tree = Path(work) / "tree"
            tree.mkdir()
            unpack(archive, plan, tree, budget)
            verify_source()
            budget.check()
            if os.path.lexists(destination):
                raise Stop("UE destination appeared during restore")
            (tree / plan.prefix).rename(destination)
        return budget.record()
    finally:
        os.close(lock)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="already available local ZIP")
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--sha256", help="expected full ZIP digest for extraction")
    args = parser.parse_args()
    if args.destination is not None and not re.fullmatch(r"[a-fA-F0-9]{64}", args.sha256 or ""):
        parser.error("--destination requires an expected --sha256")
    try:
        with args.archive.open("rb") as source, zipfile.ZipFile(source) as archive:
            plan = prepare(archive)
            print(json.dumps({**plan.sizes, "inodes": plan.inodes}, sort_keys=True))
            if args.destination is None:
                return

            def check_zip_digest():
                source.seek(0)
                actual = hashlib.file_digest(source, "sha256").hexdigest()
                if not hmac.compare_digest(actual, args.sha256.lower()):
                    raise Stop("ZIP SHA-256 mismatch")

            print(json.dumps(restore(archive, plan, args.destination, check_zip_digest)))
    except (DiskBudgetError, Stop) as exc:
        parser.exit(1, f"{exc}\n")
    except (OSError, RuntimeError, ValueError, zipfile.BadZipFile):
        parser.exit(1, "Restore stopped on invalid ZIP data, missing paths, or I/O failure\n")


if __name__ == "__main__":
    main()
