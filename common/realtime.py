"""实时行情统一层：通达信(pytdx) 为主，WindPy 可选，东方财富兜底，样例最后。

数据源优先级（谁可用用谁，逐级自动降级）：
  1. 通达信 pytdx —— 直连通达信免费行情服务器，无需密钥（A 股实时快照 + 日 K）
  2. WindPy       —— 仅当本机安装 Wind 终端并登录时启用（可选付费源，默认关闭）
  3. 东方财富     —— 免费公开 HTTP 接口，兜底（快照 / 市值 / 资金流 / 解禁 / K 线）
  4. 样例数据     —— 以上全部失败，返回明确标注 is_sample 的样例

设计原则：每个取数函数返回 (数据, 来源标识)。来源标识会显示在页面上，
让用户清楚知道当前看到的是哪个数据源；样例永远不会被伪装成实时行情。

关于 Wind 的说明：WindPy 需要本地安装 Wind 终端且登录付费账号，属于可选能力。
未安装/未登录时会自动跳过，不影响程序在无密钥环境直接运行。会话里的 Wind Alice
MCP 能力属于 AI 侧工具，不是本程序运行时可调用的库，故不作为运行时数据源。
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Tuple

from common.http_client import get_json

# pytdx 为可选依赖：未安装时 tdx 源自动跳过
try:
    from pytdx.hq import TdxHq_API  # type: ignore
    _TDX_AVAILABLE = True
except Exception:  # noqa: BLE001
    TdxHq_API = None  # type: ignore
    _TDX_AVAILABLE = False

# 通达信免费行情服务器（多个备选，逐个尝试）
_TDX_SERVERS = [
    ("119.147.212.81", 7709),
    ("123.125.108.90", 7709),
    ("218.108.98.244", 7709),
    ("115.238.90.165", 7709),
]

_EASTMONEY_QUOTE = "https://push2.eastmoney.com/api/qt/stock/get"
_EASTMONEY_KLINE = "https://push2his.eastmoney.com/api/qt/stock/kline/get"

# 记录最近一次成功解析所用的行情源，供页面标注
_last_source = "none"


def realtime_source_hint() -> str:
    return _last_source



def tdx_available() -> bool:
    """pytdx 库是否已安装（不代表服务器可达）。"""
    return _TDX_AVAILABLE


def wind_available() -> bool:
    """本机是否具备可用的 WindPy 会话（需 Wind 终端 + 账号）。"""
    if not os.environ.get("WIND_HOME") and not os.environ.get("WIND_DIR"):
        return False
    try:
        from WindPy import w  # type: ignore
        w.start()
        return bool(w.isconnected())
    except Exception:  # noqa: BLE001
        return False


def _market(code: str) -> int:
    """通达信市场号：1=上海，0=深圳/北交所简化处理。"""
    code = str(code)
    return 1 if code.startswith(("60", "68", "9", "5")) else 0


def _f(value: Any, default: float = 0.0) -> float:
    try:
        if value in (None, "", "-"):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _secid(code: str) -> str:
    return ("1." if str(code).startswith(("60", "68", "9")) else "0.") + str(code)


# ---------- 实时快照 ----------
def _tdx_quotes(codes: List[str]) -> Dict[str, Dict[str, float]] | None:
    if not _TDX_AVAILABLE:
        return None
    api = TdxHq_API()
    for host, port in _TDX_SERVERS:
        try:
            with api.connect(host, port, time_out=3):
                params = [(_market(c), str(c)) for c in codes]
                rows = api.get_security_quotes(params)
                if not rows:
                    continue
                out: Dict[str, Dict[str, float]] = {}
                for r in rows:
                    code = str(r.get("code") or "")
                    price = _f(r.get("price"))
                    if code and price > 0:
                        out[code] = {
                            "price": round(price, 3),
                            "pct": round(_f(r.get("rate")), 2),
                            "volume": _f(r.get("vol")),
                            "amount": _f(r.get("amount")),
                        }
                if out:
                    return out
        except Exception:  # noqa: BLE001 - 换下一个服务器
            continue
    return None


def _wind_quotes(codes: List[str]) -> Dict[str, Dict[str, float]] | None:
    if not wind_available():
        return None
    try:
        from WindPy import w  # type: ignore
        wind_codes = ",".join(
            (str(c) + (".SH" if _market(c) == 1 else ".SZ")) for c in codes
        )
        res = w.wsq(wind_codes, "rt_price,rt_change,rt_pctchg,rt_volume,rt_amt")
        if res.ErrorCode != 0 or not res.Data:
            return None
        out: Dict[str, Dict[str, float]] = {}
        for i, code in enumerate(codes):
            price = _f(res.Data[0][i]) if i < len(res.Data[0]) else 0
            if price > 0:
                out[code] = {
                    "price": round(price, 3),
                    "pct": round(_f(res.Data[2][i]) if i < len(res.Data[2]) else 0, 2),
                    "volume": _f(res.Data[3][i]) if i < len(res.Data) > 3 else 0,
                    "amount": _f(res.Data[4][i]) if i < len(res.Data) > 4 else 0,
                }
        return out or None
    except Exception:  # noqa: BLE001
        return None


def _eastmoney_quote(code: str) -> Dict[str, float] | None:
    payload = get_json(
        _EASTMONEY_QUOTE,
        params={"secid": _secid(code), "fields": "f43,f47,f48,f57,f58,f59,f170"},
        timeout=5, retries=0,
    )
    data = (payload or {}).get("data") or {}
    digits = int(_f(data.get("f59"), 2))
    price = _f(data.get("f43")) / (10 ** digits)
    if price <= 0:
        return None
    return {
        "price": round(price, 3),
        "pct": round(_f(data.get("f170")) / 100, 2),
        "volume": _f(data.get("f47")),
        "amount": _f(data.get("f48")),
    }


def quote_batch(codes: List[str]) -> Tuple[Dict[str, Dict[str, float]], str]:
    """批量实时快照，返回 (结果, 来源)。来源: tdx / wind / eastmoney / none。"""
    codes = [str(c) for c in codes if str(c)]
    if not codes:
        return {}, "none"
    data = _tdx_quotes(codes)
    if data:
        return data, "tdx"
    data = _wind_quotes(codes)
    if data:
        return data, "wind"
    data = {}
    for code in codes:
        q = _eastmoney_quote(code)
        if q:
            data[code] = q
    return data, "eastmoney" if data else "none"


# ---------- 日 K 线 ----------
def _tdx_kline(code: str, days: int) -> List[Dict[str, Any]] | None:
    if not _TDX_AVAILABLE:
        return None
    api = TdxHq_API()
    for host, port in _TDX_SERVERS:
        try:
            with api.connect(host, port, time_out=3):
                # 类别 9 = 日 K；从最近一根往前取 days 根
                bars = api.get_security_bars(9, _market(code), str(code), 0, days)
                if not bars:
                    continue
                rows = [{
                    "date": str(b.get("datetime", ""))[:10],
                    "open": _f(b.get("open")),
                    "high": _f(b.get("high")),
                    "low": _f(b.get("low")),
                    "close": _f(b.get("close")),
                    "volume": _f(b.get("vol")),
                } for b in bars]
                return rows
        except Exception:  # noqa: BLE001
            continue
    return None


def _wind_kline(code: str, days: int) -> List[Dict[str, Any]] | None:
    if not wind_available():
        return None
    try:
        from WindPy import w  # type: ignore
        from datetime import date, timedelta
        wind_code = str(code) + (".SH" if _market(code) == 1 else ".SZ")
        start = (date.today() - timedelta(days=days * 2)).isoformat()
        res = w.wsd(wind_code, "open,high,low,close,volume", start, date.today().isoformat(), "")
        if res.ErrorCode != 0 or not res.Data:
            return None
        dates = [str(d)[:10] for d in (res.Dates or [])]
        rows = [{
            "date": dates[i] if i < len(dates) else "",
            "open": _f(res.Data[0][i]), "high": _f(res.Data[1][i]),
            "low": _f(res.Data[2][i]), "close": _f(res.Data[3][i]),
            "volume": _f(res.Data[4][i]),
        } for i in range(len(dates)) if i < len(res.Data[3])]
        return rows or None
    except Exception:  # noqa: BLE001
        return None


def _eastmoney_kline(code: str, days: int) -> List[Dict[str, Any]] | None:
    payload = get_json(
        _EASTMONEY_KLINE,
        params={
            "secid": _secid(code), "fields1": "f1,f2,f3",
            "fields2": "f51,f52,f53,f54,f55,f56,f57",
            "klt": 101, "fqt": 1, "end": 20500101, "lmt": days,
        },
        timeout=5, retries=0,
    )
    klines = ((payload or {}).get("data") or {}).get("klines") or []
    rows = []
    for line in klines:
        p = str(line).split(",")
        if len(p) >= 6:
            rows.append({
                "date": p[0], "open": _f(p[1]), "close": _f(p[2]),
                "high": _f(p[3]), "low": _f(p[4]), "volume": _f(p[5]),
            })
    return rows or None


def kline(code: str, days: int = 70) -> Tuple[List[Dict[str, Any]], str]:
    """日 K 线，返回 (行列表, 来源)。"""
    global _last_source
    for fn, name in ((_tdx_kline, "tdx"), (_wind_kline, "wind"), (_eastmoney_kline, "eastmoney")):
        rows = fn(code, days)
        if rows:
            _last_source = name
            return rows, name
    return [], "none"


SOURCE_LABEL = {
    "tdx": "通达信（pytdx 免费行情）",
    "wind": "Wind 终端（WindPy）",
    "eastmoney": "东方财富公开接口",
    "sample": "样例数据",
    "none": "无可用数据源",
}
