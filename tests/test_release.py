"""Recover the published ZIP hashes from the unpacked source trees without network access."""
import hashlib
import io
from pathlib import Path
import unittest
from zipfile import ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]


class PublishedPackages(unittest.TestCase):
    def test_release_bytes(self):
        packages = [
            ("solver", (2026, 1, 1), "72f208aefa0189bc07dca059f73c692285741d33fe15bf50c1fe318cafe0b4d0"),
            ("attribution", (2026, 12, 23), "29f474c8b807fe09e4b8a92b8e93c157f1f8a694d2dd4c813a89aeb7452e36b4"),
        ]
        for directory, date, expected in packages:
            with self.subTest(directory=directory):
                folder = ROOT / directory
                members = {p.relative_to(folder).as_posix():p for p in folder.rglob("*")
                           if p.is_file() and "__pycache__" not in p.relative_to(folder).parts}
                archive = io.BytesIO()
                with ZipFile(archive, "w") as result:
                    for name in sorted(members):
                        entry = ZipInfo(name, date_time=(*date, 0, 0, 0))
                        entry.create_system = 3
                        entry.external_attr = 0o100644 << 16
                        result.writestr(entry, members[name].read_bytes())
                self.assertEqual(hashlib.sha256(archive.getvalue()).hexdigest(), expected)
