import os
import tempfile
import unittest
from pathlib import Path

import layers


class LayersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name, "home")
        self.product = Path(self.tmp.name, "product")
        for d in (self.home, self.product):
            (d / "asistentes").mkdir(parents=True)

    def test_the_owners_file_wins_over_the_product_default(self):
        (self.product / "asistentes/a.md").write_text("product")
        (self.home / "asistentes/a.md").write_text("owner")
        found = layers.find("asistentes/a.md", self.home, self.product)
        self.assertEqual(found.read_text(), "owner")

    def test_the_product_default_is_used_when_the_owner_has_none(self):
        (self.product / "asistentes/a.md").write_text("product")
        self.assertEqual(layers.find("asistentes/a.md", self.home, self.product).read_text(), "product")

    def test_a_missing_file_is_none_and_paths_cannot_escape(self):
        (self.product / "secret.txt").write_text("x")
        self.assertIsNone(layers.find("asistentes/zz.md", self.home, self.product))
        self.assertIsNone(layers.find("../product/secret.txt", self.home, self.product))
        self.assertIsNone(layers.find(str(self.product / "secret.txt"), self.home, self.product))

    def test_a_symlink_is_not_followed(self):
        (self.product / "target.md").write_text("x")
        (self.home / "asistentes/a.md").symlink_to(self.product / "target.md")
        self.assertIsNone(layers.find("asistentes/a.md", self.home, Path(self.tmp.name, "empty")))

    def test_without_the_variable_home_is_the_product(self):
        old = os.environ.pop("AICONSOLE_HOME", None)
        self.addCleanup(lambda: old is not None and os.environ.__setitem__("AICONSOLE_HOME", old))
        self.assertEqual(layers.home(), layers.PRODUCT)
        self.assertFalse(layers.split())

    def test_with_the_variable_home_is_split_from_the_product(self):
        old = os.environ.get("AICONSOLE_HOME")
        os.environ["AICONSOLE_HOME"] = str(self.home)
        self.addCleanup(lambda: os.environ.__setitem__("AICONSOLE_HOME", old) if old else os.environ.pop("AICONSOLE_HOME", None))
        self.assertEqual(layers.home(), self.home.resolve())
        self.assertTrue(layers.split())


if __name__ == "__main__":
    unittest.main()
