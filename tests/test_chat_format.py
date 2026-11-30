"""Контракт CLI из docs/specs/chat-format.md."""

import json
import os
import re
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from skinemsya.cli import main
from skinemsya.models import Group
from skinemsya.money import format_rub
from skinemsya.settle import settle
from skinemsya.storage import save_group

ROOT = Path(__file__).resolve().parents[1]
HEADER = "💸 Взаиморасчёты"
EMPTY_CHAT = "💸 Взаиморасчёты\n\n✅ Все в расчёте.\n\nИтого: 0 переводов на 0.00 ₽\n"
KARELIA_TEXT = (
    "Гоша → Аня: 4 000.00 ₽\n"
    "Дима → Боря: 2 000.00 ₽\n"
    "Дима → Вика: 2 000.00 ₽\n"
    "Егор → Аня: 3 000.00 ₽\n"
)
KARELIA_CHAT = f"💸 Взаиморасчёты\n\n{KARELIA_TEXT}\nИтого: 4 перевода на 11 000.00 ₽\n"


def run_settle(path, *options):
    stdout = StringIO()
    stderr = StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            code = main(["--file", str(path), "settle", *options])
        except SystemExit as exc:
            code = exc.code
    return code, stdout.getvalue(), stderr.getvalue()


def successful_output(path, *options):
    code, out, err = run_settle(path, *options)
    assert code == 0, err
    assert err == ""
    return out


@pytest.fixture
def karelia_path(tmp_path):
    path = tmp_path / "karelia.json"
    path.write_bytes((ROOT / "examples" / "karelia.json").read_bytes())
    return path


def test_karelia_chat_example(karelia_path):
    assert successful_output(karelia_path, "--format", "chat") == KARELIA_CHAT


@pytest.mark.parametrize("scenario", ["balanced-expenses", "no-expenses", "no-members"])
def test_empty_chat_example(tmp_path, scenario):
    members = [] if scenario == "no-members" else ["Аня", "Боря"]
    group = Group(name="Поездка", members=members)
    if scenario == "balanced-expenses":
        group.add_expense(payer="Аня", amount=20_000)
        group.add_expense(payer="Боря", amount=20_000)
    path = tmp_path / "group.json"
    save_group(group, path)

    assert successful_output(path, "--format", "chat") == EMPTY_CHAT


@pytest.mark.parametrize(
    ("count", "summary"),
    [
        (1, "1 перевод на 0.01 ₽"),
        (4, "4 перевода на 0.04 ₽"),
        (5, "5 переводов на 0.05 ₽"),
        (11, "11 переводов на 0.11 ₽"),
        (12, "12 переводов на 0.12 ₽"),
        (13, "13 переводов на 0.13 ₽"),
        (14, "14 переводов на 0.14 ₽"),
        (21, "21 перевод на 0.21 ₽"),
        (22, "22 перевода на 0.22 ₽"),
    ],
)
def test_chat_transfer_count_and_declension(tmp_path, count, summary):
    debtors = [f"Участник {index:02d}" for index in range(1, count + 1)]
    group = Group(name="Поездка", members=["Аня", *reversed(debtors)])
    # У каждого должника ровно одна копейка долга перед единственным получателем.
    for debtor in group.members[1:]:
        group.add_expense(payer="Аня", amount=1, participants=[debtor])
    path = tmp_path / "group.json"
    save_group(group, path)

    transfers = "".join(f"{debtor} → Аня: 0.01 ₽\n" for debtor in debtors)
    assert successful_output(path, "--format", "chat") == f"{HEADER}\n\n{transfers}\nИтого: {summary}\n"


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        pytest.param((), KARELIA_TEXT, id="default-text"),
        pytest.param(("--format", "text"), KARELIA_TEXT, id="explicit-text"),
        pytest.param(("--form", "chat"), KARELIA_CHAT, id="abbreviated-flag"),
        pytest.param(("--format", "text", "--format", "chat"), KARELIA_CHAT, id="last-chat"),
        pytest.param(("--format", "chat", "--format", "text"), KARELIA_TEXT, id="last-text"),
    ],
)
def test_settle_format_options(karelia_path, options, expected):
    assert successful_output(karelia_path, *options) == expected


def test_settle_help_lists_formats(karelia_path):
    help_text = successful_output(karelia_path, "--help")

    assert "--format" in help_text
    assert re.search(r"\btext\b", help_text)
    assert re.search(r"\bchat\b", help_text)


@pytest.mark.parametrize(
    ("options", "diagnostic"),
    [
        pytest.param(("--format",), "expected one argument", id="missing-value"),
        pytest.param(("--format", "json"), "invalid choice", id="invalid-value"),
    ],
)
def test_settle_rejects_bad_format(karelia_path, options, diagnostic):
    code, out, err = run_settle(karelia_path, *options)

    assert code == 2
    assert out == ""
    assert "--format" in err
    assert diagnostic in err


def test_chat_escapes_names_and_keeps_one_line_per_transfer(tmp_path):
    sender = "Боря\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029мл."
    recipient = "Аня\\n\\мл."
    group = Group(name="Поездка", members=[sender, recipient])
    group.add_expense(payer=recipient, amount=1, participants=[sender])
    path = tmp_path / "group.json"
    save_group(group, path)

    transfer = r"Боря\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029мл. → Аня\\n\\мл.: 0.01 ₽"
    assert successful_output(path, "--format", "text") == f"{transfer}\n"
    assert successful_output(path, "--format", "chat") == (
        f"{HEADER}\n\n{transfer}\n\nИтого: 1 перевод на 0.01 ₽\n"
    )


@pytest.mark.parametrize("scenario", ["missing-file", "invalid-json", "unbalanced"])
def test_formats_inherit_settle_errors(tmp_path, scenario):
    path = tmp_path / "group.json"
    if scenario == "invalid-json":
        path.write_text("{", encoding="utf-8")
    elif scenario == "unbalanced":
        # Повтор участника в JSON приводит к расчётной сумме балансов в одну копейку.
        data = {
            "name": "Поездка",
            "members": ["Аня", "Боря"],
            "expenses": [{"id": 1, "payer": "Аня", "amount": 2, "participants": ["Боря", "Боря"]}],
        }
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    code, out, err = run_settle(path)
    assert (code, out) == (2, "")
    assert err.startswith("Ошибка:")
    if scenario == "missing-file":
        assert "skinemsya init" in err
    elif scenario == "unbalanced":
        assert err == "Ошибка: Сумма балансов группы должна быть равна нулю\n"

    assert run_settle(path, "--format", "text") == (2, "", err)
    assert run_settle(path, "--format", "chat") == (2, "", err)


def test_redirected_chat_stdout_preserves_unicode_and_platform_newlines(karelia_path):
    env = {**os.environ, "PYTHONIOENCODING": "ascii", "PYTHONPATH": str(ROOT / "src")}
    result = subprocess.run(
        [sys.executable, "-B", "-m", "skinemsya", "--file", str(karelia_path), "settle", "--format", "chat"],
        env=env,
        capture_output=True,
        check=False,
        timeout=10,
    )

    assert result.returncode == 0, result.stderr.decode("ascii", errors="replace")
    assert result.stderr == b""
    assert result.stdout == KARELIA_CHAT.replace("\n", os.linesep).encode("utf-8")


@st.composite
def zero_sum_balances(draw):
    amounts = draw(st.lists(st.integers(-6, 6) | st.integers(-10**18, 10**18), max_size=6))
    return [*amounts, -sum(amounts)]


@pytest.fixture(scope="module")
def generated_group_path(tmp_path_factory):
    return tmp_path_factory.mktemp("chat-format") / "group.json"


@settings(database=None)
@given(balances=zero_sum_balances())
@example(balances=[])
@example(balances=[1, -1, 6, -6, 0])
@example(balances=[10**18 + 1, -10**18 - 1])
def test_chat_preserves_text_order_exact_total_and_group_file(generated_group_path, balances):
    members = [f"Участник {index}" for index in range(len(balances))]
    group = Group(name="Поездка", members=members)
    # Оплата за одного человека переносит всю сумму между ним и плательщиком.
    for member, balance in zip(members[1:], balances[1:], strict=True):
        if balance > 0:
            group.add_expense(payer=member, amount=balance, participants=[members[0]])
        elif balance < 0:
            group.add_expense(payer=members[0], amount=-balance, participants=[member])

    path = generated_group_path
    save_group(group, path)
    original = b"\n" + path.read_bytes()
    path.write_bytes(original)
    original_mtime = path.stat().st_mtime_ns

    text_output = successful_output(path, "--format", "text")
    assert path.read_bytes() == original
    assert path.stat().st_mtime_ns == original_mtime

    chat_output = successful_output(path, "--format", "chat")
    assert path.read_bytes() == original
    assert path.stat().st_mtime_ns == original_mtime

    transfers = settle(group)
    if not transfers:
        assert text_output == "Все в расчёте.\n"
        assert chat_output == EMPTY_CHAT
        return

    lines = chat_output.split("\n")
    assert lines[:2] == [HEADER, ""]
    assert lines[-3] == lines[-1] == ""
    transfer_lines = lines[2:-3]
    assert transfer_lines == text_output.splitlines()
    assert len(transfer_lines) == len(transfers)
    total = format_rub(sum(transfer.amount for transfer in transfers))
    assert re.fullmatch(rf"Итого: {len(transfer_lines)} перевод(?:а|ов)? на {re.escape(total)}", lines[-2])
