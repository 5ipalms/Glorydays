"""A 股市场数据适配器。

实时数据源：东方财富公开行情接口（无需密钥）。
失败时回退到 data/sample/a_share.json，并明确标记 is_sample=True。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List

from common.datasource import DataResult, SampleStore, safe_live
from common.http_client import get_json, get_jsonp
from common.news_tagger import tag_news

QUOTE = "https://push2.eastmoney.com/api/qt/clist/get"
KLINE = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
NEWS = "https://newsapi.eastmoney.com/kuaixun/v1/getlist_102_ajaxResult_{n}_1_.html"

INDEX_IDS = [
    ("1.000001", "上证指数"),
    ("0.399001", "深证成指"),
    ("0.399006", "创业板指"),
    ("1.000688", "科创50"),
    ("1.000300", "沪深300"),
]
ALL_A = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"


def _diff(payload: Any) -> List[Dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    data = payload.get("data") or {}
    diff = data.get("diff")
    if isinstance(diff, dict):
        return list(diff.values())
    if isinstance(diff, list):
        return diff
    return []


def _f(value: Any, default: float = 0.0) -> float:
    try:
        if value in (None, "", "-"):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _secid(code: str) -> str:
    code = str(code)
    if code.startswith(("60", "68", "9")):
        return "1." + code
    return "0." + code


class AShareMarket:
    key = "a_share"
    name = "A 股"
    index_labels = ["上证指数", "深证成指", "创业板指", "科创50", "沪深300"]
    breadth_label = "涨跌家数 / 成交额 / 涨停跌停分布"

    def __init__(self) -> None:
        self.samples = SampleStore("a_share.json")
        self.news_samples = SampleStore("news.json")

    # ---------- 今日概览 ----------
    def indices(self) -> DataResult:
        def live():
            payload = get_json(
                "https://push2.eastmoney.com/api/qt/ulist.np/get",
                params={
                    "fltt": 2,
                    "secids": ",".join(s for s, _ in INDEX_IDS),
                    "fields": "f2,f3,f4,f12,f14",
                },
            )
            rows = _diff(payload)
            if not rows:
                return None
            result = []
            for row in rows:
                result.append({
                    "code": row.get("f12", ""),
                    "name": row.get("f14", ""),
                    "price": _f(row.get("f2")),
                    "pct": _f(row.get("f3")),
                    "change": _f(row.get("f4")),
                })
            return result

        return safe_live(live, lambda: self.samples.get("indices", []))

    def breadth(self) -> DataResult:
        def live():
            rows = _diff(get_json(QUOTE, params={
                "pn": 1, "pz": 6000, "po": 1, "fid": "f6", "fltt": 2,
                "fs": ALL_A, "fields": "f2,f3,f6,f12,f14",
            }))
            if len(rows) < 100:
                return None
            up = down = flat = 0
            limit_up = limit_down = big_up = big_down = 0
            turnover = 0.0
            for row in rows:
                pct = _f(row.get("f3"))
                turnover += _f(row.get("f6"))
                if pct > 0:
                    up += 1
                elif pct < 0:
                    down += 1
                else:
                    flat += 1
                if pct >= 9.8:
                    limit_up += 1
                elif pct <= -9.8:
                    limit_down += 1
                elif pct >= 5:
                    big_up += 1
                elif pct <= -5:
                    big_down += 1
            return {
                "up": up, "down": down, "flat": flat,
                "turnover_yi": round(turnover / 1e8, 2),
                "limit_up": limit_up, "limit_down": limit_down,
                "big_up": big_up, "big_down": big_down,
                "total": len(rows),
            }

        return safe_live(live, lambda: self.samples.get("breadth", {}))

    # ---------- 板块热力 ----------
    def sectors(self) -> DataResult:
        def live():
            rows = _diff(get_json(QUOTE, params={
                "pn": 1, "pz": 100, "po": 1, "fid": "f3", "fltt": 2,
                "fs": "m:90+t:2", "fields": "f12,f14,f2,f3,f6,f104,f105",
            }))
            if not rows:
                return None
            out = []
            for row in rows:
                out.append({
                    "code": row.get("f12", ""),
                    "name": row.get("f14", ""),
                    "pct": _f(row.get("f3")),
                    "turnover_yi": round(_f(row.get("f6")) / 1e8, 2),
                    "up": int(_f(row.get("f104"))),
                    "down": int(_f(row.get("f105"))),
                })
            return out

        return safe_live(live, lambda: self.samples.get("sectors", []))

    def sector_constituents(self, code: str) -> DataResult:
        def live():
            rows = _diff(get_json(QUOTE, params={
                "pn": 1, "pz": 60, "po": 1, "fid": "f6", "fltt": 2,
                "fs": f"b:{code}", "fields": "f12,f14,f2,f3,f6",
            }))
            if not rows:
                return None
            total = sum(_f(r.get("f6")) for r in rows) or 1.0
            return [{
                "code": r.get("f12", ""),
                "name": r.get("f14", ""),
                "price": _f(r.get("f2")),
                "pct": _f(r.get("f3")),
                "weight": round(_f(r.get("f6")) / total * 100, 2),
            } for r in rows]

        sample_map = self.samples.get("sector_constituents", {})
        return safe_live(live, lambda: sample_map.get(code, []))

    # ---------- 选股池候选 ----------
    def candidates(self) -> DataResult:
        def live():
            rows = _diff(get_json(QUOTE, params={
                "pn": 1, "pz": 30, "po": 1, "fid": "f6", "fltt": 2,
                "fs": ALL_A,
                "fields": "f12,f14,f2,f3,f6,f9,f23,f37,f41,f46,f62,f100",
            }))
            if len(rows) < 5:
                return None
            base = []
            for row in rows:
                base.append({
                    "code": row.get("f12", ""),
                    "name": row.get("f14", ""),
                    "sector": row.get("f100") or "其他",
                    "price": _f(row.get("f2")),
                    "pct": _f(row.get("f3")),
                    "turnover_yi": round(_f(row.get("f6")) / 1e8, 2),
                    "pe": _f(row.get("f9"), 0) or None,
                    "pb": _f(row.get("f23"), 0) or None,
                    "roe": _f(row.get("f37"), 0) or None,
                    "rev_growth": _f(row.get("f41"), 0) or None,
                    "profit_growth": _f(row.get("f46"), 0) or None,
                    "main_inflow": _f(row.get("f62")),
                })
            # 技术因子：并发取日 K，失败时给中性值（不编造行情）
            for item in base:
                item["ma5"] = None
                item["ma20"] = None
                item["rsi"] = 50.0
                item["dist_high"] = 10.0
            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = {
                    pool.submit(self._technicals, item["code"]): i
                    for i, item in enumerate(base)
                }
                for future in as_completed(futures):
                    idx = futures[future]
                    try:
                        tech = future.result()
                    except Exception:
                        tech = None
                    if tech:
                        base[idx].update(tech)
            return base

        return safe_live(live, lambda: self.samples.get("candidates", []))

    @staticmethod
    def _technicals(code: str) -> Dict[str, float] | None:
        payload = get_json(KLINE, params={
            "secid": _secid(code),
            "fields1": "f1,f2,f3",
            "fields2": "f51,f52,f53,f54,f55,f56,f57",
            "klt": 101, "fqt": 1, "end": 20500101, "lmt": 60,
        }, timeout=5, retries=0)
        data = (payload or {}).get("data") or {}
        klines = data.get("klines") or []
        closes = []
        for line in klines:
            parts = str(line).split(",")
            if len(parts) >= 3:
                closes.append(_f(parts[2]))
        if len(closes) < 5:
            return None
        ma5 = sum(closes[-5:]) / 5
        ma20 = sum(closes[-20:]) / min(len(closes), 20)
        gains = [max(closes[i] - closes[i - 1], 0) for i in range(1, len(closes))]
        losses = [max(closes[i - 1] - closes[i], 0) for i in range(1, len(closes))]
        avg_gain = sum(gains[-14:]) / max(len(gains[-14:]), 1)
        avg_loss = sum(losses[-14:]) / max(len(losses[-14:]), 1)
        rsi = 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
        high = max(closes[-60:])
        return {
            "ma5": round(ma5, 2),
            "ma20": round(ma20, 2),
            "rsi": round(rsi, 1),
            "dist_high": round((high / closes[-1] - 1) * 100, 2) if closes[-1] else 10.0,
        }

    # ---------- 资讯 ----------
    def news(self, scope: str) -> DataResult:
        def live():
            payload = get_jsonp(NEWS.format(n=50))
            if not isinstance(payload, dict):
                return None
            rows = payload.get("LivesList") or []
            if not rows:
                return None
            return [{
                "title": r.get("title") or r.get("simtitle") or "",
                "time": (r.get("showtime") or "")[:16],
                "url": r.get("url_w") or "",
                "source": "东方财富快讯",
            } for r in rows if r.get("title")]

        result = safe_live(live, lambda: self.news_samples.get(scope, []))
        result.data = tag_news(result.data, self.key)
        return result

    def quote(self, code: str) -> Dict[str, float] | None:
        payload = get_json(
            "https://push2.eastmoney.com/api/qt/stock/get",
            params={"secid": _secid(code), "fields": "f43,f57,f58,f59,f170"},
            timeout=5, retries=0,
        )
        data = (payload or {}).get("data") or {}
        if not data:
            return None
        digits = int(_f(data.get("f59"), 2))
        price = _f(data.get("f43")) / (10 ** digits)
        if price <= 0:
            return None
        return {"price": round(price, 2), "pct": round(_f(data.get("f170")) / 100, 2)}
