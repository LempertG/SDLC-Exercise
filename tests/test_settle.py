"""Сценарии и инварианты из docs/specs/settle-up.md."""

from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from skinemsya.balance import compute_balances
from skinemsya.cli import main
from skinemsya.models import Group
from skinemsya.storage import save_group

NAMES = ("Аня", "Боря", "Вика", "Гоша", "Дима", "Егор", "Ёж")
# Выбор наибольшего должника и получателя даёт пять переводов, минимум — четыре.
GREEDY_COUNTEREXAMPLE = dict(zip(NAMES, (6, 5, -5, -4, -2, 1, -1), strict=True))


def test_pizza_for_three_with_remainder(tmp_path, monkeypatch, capsys):
    group = Group(name="Пицца", members=["Аня", "Боря", "Вика"])
    group.add_expense(payer="Аня", amount=1000_00)
    monkeypatch.chdir(tmp_path)
    path = tmp_path / ".skinemsya.json"
    save_group(group, path)
    before = path.read_bytes()

    assert main(["settle"]) == 0

    captured = capsys.readouterr()
    assert captured.out == "Боря → Аня: 333.33 ₽\nВика → Аня: 333.33 ₽\n"
    assert captured.err == ""
    assert path.read_bytes() == before


def test_karelia_uses_four_transfers(tmp_path, capsys):
    example_path = Path(__file__).resolve().parents[1] / "examples" / "karelia.json"
    path = tmp_path / "karelia.json"
    before = example_path.read_bytes()
    path.write_bytes(before)

    assert main(["--file", str(path), "settle"]) == 0

    captured = capsys.readouterr()
    assert captured.out == (
        "Гоша → Аня: 4 000.00 ₽\n"
        "Дима → Боря: 2 000.00 ₽\n"
        "Дима → Вика: 2 000.00 ₽\n"
        "Егор → Аня: 3 000.00 ₽\n"
    )
    assert captured.err == ""
    assert path.read_bytes() == before


@pytest.fixture
def balanced_group():
    group = Group(name="Уже в расчёте", members=["Аня", "Боря"])
    group.add_expense(payer="Аня", amount=200_00)
    group.add_expense(payer="Боря", amount=200_00)
    return group


def test_balanced_expenses_return_empty_plan(balanced_group):
    from skinemsya.settle import settle

    assert settle(balanced_group) == []


def test_balanced_expenses_cli_message(balanced_group, tmp_path, capsys):
    path = tmp_path / "group.json"
    save_group(balanced_group, path)

    assert main(["--file", str(path), "settle"]) == 0

    captured = capsys.readouterr()
    assert captured.out == "Все в расчёте.\n"
    assert captured.err == ""


def test_same_balances_with_different_expense_histories():
    from skinemsya.settle import settle

    first = Group(name="Общий расход", members=["Аня", "Боря", "Вика"])
    first.add_expense(payer="Аня", amount=300_00)
    second = Group(name="Отдельные расходы", members=["Вика", "Боря", "Аня"])
    second.add_expense(payer="Аня", amount=100_00, participants=["Боря"])
    second.add_expense(payer="Аня", amount=100_00, participants=["Вика"])

    balances = {"Аня": 200_00, "Боря": -100_00, "Вика": -100_00}
    assert compute_balances(first) == compute_balances(second) == balances
    expected = [("Боря", "Аня", 100_00), ("Вика", "Аня", 100_00)]
    assert transfer_details(settle(first)) == transfer_details(settle(second)) == expected


def transfer_details(plan):
    return [(transfer.sender, transfer.recipient, transfer.amount) for transfer in plan]


@st.composite
def balance_maps(draw):
    size = draw(st.integers(min_value=0, max_value=len(NAMES)))
    if size == 0:
        return {}
    amounts = draw(st.lists(st.integers(-6, 6), min_size=size - 1, max_size=size - 1))
    return dict(zip(NAMES[:size], [*amounts, -sum(amounts)], strict=True))


def group_for_balances(balances):
    group = Group(name="Взаиморасчёты", members=list(balances))
    if not balances:
        return group

    # Расход за одного участника переносит всю сумму его доли плательщику.
    anchor, *others = group.members
    for member in others:
        amount = balances[member]
        if amount > 0:
            group.add_expense(payer=member, amount=amount, participants=[anchor])
        elif amount < 0:
            group.add_expense(payer=anchor, amount=-amount, participants=[member])
    return group


def partitions(values):
    """Перебирает все разбиения участников, в том числе с равными балансами."""
    if not values:
        yield ()
        return

    first, *rest = values
    for blocks in partitions(rest):
        yield ((first,), *blocks)
        for index, block in enumerate(blocks):
            yield (*blocks[:index], (first, *block), *blocks[index + 1 :])


def minimum_transfer_count(balances):
    """Учитывает все разбиения на группы, внутри которых можно закрыть долги."""
    assert len(balances) <= 7
    active = [amount for amount in balances.values() if amount]
    # Связная подгруппа из k человек требует k − 1 переводов или больше.
    # Для самого мелкого разбиения этот предел достижим в каждой подгруппе.
    return min(
        sum(len(block) - 1 for block in blocks)
        for blocks in partitions(active)
        if all(sum(block) == 0 for block in blocks)
    )


@pytest.mark.parametrize(
    ("balances", "expected"),
    [({}, 0), ({"Аня": 66_666, "Боря": -33_333, "Вика": -33_333}, 2), (GREEDY_COUNTEREXAMPLE, 4)],
)
def test_oracle_known_minimums(balances, expected):
    assert minimum_transfer_count(balances) == expected


@given(balances=balance_maps())
def test_transfers_have_distinct_group_members_and_positive_integer_amounts(balances):
    from skinemsya.settle import settle

    for transfer in settle(group_for_balances(balances)):
        assert transfer.sender in balances
        assert transfer.recipient in balances
        assert transfer.sender != transfer.recipient
        assert type(transfer.amount) is int
        assert transfer.amount > 0


@given(balances=balance_maps())
@example(balances={"Аня": 1, "Боря": -1, "Вика": 0})
def test_transfers_clear_every_balance(balances):
    from skinemsya.settle import settle

    residuals = balances.copy()
    for transfer in settle(group_for_balances(balances)):
        residuals[transfer.sender] += transfer.amount
        residuals[transfer.recipient] -= transfer.amount
    assert residuals == dict.fromkeys(balances, 0)


@given(balances=balance_maps())
@example(balances=GREEDY_COUNTEREXAMPLE)
def test_transfer_count_matches_exhaustive_oracle(balances):
    from skinemsya.settle import settle

    assert len(settle(group_for_balances(balances))) == minimum_transfer_count(balances)


@given(balances=balance_maps())
@example(balances={"Аня": 1, "Боря": 1, "Вика": -1, "Гоша": -1})
def test_same_balance_map_gives_same_ordered_plan(balances):
    from skinemsya.settle import settle

    original = group_for_balances(balances)
    reordered = group_for_balances(dict(reversed(balances.items())))
    if reordered.members:
        member = reordered.members[0]
        reordered.add_expense(payer=member, amount=1, participants=[member])

    expected = transfer_details(settle(original))
    assert transfer_details(settle(original)) == expected
    assert transfer_details(settle(reordered)) == expected


@given(balances=balance_maps())
def test_transfers_go_directly_from_original_debtors_to_creditors(balances):
    from skinemsya.settle import settle

    for transfer in settle(group_for_balances(balances)):
        assert balances[transfer.sender] < 0 < balances[transfer.recipient]
