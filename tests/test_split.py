import pytest

from skinemsya.split import split_equally


def test_split_between_two():
    assert split_equally(100_00, ["Аня", "Боря"]) == {"Аня": 50_00, "Боря": 50_00}


def test_split_single_participant_pays_all():
    assert split_equally(777_77, ["Аня"]) == {"Аня": 777_77}


def test_split_requires_participants():
    with pytest.raises(ValueError):
        split_equally(100, [])


@pytest.mark.parametrize(
    ("amount", "participants", "expected"),
    [
        (1000_00, ["Аня", "Боря", "Вика"], {"Аня": 33334, "Боря": 33333, "Вика": 33333}),
        (2, ["Аня", "Боря", "Вика"], {"Аня": 1, "Боря": 1, "Вика": 0}),
        (1, ["Вика", "Боря", "Аня"], {"Вика": 1, "Боря": 0, "Аня": 0}),
    ],
)
def test_remainder_goes_to_first_participants(amount, participants, expected):
    assert split_equally(amount, participants) == expected


@pytest.mark.parametrize("participant_count", range(1, 7))
def test_split_preserves_amount_and_differs_by_at_most_one_kopeck(participant_count):
    participants = [f"Участник {i}" for i in range(participant_count)]
    for amount in range(101):
        shares = split_equally(amount, participants)
        assert set(shares) == set(participants)
        assert sum(shares.values()) == amount
        assert max(shares.values()) - min(shares.values()) <= 1
