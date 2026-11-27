"""Точный план взаиморасчётов по балансам участников."""

from __future__ import annotations

from collections import deque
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
    size = 1 << len(amounts)
    totals = [0] * size
    scores = bytearray(size)
    for subset in range(1, size):
        lowest = subset & -subset
        totals[subset] = totals[subset ^ lowest] + amounts[lowest.bit_length() - 1]

        # Дописывая последнего участника, получаем ещё один нулевой префикс,
        # если сумма всего подмножества равна нулю.
        best = 0
        candidates = subset
        while candidates:
            bit = candidates & -candidates
            score = scores[subset ^ bit]
            if score > best:
                best = score
            candidates ^= bit
        scores[subset] = best + (totals[subset] == 0)

    remaining = size - 1
    subgroup = []
    while remaining:
        target = scores[remaining] - (totals[remaining] == 0)
        candidates = remaining
        # Младшие биты соответствуют первым именам в порядке сортировки.
        while True:
            bit = candidates & -candidates
            if scores[remaining ^ bit] == target:
                break
            candidates ^= bit

        subgroup.append(bit.bit_length() - 1)
        remaining ^= bit
        if totals[remaining] == 0:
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
