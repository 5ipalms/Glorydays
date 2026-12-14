"""美股市场数据适配器。

实时数据源：东方财富公开行情接口（无需密钥）
- 指数：沪深港美行情列表（m:100）
- 期货：期货 REST 接口（market 103，CME 连续合约）
- 大涨/大跌：美股列表（m:105）按涨跌幅排序
- 板块：行业 ETF 实时报价
- 个股快照 / K 线：单标的行情与历史接口

失败时回退到 data/sample/us_stock.json，并明确标记 is_sample=True。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List

from common.datasource import DataResult, SampleStore, safe_live
from common.http_client import get_json, get_jsonp
from common.news_tagger import tag_news

QUOTE = "https://push2.eastmoney.com/api/qt/clist/get"
SINGLE = "https://push2.eastmoney.com/api/qt/stock/get"
KLINE = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
FUTURES = "https://futsseapi.eastmoney.com/list/103"
NEWS = "https://newsapi.eastmoney.com/kuaixun/v1/getlist_102_ajaxResult_{n}_1_.html"

SECTOR_ETF = {
    "XLK": "科技", "XLC": "通信服务", "XLY": "可选消费", "XLF": "金融",
    "XLI": "工业", "XLV": "医疗保健", "XLP": "必需消费", "XLE": "能源",
    "XLB": "原材料", "XLU": "公用事业", "XLRE": "房地产",
}
FUTURE_NAMES = {
    "ES00Y": "标普500期货(连续)",
    "NQ00Y": "纳斯达克期货(连续)",
    "YM00Y": "道琼斯期货(连续)",
}
INDEX_NAMES = {"SPX": "标普500", "NDX": "纳斯达克综合", "DJIA": "道琼斯工业"}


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


def _single_snapshot(symbol: str) -> Dict[str, Any] | None:
    payload = get_json(SINGLE, params={
        "secid": f"105.{symbol}",
        "fields": "f43,f57,f58,f59,f169,f170,f9,f23,f37,f41,f46",
    }, timeout=5, retries=0)
    data = (payload or {}).get("data") or {}
    if not data:
        return None
    digits = int(_f(data.get("f59"), 2))
    price = _f(data.get("f43")) / (10 ** digits)
    if price <= 0:
        return None
    return {
        "code": data.get("f57") or symbol,
        "name": data.get("f58") or symbol,
        "price": round(price, 2),
        "pct": round(_f(data.get("f170")) / 100, 2),
        "change": round(_f(data.get("f169")) / (10 ** digits), 2),
        "pe": _f(data.get("f9"), 0) or None,
        "pb": _f(data.get("f23"), 0) or None,
        "roe": _f(data.get("f37"), 0) or None,
        "rev_growth": _f(data.get("f41"), 0) or None,
        "profit_growth": _f(data.get("f46"), 0) or None,
    }


def _us_technicals(symbol: str) -> Dict[str, float] | None:
    payload = get_json(KLINE, params={
        "secid": f"105.{symbol}",
        "fields1": "f1,f2,f3",
        "fields2": "f51,f52,f53,f54,f55,f56,f57",
        "klt": 101, "fqt": 1, "end": 20500101, "lmt": 60,
    }, timeout=5, retries=0)
    klines = ((payload or {}).get("data") or {}).get("klines") or []
    closes = [_f(str(line).split(",")[2]) for line in klines if len(str(line).split(",")) >= 3]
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


class USStockMarket:
    key = "us_stock"
    name = "美股"
    index_labels = ["标普500", "纳斯达克综合", "道琼斯工业", "标普500期货", "纳指期货", "道指期货"]
    breadth_label = "大涨 / 大跌股票"

    def __init__(self) -> None:
        self.samples = SampleStore("us_stock.json")
        self.news_samples = SampleStore("news.json")

    # ---------- 今日概览 ----------
    def indices(self) -> DataResult:
        def live():
            rows = _diff(get_json(QUOTE, params={
                "pn": 1, "pz": 100, "po": 1, "fltt": 2,
                "fs": "m:100", "fields": "f12,f14,f2,f3,f4",
            }))
            found = [r for r in rows if r.get("f12") in INDEX_NAMES]
            if len(found) < 2:
                return None
            out = [{
                "code": r.get("f12"),
                "name": INDEX_NAMES.get(r.get("f12"), r.get("f14", "")),
                "price": _f(r.get("f2")),
                "pct": _f(r.get("f3")),
                "change": _f(r.get("f4")),
            } for r in found]
            futures = self._futures_live()
            if futures:
                out.extend(futures)
            return out

        return safe_live(live, lambda: self.samples.get("indices", []) + self.samples.get("futures", []))

    def _futures_live(self) -> List[Dict[str, Any]]:
        payload = get_json(FUTURES, params={
            "orderBy": "zdf", "sort": "desc", "pageSize": 200, "pageIndex": 0,
            "field": "dm,name,p,zde,zdf",
        }, timeout=6, retries=0)
        rows = (payload or {}).get("list") or []
        out = []
        for row in rows:
            code = row.get("dm")
            if code not in FUTURE_NAMES:
                continue
            out.append({
                "code": code,
                "name": FUTURE_NAMES[code],
                "price": _f(row.get("p")),
                "pct": round(_f(row.get("zdf")), 2),
                "change": round(_f(row.get("zde")), 2),
            })
        return out

    def breadth(self) -> DataResult:
        def live():
            gainers = self._movers(ascending=False)
            losers = self._movers(ascending=True)
            if not gainers and not losers:
                return None
            return {"gainers": gainers, "losers": losers}

        return safe_live(live, lambda: self.samples.get("breadth", {}))

    @staticmethod
    def _movers(ascending: bool) -> List[Dict[str, Any]]:
        rows = _diff(get_json(QUOTE, params={
            "pn": 1, "pz": 30, "po": 0 if ascending else 1, "fid": "f3", "fltt": 2,
            "fs": "m:105", "fields": "f12,f14,f2,f3",
        }, timeout=6, retries=0))
        out = []
        for row in rows:
            code = str(row.get("f12") or "")
            price = _f(row.get("f2"))
            pct = _f(row.get("f3"))
            # 过滤权证、优先权与低价仙股，避免噪声
            if code.endswith(("W", "R")) or price < 1.0 or abs(pct) < 0.5:
                continue
            out.append({
                "code": code,
                "name": row.get("f14", ""),
                "price": price,
                "pct": pct,
            })
            if len(out) >= 6:
                break
        return out

    # ---------- 板块热力 ----------
    def sectors(self) -> DataResult:
        def live():
            symbols = list(SECTOR_ETF)
            result = []
            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = {pool.submit(_single_snapshot, s): s for s in symbols}
                for future in as_completed(futures):
                    snap = future.result()
                    symbol = futures[future]
                    if snap:
                        result.append({
                            "code": symbol,
                            "name": SECTOR_ETF[symbol],
                            "pct": snap["pct"],
                            "price": snap["price"],
                        })
            if len(result) < 5:
                return None
            result.sort(key=lambda x: x["pct"], reverse=True)
            return result

        return safe_live(live, lambda: self.samples.get("sectors", []))

    def sector_constituents(self, code: str) -> DataResult:
        sample_map = self.samples.get("sector_constituents", {})
        return DataResult(
            sample_map.get(code, []),
            True,
            "美股板块成分股与权重为样例映射（非实时持仓），仅用于演示",
        )

    # ---------- 选股池候选 ----------
    def candidates(self) -> DataResult:
        base = self.samples.get("candidates", [])
        symbols = [item["code"] for item in base]

        def live():
            snapshots: Dict[str, Dict[str, Any]] = {}
            technicals: Dict[str, Dict[str, float]] = {}
            with ThreadPoolExecutor(max_workers=8) as pool:
                quote_futures = {pool.submit(_single_snapshot, s): s for s in symbols}
                tech_futures = {pool.submit(_us_technicals, s): s for s in symbols}
                for future in as_completed(quote_futures):
                    snap = future.result()
                    if snap:
                        snapshots[quote_futures[future]] = snap
                for future in as_completed(tech_futures):
                    tech = future.result()
                    if tech:
                        technicals[tech_futures[future]] = tech
            if len(snapshots) < 5:
                return None
            out = []
            for item in base:
                row = dict(item)
                snap = snapshots.get(row["code"])
                if snap:
                    row.update({
                        "price": snap["price"],
                        "pct": snap["pct"],
                        "pe": snap.get("pe") or row.get("pe"),
                        "pb": snap.get("pb") or row.get("pb"),
                        "roe": snap.get("roe") or row.get("roe"),
                        "rev_growth": snap.get("rev_growth") or row.get("rev_growth"),
                        "profit_growth": snap.get("profit_growth") or row.get("profit_growth"),
                        "main_inflow": 0.0,  # 免费接口无美股主力资金，按中性处理
                        "quality": "实时价格 + 样例因子",
                    })
                else:
                    row["quality"] = "样例"
                tech = technicals.get(row["code"])
                if tech:
                    row.update(tech)
                out.append(row)
            return out

        result = safe_live(live, lambda: [dict(item, quality="样例") for item in base])
        if not result.is_sample:
            result.note = "美股价格为实时数据；基本面/资金因子部分为样例或中性值，已在个股 quality 字段标注"
        return result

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
                "source": "东方财富快讯（全球）",
            } for r in rows if r.get("title")]

        result = safe_live(live, lambda: self.news_samples.get(scope, []))
        result.data = tag_news(result.data, self.key)
        return result

    def quote(self, code: str) -> Dict[str, float] | None:
        snap = _single_snapshot(code)
        if not snap:
            return None
        return {"price": snap["price"], "pct": snap["pct"]}
