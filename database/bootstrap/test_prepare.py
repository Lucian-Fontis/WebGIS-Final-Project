"""Run from the project root with python3 -m unittest database.bootstrap.test_prepare."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from database.bootstrap.prepare import password, unpack


class PrepareTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "team").mkdir()
        self.dump = self.root / "team/webgis_db.dump"
        self.raster = self.root / "processed/lulc/test.tif"
        self.manifest = self.root / "test.sha256"
        self.manifest.write_text(
            f"{sha256(b'dump').hexdigest()}  team/webgis_db.dump\n"
            f"{sha256(b'cog').hexdigest()}  processed/lulc/test.tif\n"
        )

    def archive(self, raster=b"cog"):
        with ZipFile(self.root / "team/test.zip", "w") as archive:
            archive.writestr("data/team/webgis_db.dump", b"dump")
            archive.writestr("data/processed/lulc/test.tif", raster)
            archive.writestr("data/extra", b"unlisted")

    def test_only_manifest_files_are_extracted(self):
        self.archive()
        unpack(self.root, self.manifest)
        self.assertEqual(self.dump.read_bytes(), b"dump")
        self.assertEqual(self.raster.read_bytes(), b"cog")
        self.assertFalse((self.root / "extra").exists())

    def test_wrong_raster_leaves_no_partial_snapshot(self):
        self.archive(b"other version")
        with self.assertRaisesRegex(SystemExit, "Wrong version"):
            unpack(self.root, self.manifest)
        self.assertFalse(self.dump.exists())
        self.assertFalse(self.raster.exists())

    def test_existing_files_are_preserved(self):
        self.dump.write_bytes(b"local")
        self.archive()
        unpack(self.root, self.manifest)
        self.assertEqual(self.dump.read_bytes(), b"local")
        self.assertEqual(self.raster.read_bytes(), b"cog")

    def test_multiple_archives_fail_before_extraction(self):
        self.archive()
        (self.root / "team/another.zip").touch()
        with self.assertRaisesRegex(SystemExit, "exactly one"):
            unpack(self.root, self.manifest)
        self.assertFalse(self.dump.exists())

    @patch.dict("os.environ", {}, clear=True)
    def test_generated_password_is_stable_and_cannot_be_replaced(self):
        secret = self.root / "password"
        password("POSTGRES_PASSWORD", secret)
        original = secret.read_text()
        self.assertTrue(original)
        password("POSTGRES_PASSWORD", secret)
        with patch.dict("os.environ", POSTGRES_PASSWORD="changed"):
            with self.assertRaisesRegex(SystemExit, "conflicts"):
                password("POSTGRES_PASSWORD", secret)
        self.assertEqual(secret.read_text(), original)
