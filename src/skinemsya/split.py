"""Как делится одна трата между участниками."""

from __future__ import annotations

from collections.abc import Sequence


def split_equally(amount: int, participants: Sequence[str]) -> dict[str, int]:
    """Делит сумму (в копейках) поровну между участниками.

    Возвращает словарь «участник -> его доля в копейках».
    Остаток распределяется по одной копейке первым участникам в порядке списка
    (см. docs/specs/equal-split.md).
    """
    if not participants:
        raise ValueError("Нельзя разделить трату на ноль участников")
    share, remainder = divmod(amount, len(participants))
    return {person: share + (index < remainder) for index, person in enumerate(participants)}
