"""Observe three rehearsal decisions, using an independent source for each."""

from contextlib import closing

from bookshop import check_release, migrate_copy, new_shop, prepare, snapshot


def rehearse(reader, *, move_cent=False):
    with closing(new_shop()) as source:
        original = snapshot(source), source.total_changes
        prepare(source, validate=True)
        plan = prepare(source, simulate=True)
        with closing(migrate_copy(source, plan, approved=True)) as candidate:
            if move_cent:
                with candidate:
                    candidate.execute("UPDATE books SET cents = cents + 1 WHERE id = 'A'")
                    candidate.execute("UPDATE books SET cents = cents - 1 WHERE id = 'B'")
            decision = check_release(candidate, reader)
        if (snapshot(source), source.total_changes) != original:
            raise RuntimeError("The rehearsal changed the source.")
        return decision


def main():
    cases = (
        ("Wrong reader", "euros", False),
        ("Moved cent", "cents", True),
        ("Control", "cents", False),
    )
    print("Scenario      A+B (cents)   Rows  Cart (EUR)  Copy")
    for title, reader, move_cent in cases:
        result = rehearse(reader, move_cent=move_cent)
        records = "+".join(str(row[1]) for row in result["records"])
        status = "PASS" if result["records_ok"] else "FAIL"
        decision = "ACCEPT" if result["release"] else "HOLD"
        print(f"{title:14}{records:14}{status}  {result['cart_eur']:>10}  {decision}")
    print("All three source fixtures stayed intact.")


if __name__ == "__main__":
    main()
