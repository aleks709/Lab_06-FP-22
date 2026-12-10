"""Замикання (closures) для ЛР6, варіант 1: моніторинг обчислювальних функцій."""

from __future__ import annotations

from collections.abc import Callable


def make_counter(start: int = 0) -> Callable[[], int]:
    """Лічильник: value — вільна змінна, змінюється через nonlocal."""
    value = start

    def inc() -> int:
        nonlocal value
        value += 1
        return value

    return inc


def make_logger(prefix: str, sink: Callable[[str], None] = print) -> Callable[[str], None]:
    """Логер із префіксом; куди писати (sink) — залежність, яку можна підмінити в тестах."""

    def log(msg: str) -> None:
        sink(f"[{prefix}] {msg}")

    return log


def make_recorder() -> tuple[Callable[[str], None], Callable[[], tuple[str, ...]]]:
    """Пара замикань над спільним станом: write додає запис, history повертає копію.

    Зручно як logger для декораторів у тестах і в app.py — без print у ядрі.
    """
    records: list[str] = []

    def write(msg: str) -> None:
        records.append(msg)

    def history() -> tuple[str, ...]:
        return tuple(records)

    return write, history


def make_stats() -> tuple[Callable[[str, float], None], Callable[[], dict[str, tuple[int, float]]]]:
    """Збір статистики викликів: add(name, seconds) і report() -> {name: (calls, total_s)}."""
    stats: dict[str, tuple[int, float]] = {}

    def add(name: str, seconds: float) -> None:
        calls, total = stats.get(name, (0, 0.0))
        stats[name] = (calls + 1, total + seconds)

    def report() -> dict[str, tuple[int, float]]:
        return dict(stats)

    return add, report
