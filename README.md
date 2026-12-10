# Лабораторна робота №6. Замикання та декоратори як HOF

**Варіант 1 — Моніторинг обчислювальних функцій**

- **Що потрібно:** замикання-лічильник викликів, `@timed` і кеш із TTL.
- **Що зроблено:** рахуємо виклики й час, кешуємо дорогі математичні функції (решето Ератосфена, кількість простих, рекурсивний Фібоначчі).
- **Ін'єкція залежностей:** `clock`, `time_fn`, `sleep`, `logger` і `on_time` передаються як `Callable`. Є `cache_clear()` і точкова `cache_invalidate(predicate)`.

## Структура

```
lab6/
├── main.py            # точка входу
├── app.py             # оболонка: моніторені функції, вивід звіту
├── closures.py        # make_counter, make_logger, make_recorder, make_stats
├── decorators.py      # @timed, @count_calls, @cached(ttl), @retries
├── tests/test_lab6.py
├── requirements.txt, pyproject.toml, mypy.ini, .gitignore
└── README.md
```

## Замикання (`closures.py`)

- `make_counter(start)` зберігає стан у вільній змінній і змінює його через `nonlocal`.
- `make_logger(prefix, sink)` — логер із префіксом; `sink` ін'єктується (у тестах це не `print`).
- `make_recorder()` — пара замикань `write` / `history` над спільним списком; використовується як фейковий логер у тестах.
- `make_stats()` — пара `add(name, seconds)` / `report()` для зведеної статистики часу.

## Декоратори (`decorators.py`)

Усі побудовані як фабрики `factory(opts) -> decorator(func) -> wrapper`, мають `@functools.wraps` і типізацію через `ParamSpec` / `TypeVar`:

| Декоратор | Що робить | Залежності |
|---|---|---|
| `@timed(label, unit, logger, clock, on_time)` | лог часу, навіть при винятку (`finally`) | `clock`, `logger`, `on_time` |
| `@count_calls` | лічильник у замиканні, методи `.calls()` і `.reset_calls()` | — |
| `@cached(ttl, time_fn)` | TTL-кеш, `cache_clear()`, `cache_invalidate(pred)`, `cache_info()` | `time_fn` |
| `@retries(attempts, exceptions, delay, backoff, jitter, sleep, logger, rand)` | повтори з експоненційним backoff | `sleep`, `logger`, `rand` |

Типи обгорток із додатковими методами описано через `Protocol[P, R]` (`Counted`, `Cached`), тому mypy `--strict` бачить `prime_count.cache_info()` без `type: ignore`.

## Порядок декораторів

```python
@cached(ttl=ttl)                 # 2) кеш зовні: при влучанні timed не викликається
@timed("prime_count", ...)       # 1) замір часу лише для реальних обчислень
def prime_count(n): ...
```

## Тести

Тести (17) не використовують реальний час:
- фейковий `clock` перевіряє рядок `"work took 12.345 ms"`;
- `FakeTime` перевіряє межу TTL (4.999 — ще в кеші, 5.0 — протух);
- `sleeps.append` замість `time.sleep` перевіряє backoff `[0.1, 0.2]`.

Окремо перевіряється, що `__name__`, `__doc__` і `__wrapped__` зберігаються після кожного декоратора.

## Запуск

```powershell
pip install -r requirements.txt
python main.py
python -m pytest -q
python -m mypy .
python -m ruff check .
python -m black --check .
```
