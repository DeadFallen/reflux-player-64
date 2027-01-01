"""Disk admission and minimum-space accounting for Linux build phases."""
import os
from pathlib import Path

GIB = 1024**3
UE_RESERVE = 5 * GIB


class DiskBudgetError(RuntimeError):
    pass


class DiskBudget:
    def __init__(self, path, *, reserve_bytes, reserve_inodes=0):
        self.path = Path(path)
        self.reserve_bytes = reserve_bytes
        self.reserve_inodes = reserve_inodes
        self.initial_bytes, self.initial_inodes = self.available()
        self.min_bytes, self.min_inodes = self.initial_bytes, self.initial_inodes

    def available(self):
        info = os.statvfs(self.path)
        if info.f_files == 0:
            raise DiskBudgetError("Filesystem does not report inode capacity")
        return info.f_bavail * info.f_frsize, info.f_favail

    def check(self, remaining_bytes=0, remaining_inodes=0):
        free, inodes = self.available()
        self.min_bytes = min(free, self.min_bytes)
        self.min_inodes = min(inodes, self.min_inodes)
        if free < remaining_bytes + self.reserve_bytes:
            raise DiskBudgetError("Insufficient free blocks for the remaining work and reserve")
        if inodes < remaining_inodes + self.reserve_inodes:
            raise DiskBudgetError("Insufficient free inodes for the remaining work and reserve")

    def record(self):
        return {"min_free_bytes": self.min_bytes, "min_free_inodes": self.min_inodes,
                "observed_growth_bytes": self.initial_bytes - self.min_bytes,
                "observed_growth_inodes": self.initial_inodes - self.min_inodes}
