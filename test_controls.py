"""Additional rehearsal checks for incomplete inputs and misleading totals."""

from contextlib import closing
from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from bookshop import check_release, migrate_copy, new_shop, prepare, snapshot
from demo import main


class ControlTests(TestCase):
    def setUp(self):
        self.db = new_shop()
        self.addCleanup(self.db.close)
        self.plan = prepare(self.db, simulate=True)

    def test_explicit_choices(self):
        for value in (1, "true", None):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "one mode"):
                    prepare(self.db, simulate=value)
                with self.assertRaisesRegex(ValueError, "approve"):
                    migrate_copy(self.db, self.plan, approved=value)

    def test_pending_changes(self):
        self.db.execute("UPDATE books SET price='12.96' WHERE id='A'")
        with self.assertRaisesRegex(ValueError, "pending"):
            migrate_copy(self.db, self.plan, approved=True)
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        self.assertEqual(self.plan, prepare(self.db, simulate=True))

    def test_schema_drift(self):
        with self.db:
            self.db.execute("ALTER TABLE books ADD COLUMN tax TEXT")
        state = snapshot(self.db)
        with self.assertRaisesRegex(ValueError, "columns"):
            migrate_copy(self.db, self.plan, approved=True)
        self.assertEqual(snapshot(self.db), state)

    def test_fractional_cent_refused(self):
        with self.db:
            self.db.execute("UPDATE books SET price='12.955' WHERE id='A'")
        with self.assertRaisesRegex(ValueError, "two-decimal"):
            prepare(self.db, simulate=True)

    def test_missing_book_blocks_cart(self):
        result = self.change_candidate("DELETE FROM books WHERE id='A'")
        self.assertIsNone(result["cart_eur"])

    def test_extra_book_blocks_despite_total(self):
        result = self.change_candidate("INSERT INTO books VALUES ('C', 200, 'EUR')")
        self.assertEqual(result["cart_eur"], "13.00")

    def test_wrong_currency_blocks_despite_total(self):
        result = self.change_candidate("UPDATE books SET currency='USD' WHERE id='B'")
        self.assertEqual(result["cart_eur"], "13.00")

    def test_wrong_schema_version_blocks_despite_total(self):
        result = self.change_candidate("PRAGMA user_version=1")
        self.assertEqual(result["cart_eur"], "13.00")

    def test_invalid_units_block_cart(self):
        result = self.change_candidate("UPDATE books SET cents = 5.5 WHERE id='B'")
        self.assertIsNone(result["cart_eur"])

    def change_candidate(self, sql):
        state = snapshot(self.db)
        with closing(migrate_copy(self.db, self.plan, approved=True)) as candidate:
            with candidate:
                candidate.execute(sql)
            result = check_release(candidate, "cents")
        self.assertEqual(snapshot(self.db), state)
        self.assertFalse(result["records_ok"])
        self.assertFalse(result["release"])
        return result

    def test_demo_decisions(self):
        with patch("sys.stdout", new_callable=StringIO) as output:
            main()
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 5)
        self.assertEqual(
            [" ".join(row.split()) for row in lines[1:4]],
            [
                "Wrong reader 1295+5 PASS 1300.00 HOLD",
                "Moved cent 1296+4 FAIL 13.00 HOLD",
                "Control 1295+5 PASS 13.00 ACCEPT",
            ],
        )
        self.assertEqual(lines[-1], "All three source fixtures stayed intact.")
