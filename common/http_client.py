"""轻量 HTTP 客户端：带超时、重试、短时缓存。

设计目标：
- 只依赖 requests（免费开源，无密钥）。
- 外部行情接口不稳定时快速失败，不阻塞页面打开。
- 同一 URL 在 TTL 内复用，避免频繁请求被限流。
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Dict, Optional

import requests

_UA = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "*/*",
}

_cache: Dict[tuple, tuple[float, str]] = {}
_lock = threading.Lock()
DEFAULT_TTL = 30  # 秒；行情类数据 30 秒足够，兼顾实时性与限流
_offline_until = 0.0  # 网络不可用时的短路时间，避免页面逐个请求超时
OFFLINE_COOLDOWN = 30  # 秒


def clear_cache() -> None:
    global _offline_until
    with _lock:
        _cache.clear()
        _offline_until = 0.0


def get_text(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    timeout: float = 6.0,
    retries: int = 1,
    ttl: int = DEFAULT_TTL,
) -> Optional[str]:
    global _offline_until
    key = (url, tuple(sorted((params or {}).items())))
    now = time.time()
    with _lock:
        if now < _offline_until:
            return None
        hit = _cache.get(key)
        if hit and hit[0] > now:
            return hit[1]

    # 先走环境代理，失败再尝试直连；适配不同网络环境（公司代理/家庭宽带）
    modes = [{}, {"http": None, "https": None}]
    for proxies in modes:
        for attempt in range(retries + 1):
            try:
                resp = requests.get(
                    url, params=params, headers=_UA,
                    timeout=timeout, proxies=proxies,
                )
                resp.raise_for_status()
                text = resp.text
                if not text:
                    raise ValueError("empty response")
                with _lock:
                    _offline_until = 0.0
                    _cache[key] = (now + ttl, text)
                return text
            except Exception:  # noqa: BLE001 - 外部接口错误统一降级
                if attempt < retries:
                    time.sleep(0.3 * (attempt + 1))
    with _lock:
        _offline_until = time.time() + OFFLINE_COOLDOWN
    return None


def get_json(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Optional[Any]:
    text = get_text(url, params, **kwargs)
    if not text:
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def get_jsonp(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Optional[Any]:
    """解析 `var ajaxResult={...}` 形式的东方财富 JSONP 响应。"""
    text = get_text(url, params, **kwargs)
    if not text:
        return None
    body = text.strip()
    if "=" in body and body.lstrip().startswith("var "):
        body = body.split("=", 1)[1].strip().rstrip(";")
    try:
        return json.loads(body)
    except (ValueError, TypeError):
        return None
