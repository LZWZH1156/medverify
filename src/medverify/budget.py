"""每日 Ollama 调用预算（daily_call_cap）强制执行。

计数持久化在 Store 的 ``cache`` 表：键形如 ``call_budget:<YYYY-MM-DD>``，
值是当日已用次数的字符串整数。``cap <= 0`` 视为禁用（永远放行）。

仅使用 Python 标准库与 Store 的 ``cache_get`` / ``cache_put`` 接口，
不引入新依赖；按本地日期隔离，跨天自动以新键计数（等价于每日重置）。
"""

from __future__ import annotations

from datetime import date
from typing import Protocol


class CacheStore(Protocol):
    """CallBudget 所需的 Store 最小接口（仅 cache 读写）。"""

    def cache_get(self, key: str) -> str | None: ...

    def cache_put(self, key: str, value: str) -> None: ...


def _local_today() -> str:
    """本地日期字符串（YYYY-MM-DD）。"""
    return date.today().isoformat()


class CallBudget:
    """按本地日期隔离的当日 Ollama 调用计数器。

    :param store: 具备 ``cache_get`` / ``cache_put`` 的存储（通常是 Store）。
    :param cap: 当日调用上限；``<= 0`` 表示禁用，永远放行。
    :param day_key: 计数所属日期（YYYY-MM-DD）；缺省取本地日期。
    """

    def __init__(self, store: CacheStore, cap: int, day_key: str | None = None) -> None:
        self.store = store
        self.cap = int(cap)
        self.day_key = day_key or _local_today()

    @property
    def key(self) -> str:
        """cache 表中的计数键。"""
        return f"call_budget:{self.day_key}"

    @property
    def disabled(self) -> bool:
        """cap <= 0 时禁用（永远放行）。"""
        return self.cap <= 0

    def used(self) -> int:
        """当日已用次数；无记录或脏数据时返回 0。"""
        raw = self.store.cache_get(self.key)
        if raw is None:
            return 0
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return 0
        return max(value, 0)

    def remaining(self) -> int:
        """当日剩余可用次数；禁用时返回 -1（表示不限量）。"""
        if self.disabled:
            return -1
        return max(self.cap - self.used(), 0)

    def check(self) -> bool:
        """未超限返回 True；禁用时永远 True。"""
        if self.disabled:
            return True
        return self.used() < self.cap

    def record(self) -> None:
        """当日计数 +1 并立即落盘（禁用时同样计数，但 check 仍放行）。"""
        self.store.cache_put(self.key, str(self.used() + 1))

    def exceeded_message(self) -> str:
        """超限时的标准提示文案。"""
        return (
            f"今日调用已达上限 daily_call_cap={self.cap}（本地日期 {self.day_key}），明日自动重置"
        )


__all__ = ["CallBudget", "CacheStore"]
