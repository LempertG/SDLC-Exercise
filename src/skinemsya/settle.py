"""Точный план взаиморасчётов по балансам участников."""

from __future__ import annotations

from collections import Counter, deque
from collections.abc import Iterator
from dataclasses import dataclass
from string import ascii_lowercase

from .balance import compute_balances
from .models import DomainError, Group

_ALPHABET = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя" + ascii_lowercase
_LETTER_ORDER = {
    character: index
    for index, letter in enumerate(_ALPHABET)
    for character in (letter, letter.upper())
}


@dataclass(frozen=True, slots=True)
class Transfer:
    sender: str
    recipient: str
    amount: int


class UnbalancedGroupError(DomainError):
    """Сумма рассчитанных балансов группы отличается от нуля."""


def _name_key(name: str) -> tuple[tuple[int, ...], str]:
    return tuple(_LETTER_ORDER.get(character, len(_ALPHABET) + ord(character)) for character in name), name


def _zero_sum_groups(amounts: list[int]) -> Iterator[list[int]]:
    """Возвращает подгруппы как списки индексов в порядке восстановления."""
    creditors = sum(amount > 0 for amount in amounts)
    if min(creditors, len(amounts) - creditors) == 1:
        # Каждой нулевой подгруппе нужен участник с балансом каждого знака.
        yield list(range(len(amounts)))
        return

    # Подмножества с одинаковыми наборами балансов имеют одинаковую оценку.
    # Кодируем состояние числом, где каждый разряд хранит кратность баланса.
    digits_by_amount = {}
    size = 1
    for amount, limit in Counter(amounts).items():
        base = limit + 1
        digits_by_amount[amount] = (size, base)
        size *= base

    scores: dict[int, int] = {}
    for state in range(1, size):
        digits = state
        total = 0
        best = 0
        for amount, (step, base) in digits_by_amount.items():
            digits, count = divmod(digits, base)
            if count:
                total += count * amount
                score = scores.get(state - step, 0)
                if score > best:
                    best = score
            if not digits:
                break
        # Нулевая сумма добавляет один нулевой префикс к лучшему предшественнику.
        score = best + (total == 0)
        if score:
            scores[state] = score

    state = size - 1
    total = 0
    remaining = dict(enumerate(amounts))
    subgroup = []
    while remaining:
        target = scores.get(state, 0) - (total == 0)
        # Обход индексов сохраняет порядок имён при равных оценках.
        for index in remaining:
            amount = remaining[index]
            step, _ = digits_by_amount[amount]
            predecessor = state - step
            if scores.get(predecessor, 0) == target:
                break

        del remaining[index]
        subgroup.append(index)
        state = predecessor
        total -= amount
        if total == 0:
            yield subgroup
            subgroup = []


def _direct_transfers(members: list[str], balances: dict[str, int]) -> Iterator[Transfer]:
    debtors = deque((name, -balances[name]) for name in members if balances[name] < 0)
    creditors = deque((name, balances[name]) for name in members if balances[name] > 0)
    while debtors and creditors:
        sender, debt = debtors.popleft()
        recipient, credit = creditors.popleft()
        amount = min(debt, credit)
        yield Transfer(sender, recipient, amount)

        if amount < debt:
            debtors.appendleft((sender, debt - amount))
        if amount < credit:
            creditors.appendleft((recipient, credit - amount))


def settle(group: Group) -> list[Transfer]:
    """Находит минимальный набор прямых переводов в целых копейках."""
    balances = compute_balances(group)
    if sum(balances.values()) != 0:
        raise UnbalancedGroupError("Сумма балансов группы должна быть равна нулю")

    names = sorted((name for name, amount in balances.items() if amount), key=_name_key)
    if not names:
        return []

    name_order = {name: index for index, name in enumerate(names)}
    transfers = []
    for subgroup in _zero_sum_groups([balances[name] for name in names]):
        members = [names[index] for index in sorted(subgroup)]
        transfers.extend(_direct_transfers(members, balances))
    transfers.sort(key=lambda transfer: (name_order[transfer.sender], name_order[transfer.recipient]))
    return transfers
