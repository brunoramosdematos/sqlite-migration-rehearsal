"""The exercise accepts committed data from the exact teaching fixture."""
from contextlib import closing
from unittest import TestCase

from bookshop import cart, check_release, migrate_copy, new_shop, prepare, snapshot


class BoundaryTests(TestCase):
    def setUp(self):
        self.db = new_shop()
        self.addCleanup(self.db.close)
        self.plan = prepare(self.db, simulate=True)

    def test_preexisting_index_stops_both_planning_modes(self):
        self.db.execute("CREATE INDEX by_currency ON books(currency)")
        original = snapshot(self.db)
        for flag in (True, False):
            with self.assertRaisesRegex(ValueError, "source schema"):
                prepare(self.db, simulate=flag, validate=not flag)
        self.assertEqual(original, snapshot(self.db))

    def test_index_after_planning_stops_copy(self):
        self.db.execute("CREATE INDEX by_currency ON books(currency)")
        original = snapshot(self.db)
        with self.assertRaisesRegex(ValueError, "source schema"):
            migrate_copy(self.db, self.plan, approved=True)
        self.assertEqual(original, snapshot(self.db))

    def test_unplanned_trigger_stops_planning(self):
        self.db.execute("CREATE TRIGGER audit AFTER UPDATE ON books BEGIN SELECT 1; END")
        with self.assertRaisesRegex(ValueError, "source schema"):
            prepare(self.db, simulate=True)

    def test_unplanned_index_on_copy_stops_review(self):
        with closing(migrate_copy(self.db, self.plan, approved=True)) as copy:
            copy.execute("CREATE INDEX by_currency ON books(currency)")
            with self.assertRaisesRegex(ValueError, "copy schema"):
                check_release(copy, "cents")

    def test_pending_repair_cannot_hide_a_committed_error(self):
        with closing(migrate_copy(self.db, self.plan, approved=True)) as copy:
            with copy:
                copy.execute("UPDATE books SET cents = 1296 WHERE id = 'A'")
            copy.execute("UPDATE books SET cents = 1295 WHERE id = 'A'")
            with self.assertRaisesRegex(ValueError, "pending"):
                check_release(copy, "cents")
            self.assertTrue(copy.in_transaction)
            copy.rollback()
            self.assertFalse(check_release(copy, "cents")["release"])

    def test_review_can_resume_after_commit(self):
        with closing(migrate_copy(self.db, self.plan, approved=True)) as copy:
            with copy:
                copy.execute("UPDATE books SET cents = 1296 WHERE id = 'A'")
            copy.execute("UPDATE books SET cents = 1295 WHERE id = 'A'")
            with self.assertRaisesRegex(ValueError, "pending"):
                check_release(copy, "cents")
            self.assertTrue(copy.in_transaction)
            copy.commit()
            self.assertTrue(check_release(copy, "cents")["release"])

    def test_temporary_table_cannot_hide_a_wrong_source_currency(self):
        with self.db:
            self.db.execute("UPDATE main.books SET currency = 'USD' WHERE id = 'A'")
        self.db.execute(
            "CREATE TEMP TABLE books AS SELECT id, price, 'EUR' AS currency FROM main.books"
        )
        for mode in ("validate", "simulate"):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "temporary"):
                prepare(self.db, **{mode: True})
        self.db.execute("DROP TABLE temp.books")
        with self.assertRaisesRegex(ValueError, "EUR"):
            prepare(self.db, validate=True)

    def test_temporary_view_after_planning_stops_copy(self):
        self.db.execute("CREATE TEMP VIEW books AS SELECT * FROM main.books")
        with self.assertRaisesRegex(ValueError, "temporary"):
            with closing(migrate_copy(self.db, self.plan, approved=True)):
                pass
        self.db.execute("DROP VIEW temp.books")
        self.assertEqual(self.plan, prepare(self.db, simulate=True))

    def test_temporary_repair_cannot_hide_the_moved_cent(self):
        with closing(migrate_copy(self.db, self.plan, approved=True)) as copy:
            copy.execute("CREATE TEMP TABLE books AS SELECT * FROM main.books")
            with copy:
                copy.execute("UPDATE main.books SET cents = CASE id WHEN 'A' THEN 1296 ELSE 4 END")
            with self.assertRaisesRegex(ValueError, "temporary"):
                check_release(copy, "cents")
            copy.execute("DROP TABLE temp.books")
            result = check_release(copy, "cents")
            self.assertEqual(result["cart_eur"], "13.00")
            self.assertFalse(result["release"])

    def test_reader_refuses_a_temporary_price_list(self):
        with closing(migrate_copy(self.db, self.plan, approved=True)) as copy:
            copy.execute("CREATE TEMP VIEW books AS SELECT id, 0 AS cents FROM main.books")
            with self.assertRaisesRegex(ValueError, "temporary"):
                cart(copy, "cents")
            copy.execute("DROP VIEW temp.books")
            self.assertTrue(check_release(copy, "cents")["release"])
