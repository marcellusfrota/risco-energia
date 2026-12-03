from risco_energia_ce.profiling.schema_diff import TypeChange, diff_schemas


def test_diff_schemas_lists_added_removed_and_type_changes() -> None:
    old = [("A", "VARCHAR"), ("B", "BIGINT"), ("C", "VARCHAR"), ("sigagente", "VARCHAR")]
    new = [("B", "VARCHAR"), ("A", "VARCHAR"), ("D", "DATE"), ("SigAgente", "VARCHAR")]
    diff = diff_schemas(old, new)

    assert diff.only_old == ["C", "sigagente"]
    assert diff.only_new == ["D", "SigAgente"]
    assert diff.common == ["A", "B"]
    assert diff.type_changes == [TypeChange("B", "BIGINT", "VARCHAR")]
    assert diff.case_only_renames == [("sigagente", "SigAgente")]
    assert diff.order_changed is True


def test_diff_schemas_identical() -> None:
    cols = [("A", "VARCHAR"), ("B", "BIGINT")]
    diff = diff_schemas(cols, cols)
    assert diff.only_old == diff.only_new == []
    assert diff.type_changes == []
    assert diff.order_changed is False
