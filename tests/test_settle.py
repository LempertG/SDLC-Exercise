from collections import Counter
from copy import deepcopy
from functools import cache
from pathlib import Path

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from skinemsya.balance import compute_balances
from skinemsya.cli import main
from skinemsya.models import DomainError, Expense, Group
from skinemsya.settle import Transfer, UnbalancedGroupError, settle
from skinemsya.storage import load_group, save_group


def assert_settled(balances: dict[str, int], plan: list[Transfer]) -> None:
    net = Counter(dict.fromkeys(balances, 0))
    for transfer in plan:
        assert transfer.sender in balances
        assert transfer.recipient in balances
        assert transfer.sender != transfer.recipient
        assert type(transfer.amount) is int and transfer.amount > 0
        net[transfer.sender] -= transfer.amount
        net[transfer.recipient] += transfer.amount
    assert dict(net) == balances


def group_from_balances(balances: dict[str, int]) -> Group:
    group = Group("Тест", list(balances))
    hub = next(iter(balances), None)
    if hub is None:
        return group
    for member, balance in balances.items():
        if member != hub and balance > 0:
            group.add_expense(member, balance, [hub])
        elif member != hub and balance < 0:
            group.add_expense(hub, -balance, [member])
    return group


@cache
def brute_force_minimum(debts: tuple[int, ...], credits: tuple[int, ...]) -> int:
    """Перебирает размеры реальных переводов, по одной копейке за шаг перебора."""
    if not debts:
        return 0
    debt, *others = debts
    best = sum(debts)  # Всегда можно закрыть долги переводами по копейке.
    for index, credit in enumerate(credits):
        for amount in range(1, min(debt, credit) + 1):
            remaining_debts = tuple(value for value in (debt - amount, *others) if value)
            remaining_credits = tuple(
                value for value in (*credits[:index], credit - amount, *credits[index + 1:]) if value
            )
            best = min(best, 1 + brute_force_minimum(remaining_debts, remaining_credits))
    return best


def test_pizza_with_remainder():
    group = Group("Пицца", ["Аня", "Боря", "Вика"])
    group.add_expense("Аня", 100_000)
    plan = settle(group)
    assert len(plan) == 2
    assert_settled({"Аня": 66_666, "Боря": -33_333, "Вика": -33_333}, plan)


def test_karelia():
    group = load_group(Path(__file__).resolve().parents[1] / "examples" / "karelia.json")
    plan = settle(group)
    assert len(plan) == 4
    assert_settled(
        {"Аня": 700_000, "Боря": 200_000, "Вика": 200_000, "Гоша": -400_000,
         "Дима": -400_000, "Егор": -300_000},
        plan,
    )


def test_balanced_groups_have_no_transfers():
    assert settle(Group("Пусто")) == []
    group = Group("Поровну", ["Аня", "Боря"])
    assert settle(group) == []
    group.add_expense("Аня", 20_000)
    group.add_expense("Боря", 20_000)
    assert settle(group) == []


def test_same_plan_for_different_expenses_and_member_order():
    first = Group("Первая", ["Аня", "Боря", "Вика"])
    first.add_expense("Аня", 30_000)
    second = Group("Вторая", ["Вика", "Боря", "Аня"])
    second.add_expense("Аня", 10_000, ["Боря"])
    second.add_expense("Аня", 10_000, ["Вика"])
    assert len(settle(first)) == 2
    assert settle(first) == settle(second)


def test_largest_balance_greedy_can_miss_minimum():
    balances = {"А": -8, "Б": -7, "В": -5, "Г": 10, "Д": 8, "Е": 2}
    plan = settle(group_from_balances(balances))
    assert len(plan) == 4
    assert_settled(balances, plan)


@pytest.mark.parametrize("sign", [-1, 1])
def test_sorting_senders_and_recipients(sign):
    ordered = ["Анна", "Аннабель", "Боря10", "Боря2", "Егор", "Ёж", "Женя", "Anna", "anna", "Boris", "1", "É"]
    hub = "Саша"
    balances = {name: sign for name in reversed(ordered)}
    balances[hub] = -sign * len(ordered)
    plan = settle(group_from_balances(balances))
    assert_settled(balances, plan)
    assert [transfer.sender if sign < 0 else transfer.recipient for transfer in plan] == ordered


@settings(max_examples=100, derandomize=True)
@given(st.lists(st.integers(-6, 6), max_size=6))
def test_small_balances_match_independent_oracle(values):
    last = -sum(values)
    assume(-6 <= last <= 6)
    values = [*values, last]
    balances = {str(index): value for index, value in enumerate(values)}
    group = group_from_balances(balances)
    before = deepcopy(group)
    plan = settle(group)
    assert_settled(balances, plan)
    assert group == before
    group.members.reverse()
    group.expenses.reverse()
    assert settle(group) == plan
    debts = tuple(-value for value in values if value < 0)
    credits = tuple(value for value in values if value > 0)
    assert len(plan) == brute_force_minimum(debts, credits)


def unbalanced_group() -> Group:
    return Group("Некорректная", ["Аня", "Боря"], [Expense(1, "Аня", 2, ("Боря", "Боря"))])


def test_unbalanced_group_error():
    group = unbalanced_group()
    assert sum(compute_balances(group).values()) == 1
    assert issubclass(UnbalancedGroupError, DomainError)
    with pytest.raises(UnbalancedGroupError, match="^Сумма балансов группы должна быть равна нулю$"):
        settle(group)


def test_cli_settle_one_kopeck_and_preserve_json(tmp_path, capsys):
    path = tmp_path / "group.json"
    save_group(group_from_balances({"Аня": 1, "Боря": -1}), path)
    before = path.read_bytes()
    assert main(["--file", str(path), "settle"]) == 0
    assert capsys.readouterr() == ("Боря → Аня: 0.01 ₽\n", "")
    assert path.read_bytes() == before


def test_cli_settle_uses_default_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    save_group(Group("Пусто"))
    assert main(["settle"]) == 0
    assert capsys.readouterr() == ("Все в расчёте.\n", "")


def test_cli_escapes_name_line_breaks(monkeypatch, capsys):
    recipient = "Аня\r\nА."
    sender = "Боря\\B\u2028Б."
    group = group_from_balances({recipient: 1, sender: -1})
    monkeypatch.setattr("skinemsya.cli.load_group", lambda path: group)

    assert settle(group) == [Transfer(sender, recipient, 1)]
    assert main(["settle"]) == 0
    assert capsys.readouterr() == (r"Боря\\B\u2028Б. → Аня\r\nА.: 0.01 ₽" + "\n", "")


@pytest.mark.parametrize("file_type", ["missing", "invalid-json", "unbalanced"])
def test_cli_settle_errors(tmp_path, capsys, file_type):
    path = tmp_path / "group.json"
    if file_type == "invalid-json":
        path.write_text("{", encoding="utf-8")
    elif file_type == "unbalanced":
        save_group(unbalanced_group(), path)

    assert main(["--file", str(path), "settle"]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("Ошибка: ")
    if file_type == "missing":
        assert "skinemsya init" in err
    elif file_type == "unbalanced":
        assert err == "Ошибка: Сумма балансов группы должна быть равна нулю\n"
