"""Форматирование плана взаиморасчётов."""

from .money import format_rub
from .settle import Transfer

_SETTLE_NAME_ESCAPES = str.maketrans(
    {
        "\\": r"\\",
        "\n": r"\n",
        "\r": r"\r",
        "\v": r"\v",
        "\f": r"\f",
        "\x1c": r"\x1c",
        "\x1d": r"\x1d",
        "\x1e": r"\x1e",
        "\x85": r"\x85",
        "\u2028": r"\u2028",
        "\u2029": r"\u2029",
    }
)


def _transfer_word(count: int) -> str:
    if 11 <= count % 100 <= 14:
        return "переводов"
    last_digit = count % 10
    if last_digit == 1:
        return "перевод"
    if 2 <= last_digit <= 4:
        return "перевода"
    return "переводов"


def format_settlement(transfers: list[Transfer], *, chat: bool) -> str:
    lines = []
    for transfer in transfers:
        sender = transfer.sender.translate(_SETTLE_NAME_ESCAPES)
        recipient = transfer.recipient.translate(_SETTLE_NAME_ESCAPES)
        lines.append(f"{sender} → {recipient}: {format_rub(transfer.amount)}")

    body = "\n".join(lines) if lines else "Все в расчёте."
    if not chat:
        return body
    if not lines:
        body = f"✅ {body}"

    count = len(transfers)
    total = sum(transfer.amount for transfer in transfers)
    summary = f"Итого: {count} {_transfer_word(count)} на {format_rub(total)}"
    return f"💸 Взаиморасчёты\n\n{body}\n\n{summary}"
