"""Compile the actual new policy header without vendor SDKs or a printer."""
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

PATCH = Path(__file__).resolve().parents[1] / "patches/06-storage.patch"
HEADER = "elegoo/extras/ai_camera/module/offload/storage_policy.h"
SOURCE = r'''
#include "storage_policy.h"
#include <cassert>
#include <string>
using namespace znp::storage;
int main(int argc, char** argv) {
    assert(argc == 2);
    const std::string mode(argv[1]);
    const long double total = 1000 * MiB;
    if (mode == "watermarks") {
        assert(!NeedsCleanup({total, 201 * MiB, true}, false));
        assert(NeedsCleanup({total, 200 * MiB, true}, false));
        assert(NeedsCleanup({total, 250 * MiB, true}, true));
        assert(!ReachedLow({total, 299 * MiB, true}));
        assert(ReachedLow({total, 300 * MiB, true}));
    } else if (mode == "reserve") {
        assert(Reserve({128 * MiB, 100 * MiB, true}) == 64 * MiB);
        assert(Reserve({total, 500 * MiB, true}) == 100 * MiB);
        assert(Reserve({10000 * MiB, 9000 * MiB, true}) == 256 * MiB);
        assert(CanWrite(Space{total, 116 * MiB, true}, 16 * MiB));
        assert(!CanWrite(Space{total, 115 * MiB, true}, 16 * MiB));
        assert(!CanWrite(Space{10000 * MiB, 1000 * MiB, true}, 1));
    } else if (mode == "full") {
        assert(!CanWrite(Space{total, 0, true}, 1));
        assert(!CanWrite(Space{total, 999 * MiB, false}, 1));
        assert(NeedsCleanup({total, 999 * MiB, false}, false));
        assert(!ReachedLow({total, 999 * MiB, false}));
        assert(!CanWrite(Space{total, 10 * MiB, true}, UINT64_MAX));
        assert(!CanWrite(Space{0, 0, true}, 0));
        assert(!CanWrite(Space{total, total + 1, true}, 0));
    } else if (mode == "statvfs") {
        Space space {};
        assert(ReadSpace(".", space));
        assert(space.total > 0 && space.free >= 0);
        assert(!CanWrite("./missing-cc2-test-directory", 1));
    } else return 2;
}
'''


class StoragePolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.directory = Path(tmp.name)
        text = PATCH.read_text()
        section = text.split(f"+++ b/{HEADER}\n", 1)[1].split("\ndiff --git ", 1)[0]
        header = "\n".join(line[1:] for line in section.splitlines() if line.startswith("+")) + "\n"
        (cls.directory / "storage_policy.h").write_text(header)
        (cls.directory / "policy.cpp").write_text(SOURCE)
        cls.binary = cls.directory / "policy"
        subprocess.run(shlex.split(os.environ.get("CXX", "c++")) +
                       ["-std=c++11", "-Wall", "-Wextra", "-Werror", "policy.cpp", "-o", "policy"],
                       cwd=cls.directory, check=True, timeout=60)

    def check(self, mode):
        subprocess.run([self.binary, mode], cwd=self.directory, check=True, timeout=10)

    def test_watermarks_and_hysteresis(self):
        self.check("watermarks")

    def test_projected_reserve(self):
        self.check("reserve")

    def test_full_disk_and_inodes(self):
        self.check("full")

    def test_real_statvfs_and_missing_path(self):
        self.check("statvfs")
