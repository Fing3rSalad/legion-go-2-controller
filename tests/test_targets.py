from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from backend import targets


class CompositeDetectionTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(targets.composite_name.cache_clear)
        self.product = Path(self.enterContext(TemporaryDirectory())) / "product_name"
        self.enterContext(patch.object(targets, "PRODUCT_NAME", self.product))
        self.go1 = f"{targets.ROOT}/CompositeDevice0"
        self.go2 = f"{targets.ROOT}/CompositeDevice1"
        self.bus = Mock()
        self.bus.string_reply.return_value = '<node><node name="CompositeDevice0"/><node name="CompositeDevice1"/></node>'
        names = {self.go1: "Lenovo Legion Go", self.go2: "Lenovo Legion Go 2"}
        self.bus.string_property.side_effect = lambda path, *_: names[path]

    def test_selects_go1_composite_only_on_original_legion_go(self):
        self.product.write_text("83E1\n")
        self.assertEqual(targets.composite(self.bus), self.go1)

    def test_keeps_go2_selection_on_both_go2_models_and_unknown_hardware(self):
        for model in ("83N0", "83N1", "unknown"):
            with self.subTest(model=model):
                targets.composite_name.cache_clear()
                self.product.write_text(model + "\n")
                self.assertEqual(targets.composite(self.bus), self.go2)
