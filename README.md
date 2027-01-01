# Can a €13.00 cart hide a pricing error?

A bookshop is converting prices from text to integer cents. Book A costs €12.95 and book B costs €0.05. In two of three trials, the cart shows the right total for a customer buying both books. Would you approve both copies? Think about someone buying just book A.

## Run the exercise

From the lab directory, run both commands. The exercise works offline with Python’s standard library. The local Windows check used Python 3.14.6 and SQLite 3.50.4.

```sh
python -B demo.py
python -B -m unittest -v
```

Expect two holds and one acceptance. All 32 tests should pass. A correct rejection counts as a passing test.

## Which copy would you accept?

**Wrong reader · HOLD**

The database stores 1295 + 5 cents. The application reads them as euros and shows €1,300.00. Checking the rows alone would miss this error.

**Moved cent · HOLD**

The database stores 1296 + 4 cents. The cart still shows €13.00. Someone buying book A alone would pay one cent too much.

**Control · ACCEPT**

The stored prices match the originals at 1295 + 5 cents. The application reads the amounts as cents and shows €13.00.

**Accept the copy only if both checks pass.** Compare each stored price with the cents you calculated by hand, then check the total shown by the application.

## What could make the check misleading?

If a temporary table shares the name of the books table, a query can read temporary prices instead of the saved ones. The lab stops if it finds temporary objects. It also requires the exact table definitions in this exercise. An extra index on the source stops the rebuild. An open transaction on the copy stops the review until you commit or roll back the changes.

## Inspect the evidence

[The migration](bookshop.py) validates the source and simulates a plan without editing it. Applying the plan requires explicit approval in code. [The demo](demo.py) gives that approval for each disposable copy and checks that the original stays intact. A stale plan blocks the copy.

[Migration tests](test_migration.py) cover the plan and the reader. [Control tests](test_controls.py) check the three decisions, missing books and incorrect currencies. [Boundary tests](test_boundaries.py) cover indexes, triggers, pending changes and temporary objects.

[GitHub Actions](.github/workflows/ci.yml) runs the exercise on Linux and Windows. A passing run confirms that the lab produced the expected decisions. Only the disposable copy can be accepted. The workflow never deploys it.

This independent, AI-assisted exercise uses synthetic data in an in-memory SQLite database. It makes no payments and leaves production rollback and concurrent writes untested.

[MIT License](LICENSE) · © 2027 Bruno Ramos de Matos
