"""数据源通用约定与样例数据回退。

重要原则：样例数据永远带 is_sample=True 标记，页面会显示醒目提示，
绝不会把编造的数字伪装成真实行情。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "data" / "sample"


@dataclass
class DataResult:
    data: Any
    is_sample: bool = False
    note: str = ""

    def __iter__(self):
        # 允许 `data, is_sample = result` 的写法，兼容旧调用
        yield self.data
        yield self.is_sample


def safe_live(fetch: Callable[[], Any], sample: Callable[[], Any]) -> DataResult:
    """先取实时数据；任何失败都回退到样例，并记录原因。"""
    try:
        value = fetch()
        if value is not None and value != [] and value != {}:
            return DataResult(value, False, "")
    except Exception as exc:  # noqa: BLE001
        return DataResult(sample(), True, f"实时数据获取失败：{exc}")
    return DataResult(sample(), True, "实时数据源暂不可用，已切换样例数据")


class SampleStore:
    """读取 data/sample/ 下的样例 JSON。"""

    def __init__(self, filename: str):
        self.path = SAMPLE_DIR / filename
        self._cache: Optional[dict] = None

    def load(self) -> dict:
        if self._cache is None:
            with self.path.open("r", encoding="utf-8") as fh:
                self._cache = json.load(fh)
        return self._cache

    def get(self, key: str, default: Any = None) -> Any:
        return self.load().get(key, default)
