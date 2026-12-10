"""Моніторинг дорогих математичних функцій: лічильник викликів, @timed і кеш із TTL.

app.py — оболонка: тут вирішуємо, куди писати лог (print), і збираємо звіт.
"""

from __future__ import annotations

from collections.abc import Callable
from math import isqrt

from closures import make_logger, make_stats
from decorators import Cached, Counted, cached, count_calls, timed


def build_monitored(
    logger: Callable[[str], None],
    on_time: Callable[[str, float], None],
    *,
    ttl: float = 60.0,
) -> tuple[Cached[[int], int], Counted[[int], list[int]], Counted[[int], int]]:
    """Створює набір моніторених функцій із переданими залежностями."""

    @count_calls
    @timed("primes_upto", unit="ms", logger=logger, on_time=on_time)
    def primes_upto(n: int) -> list[int]:
        """Решето Ератосфена (дорога функція)."""
        sieve = bytearray([1]) * (n + 1)
        sieve[: min(2, n + 1)] = b"\x00" * min(2, n + 1)
        for p in range(2, isqrt(n) + 1):
            if sieve[p]:
                sieve[p * p :: p] = b"\x00" * len(range(p * p, n + 1, p))
        return [i for i, is_p in enumerate(sieve) if is_p]

    @count_calls
    def fib_naive(n: int) -> int:
        """Навмисно повільний рекурсивний Фібоначчі — рахуємо кількість викликів."""
        return n if n < 2 else fib_naive(n - 1) + fib_naive(n - 2)

    @cached(ttl=ttl)
    @timed("prime_count", unit="ms", logger=logger, on_time=on_time)
    def prime_count(n: int) -> int:
        """Кількість простих <= n; результат кешується на ttl секунд."""
        return len(primes_upto(n))

    return prime_count, primes_upto, fib_naive


def run() -> None:
    log = make_logger("MON")
    add_time, report = make_stats()
    prime_count, primes_upto, fib_naive = build_monitored(log, add_time)

    print("prime_count(200_000) =", prime_count(200_000))
    print("prime_count(200_000) =", prime_count(200_000), "(з кешу, без [timed])")
    print("prime_count(50_000)  =", prime_count(50_000))
    print("cache_info:", prime_count.cache_info())

    removed = prime_count.cache_invalidate(lambda args, kwargs: args == (200_000,))
    print(f"точкова інвалідація: прибрано {removed} запис(ів)")
    prime_count(200_000)
    prime_count.cache_clear()
    print("після cache_clear:", prime_count.cache_info())

    fib_naive(20)
    print(f"\nfib_naive(20): {fib_naive.calls():,} викликів (лічильник у замиканні)")
    print(f"primes_upto викликано {primes_upto.calls()} раз(и)")

    print("\nЗвіт часу (calls, total ms):")
    for name, (calls, total) in report().items():
        print(f"  {name:<12} calls={calls}  total={total * 1e3:.2f} ms")
    print(f"\n@wraps зберіг метадані: {prime_count.__name__!r}, {prime_count.__doc__!r}")


if __name__ == "__main__":
    run()
