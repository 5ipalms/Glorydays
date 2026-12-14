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
from common import realtime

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

    # ---------- 六条件选股池候选 ----------
    def screening_universe(self) -> DataResult:
        """构建六条件筛选所需的候选池：实时快照 + 技术字段 + 解禁标记。

        数据源优先级由 common.realtime 决定（通达信 → Wind → 东方财富）。
        任何失败回退到样例，并标记来源。
        """
        from datetime import date, timedelta

        def live():
            # 1) 快照：市值(f20)、量比(f10)、成交量(f5)、主力净流入(f62)、行业(f100)
            rows = _diff(get_json(QUOTE, params={
                "pn": 1, "pz": 300, "po": 1, "fid": "f62", "fltt": 2,
                "fs": ALL_A,
                "fields": "f12,f14,f2,f3,f5,f10,f20,f62,f100",
            }, timeout=8, retries=1))
            if len(rows) < 20:
                return None

            # 2) 未来 3 个月解禁代码集合
            unlock_codes = self._unlock_codes()

            base = []
            for row in rows:
                cap_yi = _f(row.get("f20")) / 1e8  # 总市值转亿元
                code = str(row.get("f12", ""))
                if not code or cap_yi <= 0:
                    continue
                base.append({
                    "code": code,
                    "name": row.get("f14", ""),
                    "sector": row.get("f100") or "其他",
                    "price": _f(row.get("f2")),
                    "pct": _f(row.get("f3")),
                    "volume": _f(row.get("f5")),
                    "volume_ratio": _f(row.get("f10"), 0) or None,
                    "market_cap_yi": round(cap_yi, 2),
                    "main_inflow": round(_f(row.get("f62")) / 1e4, 2),  # 万元
                    "unlock_in_3m": code in unlock_codes,
                    "low60": None, "high60": None,
                    "ma5": None, "ma10": None, "ma20": None, "vol_ma5": None,
                    # 条件 B（通达信公式）所需字段
                    "hhv250": None, "llv250": None,
                    "newdt_bars": None, "volup3d": False,
                })

            # 3) 技术字段：条件 B 不依赖资金流，故对全部市值<200亿的候选取K线，控制请求量
            shortlist = [s for s in base if 0 < s["market_cap_yi"] < 200][:60]
            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = {pool.submit(self._screen_technicals, s["code"]): s for s in shortlist}
                for future in as_completed(futures):
                    target = futures[future]
                    try:
                        tech = future.result()
                    except Exception:
                        tech = None
                    if tech:
                        target.update(tech)
            return base

        result = safe_live(live, lambda: self.samples.get("screening_universe", []))
        source = realtime.SOURCE_LABEL.get(realtime.realtime_source_hint(), "实时数据源")
        result.note = (result.note + "；" if result.note else "") + f"行情解析源：{source}"
        return result

    @staticmethod
    def _unlock_codes() -> set:
        """未来 90 天内存在解禁的股票代码集合。取不到时返回空集合（不代表无解禁）。"""
        from datetime import date, timedelta
        today = date.today()
        end = today + timedelta(days=90)
        codes = set()
        try:
            payload = get_json(
                "https://datacenter-web.eastmoney.com/api/data/v1/get",
                params={
                    "reportName": "RPT_LIFT_STAGE",
                    "columns": "SECURITY_CODE,FREE_DATE",
                    "pageNumber": 1, "pageSize": 500,
                    "sortColumns": "FREE_DATE", "sortTypes": 1,
                    "filter": f"(FREE_DATE>='{today.isoformat()}')(FREE_DATE<='{end.isoformat()}')",
                },
                timeout=8, retries=1,
            )
            rows = ((payload or {}).get("result") or {}).get("data") or []
            for r in rows:
                codes.add(str(r.get("SECURITY_CODE", "")))
        except Exception:  # noqa: BLE001
            pass
        return codes

    @staticmethod
    def _screen_technicals(code: str) -> Dict[str, Any] | None:
        """取 260 日日 K，计算条件 A 的均线/3月位置与条件 B 的 250日/新多头/放量字段。"""
        rows, _src = realtime.kline(code, 260)
        closes = [_f(r.get("close")) for r in rows if _f(r.get("close")) > 0]
        if len(closes) < 60:
            return None
        vol = [_f(r.get("volume")) for r in rows[-260:]]
        # K线按时间升序（realtime 层来自 tdx/wind/eastmoney 均为旧→新）
        hhv250 = round(max(closes[-250:]), 3)
        llv250 = round(min(closes[-250:]), 3)
        vol_ma5 = round(sum(vol[-5:]) / 5, 2) if len(vol) >= 5 else None

        # 条件 B: newdt —— BARSLAST(NOT DT)。DT=MA5>MA10>MA20；
        # 逐日回溯，找最近一根「非多头排列」距今的周期数（今天不满足记 0）。
        newdt_bars: int | None = None
        if len(closes) >= 20:
            last_not_dt = None
            for i in range(20, len(closes) + 1):
                w = closes[:i]
                ma5_i = sum(w[-5:]) / 5
                ma10_i = sum(w[-10:]) / 10
                ma20_i = sum(w[-20:]) / 20
                if not (ma5_i > ma10_i > ma20_i):
                    last_not_dt = i
            # 距今周期数 = 总长度 - 最近非DT位置的结束索引
            # 从未取反（一直多头）按大值处理，符合 BARSLAST 语义：不是"新形成"
            newdt_bars = 999 if last_not_dt is None else (len(closes) - last_not_dt)

        # 条件 B: volup —— 最近 3 日存在 V > MA(V,5)*2 且 V > 前一日 V
        volup3d = False
        if len(vol) >= 6:
            for i in range(len(vol) - 3, len(vol)):
                ma5v = sum(vol[i - 4:i + 1]) / 5
                if vol[i] > ma5v * 2 and vol[i] > vol[i - 1]:
                    volup3d = True
                    break

        return {
            "ma5": round(sum(closes[-5:]) / 5, 3),
            "ma10": round(sum(closes[-10:]) / 10, 3),
            "ma20": round(sum(closes[-20:]) / 20, 3),
            "low60": round(min(closes[-60:]), 3),
            "high60": round(max(closes[-60:]), 3),
            "vol_ma5": vol_ma5,
            "hhv250": hhv250,
            "llv250": llv250,
            "newdt_bars": newdt_bars,
            "volup3d": volup3d,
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
