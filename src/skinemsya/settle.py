"""Точный план переводов по итоговым балансам группы."""

from collections import deque
from dataclasses import dataclass
from string import ascii_lowercase

from .balance import compute_balances
from .models import DomainError, Group

_ORDERED_LETTERS = "абвгдеёжзийклмнопрстуфхцчшщъыьэюя" + ascii_lowercase
_LETTER_RANKS = {
    variant: rank
    for rank, letter in enumerate(_ORDERED_LETTERS)
    for variant in (letter, letter.upper())
}


class UnbalancedGroupError(DomainError):
    """Сумма балансов группы отлична от нуля."""


@dataclass(frozen=True)
class Transfer:
    sender: str
    recipient: str
    amount: int


def _name_key(name: str) -> tuple[tuple[int, ...], str]:
    ranks = tuple(_LETTER_RANKS.get(char, len(_ORDERED_LETTERS) + ord(char)) for char in name)
    return ranks, name


def _zero_sum_components(amounts: list[int]) -> list[list[int]]:
    """Возвращает разбиение на максимальное число подгрупп с нулевой суммой."""
    size = 1 << len(amounts)
    sums = [0] * size
    scores = [0] * size
    for mask in range(1, size):
        first = mask & -mask
        sums[mask] = sums[mask ^ first] + amounts[first.bit_length() - 1]

        # score — максимум нулевых префиксов в порядке участников этого подмножества.
        # Удаляем последнего участника из каждого возможного порядка.
        remaining = mask
        best = 0
        while remaining:
            member = remaining & -remaining
            best = max(best, scores[mask ^ member])
            remaining ^= member
        scores[mask] = best + (sums[mask] == 0)

    groups = []
    component = []
    mask = size - 1
    while mask:
        target = scores[mask] - (sums[mask] == 0)
        remaining = mask
        while remaining:
            member = remaining & -remaining
            previous = mask ^ member
            if scores[previous] == target:
                break
            remaining ^= member

        component.append(member.bit_length() - 1)
        mask = previous
        if sums[mask] == 0:
            groups.append(sorted(component))
            component = []
    return groups


def _component_transfers(balances: list[tuple[str, int]]) -> list[Transfer]:
    debtors = deque((name, -amount) for name, amount in balances if amount < 0)
    creditors = deque((name, amount) for name, amount in balances if amount > 0)
    transfers = []
    while debtors and creditors:
        sender, debt = debtors.popleft()
        recipient, credit = creditors.popleft()
        amount = min(debt, credit)
        transfers.append(Transfer(sender, recipient, amount))
        if debt > amount:
            debtors.appendleft((sender, debt - amount))
        if credit > amount:
            creditors.appendleft((recipient, credit - amount))
    return transfers


def settle(group: Group) -> list[Transfer]:
    """Закрывает балансы группы минимальным числом переводов в копейках."""
    balances = compute_balances(group)
    if sum(balances.values()) != 0:
        raise UnbalancedGroupError("Сумма балансов группы должна быть равна нулю")

    members = sorted((name for name, amount in balances.items() if amount), key=_name_key)
    amounts = [balances[name] for name in members]
    # Каждый связный компонент любого плана имеет нулевую сумму. Максимальное
    # число таких компонент минимизирует число рёбер, даже если разрешены посредники.
    transfers = []
    for component in _zero_sum_components(amounts):
        transfers.extend(_component_transfers([(members[index], amounts[index]) for index in component]))
    return sorted(transfers, key=lambda transfer: (_name_key(transfer.sender), _name_key(transfer.recipient)))
