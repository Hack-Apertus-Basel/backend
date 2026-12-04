import pytest

from invoice_triage.eval.folds import assign_folds, split


def _labels(n_pay=168, n_not=232):
    labels = {f"doc-p{i:03d}": "pay" for i in range(n_pay)}
    labels |= {f"doc-n{i:03d}": "not_pay" for i in range(n_not)}
    return labels


def test_every_invoice_gets_exactly_one_fold():
    labels = _labels()
    folds = assign_folds(labels)
    assert set(folds) == set(labels)
    assert set(folds.values()) == {0, 1, 2, 3, 4}


def test_deterministic_for_same_seed_and_different_for_another():
    labels = _labels()
    assert assign_folds(labels, seed=0) == assign_folds(labels, seed=0)
    assert assign_folds(labels, seed=0) != assign_folds(labels, seed=1)


def test_independent_of_dict_order():
    labels = _labels()
    reversed_labels = dict(reversed(list(labels.items())))
    assert assign_folds(labels) == assign_folds(reversed_labels)


def test_sizes_differ_by_at_most_one_and_labels_are_balanced():
    labels = _labels()
    folds = assign_folds(labels)
    sizes = [sum(1 for f in folds.values() if f == k) for k in range(5)]
    assert max(sizes) - min(sizes) <= 1
    for label in ("pay", "not_pay"):
        per_fold = [
            sum(1 for i, f in folds.items() if f == k and labels[i] == label) for k in range(5)
        ]
        assert max(per_fold) - min(per_fold) <= 1


def test_split_has_no_overlap_and_covers_everything():
    folds = assign_folds(_labels())
    learn, score = split(folds, held_out=2)
    assert not set(learn) & set(score)
    assert len(learn) + len(score) == len(folds)


def test_bad_arguments():
    with pytest.raises(ValueError):
        assign_folds(_labels(), k=1)
    with pytest.raises(ValueError):
        assign_folds({"a": "pay"}, k=5)
    with pytest.raises(ValueError):
        split({"a": 0, "b": 1}, held_out=7)
