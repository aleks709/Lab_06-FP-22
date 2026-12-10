"""Тести ЛР6: замикання, @timed, @count_calls, @cached(ttl), @retries, моніторинг.

Жодних реальних sleep: clock, time_fn, sleep і logger підмінюються.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from app import build_monitored
from closures import make_counter, make_logger, make_recorder, make_stats
from decorators import cached, count_calls, make_key, retries, timed


def fake_clock(*ticks: float) -> Callable[[], float]:
    it = iter(ticks)
    return lambda: next(it)


class FakeTime:
    """Керований «годинник» для TTL."""

    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


# ---------- замикання ----------


def test_make_counter_keeps_state() -> None:
    c1, c2 = make_counter(10), make_counter()
    assert (c1(), c1(), c2()) == (11, 12, 1)  # стан у кожного замикання свій


def test_make_logger_and_recorder() -> None:
    write, history = make_recorder()
    info = make_logger("INFO", sink=write)
    info("ready")
    assert history() == ("[INFO] ready",)
    snapshot = history()
    info("again")
    assert snapshot == ("[INFO] ready",)  # history повертає копію


def test_make_stats() -> None:
    add, report = make_stats()
    add("f", 0.5)
    add("f", 0.25)
    assert report() == {"f": (2, 0.75)}


# ---------- @timed ----------


def test_timed_uses_clock_and_logger() -> None:
    write, history = make_recorder()

    @timed("work", unit="ms", logger=write, clock=fake_clock(0.0, 0.012345))
    def work(x: int) -> int:
        return x * x

    assert work(5) == 25
    assert history() == ("[timed] work took 12.345 ms",)


def test_timed_logs_even_on_exception() -> None:
    write, history = make_recorder()

    @timed(unit="s", logger=write, clock=fake_clock(1.0, 3.5))
    def boom() -> None:
        raise RuntimeError("x")

    with pytest.raises(RuntimeError):
        boom()
    assert history() == ("[timed] boom took 2.500 s",)


def test_timed_on_time_callback_and_units() -> None:
    add, report = make_stats()

    @timed(unit="us", logger=lambda _: None, clock=fake_clock(0.0, 0.000002), on_time=add)
    def f() -> int:
        return 1

    f()
    assert report()["f"][0] == 1


# ---------- метадані ----------


def test_wraps_preserves_metadata() -> None:
    def square(x: int) -> int:
        """Квадрат числа."""
        return x * x

    decorated: list[Any] = [
        timed(logger=lambda _: None)(square),
        count_calls(square),
        cached()(square),
        retries()(square),
    ]
    for d in decorated:
        assert d.__name__ == "square"
        assert d.__doc__ == "Квадрат числа."
        assert d.__wrapped__ is square


# ---------- @count_calls ----------


def test_count_calls_counts_recursive_calls() -> None:
    @count_calls
    def fib(n: int) -> int:
        return n if n < 2 else fib(n - 1) + fib(n - 2)

    assert fib(10) == 55
    assert fib.calls() == 177
    fib.reset_calls()
    assert fib.calls() == 0


# ---------- @cached ----------


def test_cached_ttl_and_invalidate() -> None:
    t = FakeTime()
    hit = make_counter()

    @cached(ttl=1.0, time_fn=t)
    def f(x: int) -> int:
        hit()
        return x * 2

    assert f(10) == 20 and f(10) == 20
    assert f.cache_info() == (1, 1, 1)

    t.now += 2.0  # TTL минув
    assert f(10) == 20
    assert hit() - 1 == 2  # обчислено вдруге

    f(11)
    removed = f.cache_invalidate(lambda a, kw: a == (10,))
    assert removed == 1
    assert f.cache_info().size == 1  # лишився лише f(11)


def test_cached_ttl_boundary() -> None:
    t = FakeTime(0.0)
    calls = make_counter()

    @cached(ttl=5.0, time_fn=t)
    def f() -> int:
        return calls()

    assert f() == 1
    t.now = 4.999
    assert f() == 1  # ще живий
    t.now = 5.0
    assert f() == 2  # рівно на межі — протух


def test_cached_without_ttl_and_clear() -> None:
    calls = make_counter()

    @cached()
    def f(x: int, *, scale: int = 1) -> int:
        calls()
        return x * scale

    f(2, scale=3)
    f(2, scale=3)
    f(2, scale=4)  # інші kwargs — інший ключ
    assert f.cache_info() == (1, 2, 2)
    f.cache_clear()
    assert f.cache_info() == (0, 0, 0)
    f(2, scale=3)
    assert calls() == 4


def test_make_key_order_of_kwargs_does_not_matter() -> None:
    assert make_key((1,), {"a": 1, "b": 2}) == make_key((1,), {"b": 2, "a": 1})


def test_cached_rejects_bad_ttl_and_unhashable_args() -> None:
    with pytest.raises(ValueError):
        cached(ttl=0)

    @cached()
    def total(xs: list[int]) -> int:
        return sum(xs)

    with pytest.raises(TypeError):
        total([1, 2])


# ---------- @retries ----------


def test_retries_success_on_third_attempt_without_sleep() -> None:
    sleeps: list[float] = []
    attempts = make_counter()

    @retries(attempts=3, delay=0.1, backoff=2.0, sleep=sleeps.append)
    def flaky() -> str:
        if attempts() < 3:
            raise ConnectionError("boom")
        return "ok"

    assert flaky() == "ok"
    assert sleeps == [0.1, 0.2]  # експоненційний backoff


def test_retries_gives_up_and_ignores_other_exceptions() -> None:
    write, history = make_recorder()

    @retries(attempts=2, exceptions=(TimeoutError,), sleep=lambda _: None, logger=write)
    def always_timeout() -> None:
        raise TimeoutError

    with pytest.raises(TimeoutError):
        always_timeout()
    assert "failed after 2 attempts" in history()[-1]

    @retries(attempts=5, exceptions=(TimeoutError,), sleep=lambda _: None)
    def value_error() -> None:
        raise ValueError

    with pytest.raises(ValueError):
        value_error()


def test_retries_jitter_is_deterministic_with_fake_rand() -> None:
    sleeps: list[float] = []

    @retries(attempts=2, delay=1.0, jitter=0.5, sleep=sleeps.append, rand=lambda: 0.5)
    def fail() -> None:
        raise RuntimeError

    with pytest.raises(RuntimeError):
        fail()
    assert sleeps == [1.25]
    with pytest.raises(ValueError):
        retries(attempts=0)


# ---------- моніторинг (варіант 1) ----------


def test_monitored_functions() -> None:
    write, history = make_recorder()
    add, report = make_stats()
    prime_count, primes_upto, fib_naive = build_monitored(write, add)

    assert prime_count(100) == 25
    assert prime_count(100) == 25  # з кешу
    assert primes_upto.calls() == 1
    assert prime_count.cache_info().hits == 1
    assert report()["prime_count"][0] == 1  # timed спрацював лише раз
    assert any("[timed] primes_upto" in line for line in history())

    assert fib_naive(10) == 55 and fib_naive.calls() == 177
    assert primes_upto(1) == [] and primes_upto(2) == [2]
