import pytest

from rater_kappa import cohen_kappa, compare, main


def test_kappa_known_values():
    assert cohen_kappa(["a", "b"] * 5, ["a", "b"] * 5) == 1.0
    # textbook example: 20 yes/yes, 5 yes/no, 10 no/yes, 15 no/no -> kappa 0.4
    a = ["y"] * 25 + ["n"] * 25
    b = ["y"] * 20 + ["n"] * 5 + ["y"] * 10 + ["n"] * 15
    assert cohen_kappa(a, b) == pytest.approx(0.4)
    assert cohen_kappa([], []) is None


def test_compare_skips_empty_and_rejects_unknown():
    r1 = {"E1": "system_error", "E2": "benign", "E3": "ambiguous"}
    r2 = {"E1": "system_error", "E2": "system_error", "E3": ""}
    r = compare(r1, r2)
    assert r["n"] == 2 and r["skipped"] == ["E3"]
    assert r["disagreements"] == [("E2", "benign", "system_error")]
    with pytest.raises(ValueError):
        compare({"E1": "error"}, {"E1": "benign"})


def test_main_reads_csv(tmp_path, capsys):
    (tmp_path / "a.csv").write_text("id,verdict\nE1,system_error\nE2,benign\n")
    (tmp_path / "b.csv").write_text("id,scene,verdict,comment\nE1,s,System_Error ,\nE2,s,benign,\n")
    assert main([str(tmp_path / "a.csv"), str(tmp_path / "b.csv")]) == 0
    assert "kappa, 4 categories: 1.000" in capsys.readouterr().out
