from contextlib import closing
from dataclasses import replace
import unittest

from bookshop import check_release, migrate_copy, new_shop, prepare, snapshot


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.db = new_shop()
        self.addCleanup(self.db.close)

    def state(self):
        return snapshot(self.db), self.db.total_changes

    def test_validate_only(self):
        original = self.state()
        self.assertIsNone(prepare(self.db, validate=True))
        self.assertEqual(self.state(), original)

    def test_exclusive_modes(self):
        original = self.state()
        for flag in (True, False):
            with self.assertRaisesRegex(ValueError, "exactly one"):
                prepare(self.db, simulate=flag, validate=flag)
            self.assertEqual(self.state(), original)

    def test_missing_currency(self):
        with self.db:
            self.db.execute("UPDATE books SET currency=NULL WHERE id='B'")
        original = self.state()
        for flag in (True, False):
            with self.assertRaisesRegex(ValueError, "EUR"):
                prepare(self.db, simulate=flag, validate=not flag)
            self.assertEqual(self.state(), original)

    def test_duplicate_id(self):
        with self.db:
            self.db.execute("UPDATE books SET id='A'")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            prepare(self.db, simulate=True)

    def test_invalid_decimal(self):
        with self.db:
            self.db.execute("UPDATE books SET price='12.9' WHERE id='A'")
        with self.assertRaisesRegex(ValueError, "two-decimal"):
            prepare(self.db, simulate=True)

    def test_dry_runs_match(self):
        original = self.state()
        first = prepare(self.db, simulate=True)
        second = prepare(self.db, simulate=True)
        self.assertEqual(first, second)
        self.assertEqual(first.records, (("A", 1295, "EUR"), ("B", 5, "EUR")))
        self.assertEqual(self.state(), original)

    def test_requires_approval(self):
        plan = prepare(self.db, simulate=True)
        with self.assertRaisesRegex(ValueError, "approve"):
            migrate_copy(self.db, plan)

    def test_stale_plan(self):
        plan = prepare(self.db, simulate=True)
        with self.db:
            self.db.execute("UPDATE books SET price='13.95' WHERE id='A'")
        changed = self.state()
        with self.assertRaisesRegex(ValueError, "stale"):
            migrate_copy(self.db, plan, approved=True)
        self.assertEqual(self.state(), changed)
        revised = prepare(self.db, simulate=True)
        self.assertEqual(revised.records[0][1], 1395)

    def test_changed_plan(self):
        plan = prepare(self.db, simulate=True)
        with self.assertRaisesRegex(ValueError, "changed"):
            migrate_copy(self.db, replace(plan, records=()), approved=True)

    def run_reader(self, reader):
        original = self.state()
        plan = prepare(self.db, simulate=True)
        with closing(migrate_copy(self.db, plan, approved=True)) as copy:
            result = check_release(copy, reader)
            self.assertTrue(result["records_ok"])
            migrated = snapshot(copy)
            with self.assertRaisesRegex(ValueError, "version 1"):
                migrate_copy(copy, plan, approved=True)
            self.assertEqual(snapshot(copy), migrated)
        self.assertEqual(self.state(), original)
        return result

    def test_wrong_reader_blocks(self):
        result = self.run_reader("euros")
        self.assertEqual(result["cart_eur"], "1300.00")
        self.assertFalse(result["release"])

    def test_correct_reader_passes(self):
        result = self.run_reader("cents")
        self.assertEqual(result["cart_eur"], "13.00")
        self.assertTrue(result["release"])

    def test_matching_total_can_hide_wrong_prices(self):
        plan = prepare(self.db, simulate=True)
        with closing(migrate_copy(self.db, plan, approved=True)) as copy:
            with copy:
                copy.execute("UPDATE books SET cents = CASE id WHEN 'A' THEN 1296 ELSE 4 END")
            result = check_release(copy, "cents")
        self.assertEqual(result["cart_eur"], "13.00")
        self.assertFalse(result["records_ok"])
        self.assertFalse(result["release"])
