"""Wine #59891 audit: parsers with fixtures, then read-only checks of the installed Wine."""

import gzip
import hashlib
import importlib.util
import re
import shutil
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "installer/scripts/audit-wine.py"
SPEC = importlib.util.spec_from_file_location("audit_wine", SCRIPT)
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="sdeck audit ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def release(self, text):
        path = self.root / "os-release"
        path.write_text(text)
        return path

    def test_package_family(self):
        cases = {
            "ID=fedora\nVERSION_ID=44\n": "rpm",
            'ID=nobara\nID_LIKE="rhel centos fedora"\n': "rpm",
            "ID=cachyos\nID_LIKE=arch\n": "pacman",
            "ID=arch\n": "pacman",
            "ID='endeavouros'\nID_LIKE='arch'\n": "pacman",
            "ID=ubuntu\nID_LIKE=debian\n": "unknown",
            "ID=archlike\n": "unknown",
        }
        for text, family in cases.items():
            with self.subTest(text=text):
                self.assertEqual(audit.package_family(self.release(text)), family)
        self.assertEqual(audit.package_family(self.root / "missing"), "unknown")

    def test_parse_mtree_keeps_file_digests_only(self):
        data = gzip.compress(
            b"#mtree\n/set type=file uid=0 gid=0 mode=644\n"
            b"./.PKGINFO time=1 size=10 md5digest=aa sha256digest=11\n"
            b"./usr/lib/wine type=dir mode=755\n"
            b"./usr/lib/wine/x86_64-windows/user32.dll time=1 size=2 sha256digest=abc\n"
            b"./usr/share/doc/with\\040space time=1 sha256digest=def\n"
            b"./usr/bin/wine-link type=link link=wine\n"
        )
        digests = audit.parse_mtree(gzip.decompress(data))
        self.assertEqual(
            digests,
            {
                "/.PKGINFO": "11",
                "/usr/lib/wine/x86_64-windows/user32.dll": "abc",
                "/usr/share/doc/with space": "def",
            },
        )

    def package(self, digest=None, link=False):
        paths = []
        digests = {}
        for name in audit.MODULES:
            path = self.root / "lib/wine/x86_64-windows" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if link and name == "hidclass.sys":
                path.symlink_to(self.root / "lib/wine/x86_64-windows/user32.dll")
            else:
                path.write_bytes(name.encode())
            paths.append(str(path))
            digests[str(path)] = digest or hashlib.sha256(name.encode()).hexdigest()
        return {"manager": "pacman", "package": "wine 0", "paths": paths, "digests": digests}

    def test_installed_modules_require_package_digests(self):
        modules = audit.installed_modules(self.package())
        self.assertEqual(sorted(modules), sorted(audit.MODULES))
        with self.assertRaisesRegex(audit.AuditError, "differs from its installed pacman digest"):
            audit.installed_modules(self.package(digest="0" * 64))

    def test_installed_modules_refuse_symlinks(self):
        with self.assertRaisesRegex(audit.AuditError, "Unexpected Wine module file"):
            audit.installed_modules(self.package(link=True))

    def test_non_pe_input_fails_explicitly(self):
        with self.assertRaises(audit.AuditError):
            audit.PeImage(b"MZ" + b"\0" * 62)


def system_modules():
    family = audit.package_family()
    if family not in ("rpm", "pacman") or not shutil.which("objdump"):
        return None
    try:
        package = audit.rpm_package() if family == "rpm" else audit.pacman_package()
        return audit.installed_modules(package)
    except Exception:
        return None


MODULES = system_modules()


@unittest.skipUnless(MODULES, "no audited Wine package installed on this host")
class InstalledWineTests(unittest.TestCase):
    """Read-only: packaged modules are copied to a temporary directory before mutation."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="sdeck audit ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def copies(self, **changes):
        result = {}
        for name, (_, data) in MODULES.items():
            data = changes.get(name.replace(".", "_"), lambda value: value)(data)
            path = self.root / name
            path.write_bytes(data)
            result[name] = (path, data)
        return result

    def test_installed_wine_passes_all_checks(self):
        located = audit.verify(self.copies(), self.root)
        self.assertEqual(len(located), 4)
        self.assertTrue((self.root / "hidclass.sys-xfer_completion.txt").read_text())

    def test_missing_debug_name_is_not_a_pass(self):
        def rename(data):
            return data.replace(b"xfer_completion\0", b"xfer_complet1on\0")

        modules = self.copies(hidclass_sys=rename)
        if (
            b"<xfer_completion>:"
            in audit.objdump(modules["hidclass.sys"][0], "--disassemble=xfer_completion").encode()
        ):
            self.skipTest("hidclass keeps a symbol table on this host")
        with self.assertRaisesRegex(audit.AuditError, "xfer_completion"):
            audit.verify(modules, self.root)

    def test_changed_report_length_store_fails(self):
        path, data = MODULES["hidclass.sys"]
        _, text = audit.locate(path, data, "xfer_completion")
        lines = audit.instructions(text)
        for index, line in enumerate(lines[:-1]):
            if re.search(r"mov\s+%r\w+,0x38\(", line):
                start = int(line.split(":")[0], 16)
                end = int(lines[index + 1].split(":")[0], 16)
                break
        else:
            self.fail("report length store not found")
        image = audit.PeImage(data)
        offset = image.offset(end - image.base) - 1
        if data[offset] != 0x38 or end - start > 8:
            self.skipTest("unexpected instruction encoding on this host")
        patched = data[:offset] + b"\x40" + data[offset + 1 :]
        with self.assertRaisesRegex(audit.AuditError, "full HID report length"):
            audit.verify(self.copies(hidclass_sys=lambda _: patched), self.root)

    def test_missing_winebus_class_ids_fail(self):
        needle = r"USB\Class_%02x&SubClass_%02x&Prot_%02x".encode("utf-16le")

        def strip(data):
            return data.replace(needle, b"\0" * len(needle))

        with self.assertRaisesRegex(audit.AuditError, "Winebus"):
            audit.verify(self.copies(winebus_sys=strip), self.root)


if __name__ == "__main__":
    unittest.main()
