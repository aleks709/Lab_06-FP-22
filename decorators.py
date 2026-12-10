"""Параметризовані декоратори ЛР6: @timed, @count_calls, @cached(ttl), @retries.

Усі зовнішні залежності (clock, time_fn, sleep, logger, on_time) передаються як Callable,
тож тести детерміновані й не чекають реального часу.
"""

from __future__ import annotations

import functools
import random
import threading
import time
from collections.abc import Callable
from typing import Any, Literal, NamedTuple, ParamSpec, Protocol, TypeVar, cast

P = ParamSpec("P")
R = TypeVar("R")
R_co = TypeVar("R_co", covariant=True)

Unit = Literal["s", "ms", "us"]
_FACTORS: dict[Unit, float] = {"s": 1.0, "ms": 1e3, "us": 1e6}


# ---------- @timed ----------


def timed(
    label: str | None = None,
    *,
    unit: Unit = "ms",
    logger: Callable[[str], None] = print,
    clock: Callable[[], float] = time.perf_counter,
    on_time: Callable[[str, float], None] | None = None,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Логує час виконання (навіть якщо функція кинула виняток — завдяки finally)."""
    factor = _FACTORS[unit]

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        name = label or func.__name__

        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            t0 = clock()
            try:
                return func(*args, **kwargs)
            finally:
                seconds = clock() - t0
                logger(f"[timed] {name} took {seconds * factor:.3f} {unit}")
                if on_time is not None:
                    on_time(name, seconds)

        return wrapper

    return decorator


# ---------- @count_calls ----------


class Counted(Protocol[P, R_co]):
    """Функція з лічильником викликів."""

    __name__: str
    __wrapped__: Callable[..., Any]

    def __call__(self, *args: P.args, **kwargs: P.kwargs) -> R_co: ...
    def calls(self) -> int: ...
    def reset_calls(self) -> None: ...


def count_calls(func: Callable[P, R]) -> Counted[P, R]:
    """Рахує виклики; стан живе в замиканні (nonlocal), а не в глобальній змінній."""
    n = 0

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        nonlocal n
        n += 1
        return func(*args, **kwargs)

    def calls() -> int:
        return n

    def reset_calls() -> None:
        nonlocal n
        n = 0

    wrapper.__dict__.update(calls=calls, reset_calls=reset_calls)
    return cast(Counted[P, R], wrapper)


# ---------- @cached(ttl) ----------


class CacheStats(NamedTuple):
    hits: int
    misses: int
    size: int


Predicate = Callable[[tuple[Any, ...], dict[str, Any]], bool]


class Cached(Protocol[P, R_co]):
    """Функція з TTL-кешем і методами інвалідації."""

    __name__: str
    __wrapped__: Callable[..., Any]

    def __call__(self, *args: P.args, **kwargs: P.kwargs) -> R_co: ...
    def cache_clear(self) -> None: ...
    def cache_invalidate(self, predicate: Predicate) -> int: ...
    def cache_info(self) -> CacheStats: ...


CacheKey = tuple[tuple[Any, ...], tuple[tuple[str, Any], ...]]


def make_key(args: tuple[Any, ...], kwargs: dict[str, Any]) -> CacheKey:
    """Ключ кешу враховує і позиційні, і іменовані аргументи (порядок kwargs не важливий)."""
    return (args, tuple(sorted(kwargs.items())))


def cached(
    *,
    ttl: float | None = None,
    time_fn: Callable[[], float] = time.monotonic,
) -> Callable[[Callable[P, R]], Cached[P, R]]:
    """Кеш результатів із TTL (None = безстроково), cache_clear() і cache_invalidate(pred)."""
    if ttl is not None and ttl <= 0:
        raise ValueError("ttl must be > 0 or None")

    def decorator(func: Callable[P, R]) -> Cached[P, R]:
        cache: dict[CacheKey, tuple[float | None, R]] = {}
        lock = threading.Lock()
        hits = misses = 0

        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            nonlocal hits, misses
            key = make_key(args, kwargs)
            now = time_fn()
            with lock:
                if key in cache:
                    expires, value = cache[key]
                    if expires is None or now < expires:
                        hits += 1
                        return value
                    del cache[key]  # протух
                misses += 1
            value = func(*args, **kwargs)  # обчислюємо поза локом
            with lock:
                cache[key] = (None if ttl is None else now + ttl, value)
            return value

        def cache_clear() -> None:
            nonlocal hits, misses
            with lock:
                cache.clear()
                hits = misses = 0

        def cache_invalidate(predicate: Predicate) -> int:
            with lock:
                doomed = [k for k in cache if predicate(k[0], dict(k[1]))]
                for k in doomed:
                    del cache[k]
            return len(doomed)

        def cache_info() -> CacheStats:
            return CacheStats(hits, misses, len(cache))

        wrapper.__dict__.update(
            cache_clear=cache_clear, cache_invalidate=cache_invalidate, cache_info=cache_info
        )
        return cast(Cached[P, R], wrapper)

    return decorator


# ---------- @retries ----------


def retries(
    attempts: int = 3,
    exceptions: tuple[type[BaseException], ...] = (Exception,),
    delay: float = 0.0,
    backoff: float = 1.0,
    jitter: float = 0.0,
    *,
    sleep: Callable[[float], None] = time.sleep,
    logger: Callable[[str], None] = lambda _: None,
    rand: Callable[[], float] = random.random,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Повтори при винятках із експоненційним backoff і jitter."""
    if attempts < 1:
        raise ValueError("attempts must be >= 1")

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            for i in range(1, attempts + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as exc:
                    if i == attempts:
                        logger(f"[retries] {func.__name__} failed after {i} attempts: {exc!r}")
                        raise
                    wait = delay * backoff ** (i - 1) + (rand() * jitter if jitter else 0.0)
                    logger(f"[retries] attempt {i} failed: {exc!r}; sleeping {wait:.3f}s")
                    sleep(wait)
            raise AssertionError("unreachable")

        return wrapper

    return decorator
