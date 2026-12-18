import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import cpu_profile


class CpuProfileTests(unittest.TestCase):
    def test_validate_preserves_earlier_beta_settings(self):
        stored = {"boost": False, "smt": True, "cores": 16}
        self.assertEqual(cpu_profile.validate(stored), stored)
        self.assertIsNone(cpu_profile.validate({"boost": 1}))

    @unittest.skipUnless(os.name == "posix", "uses Linux advisory file locking")
    def test_migration_claims_same_boot_record_for_ogui(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        journal = directory / "cpu.json"
        boot = directory / "boot-id"
        boot.write_text("test-boot")
        journal.write_text(json.dumps({"boot": "test-boot", "baseline": {"boost": False}}))
        with patch.object(cpu_profile, "BOOT_ID", boot):
            pending, boost = cpu_profile.take_legacy_recovery(journal)
            self.assertIs(boost, False)
            self.assertFalse(journal.exists())
            self.assertTrue(pending.exists())
            self.assertEqual(cpu_profile.take_legacy_recovery(journal), (pending, False))
            boot.write_text("new-boot")
            self.assertEqual(cpu_profile.take_legacy_recovery(journal), (pending, None))
            self.assertFalse(pending.exists())
