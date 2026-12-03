from risco_energia_ce.profiling.bdgd import code_overlap


def test_code_overlap_counts_distinct_codes_exactly() -> None:
    overlap = code_overlap(
        ["ACA01C1", "ACA01C1", "ACA01C2", "ZZZ01C9"],
        ["ACA01C1", "ACA01C2", "ACP01C1", "aca01c3"],
    )
    assert overlap.interruption_codes == 3
    assert overlap.bdgd_codes == 4
    assert overlap.in_both == 2
    assert overlap.only_interruptions == ["ZZZ01C9"]
    assert overlap.only_bdgd == 2
