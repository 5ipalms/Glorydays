"""A 股六条件选股筛选器（规则化、可解释、不依赖 Wind 付费能力）。

六条件（用户指定范围）：
  1. 总市值 < 200 亿
  2. 当日量能放大（量比 ≥ 1.2，或无量比时用 当日量/5日均量 ≥ 1.3）
  3. 价格处于 3 个月（60 交易日）内底部（区间位置 ≤ 30%）
  4. 趋势即将转入多头排列（MA5 上穿 MA10，且 MA10 仍在 MA20 附近待跟随）
  5. 多头资金净流入为正，最终按净流入排序取前五名
  6. 未来 3 个月无解禁股

判定只使用传入的真实字段；缺失字段一律按“未命中/未知”处理，绝不臆造数值。
"""
from __future__ import annotations

from typing import Any, Dict, List

RULES = [
    {"key": "market_cap", "label": "市值 < 200 亿", "detail": "总市值低于 200 亿元人民币"},
    {"key": "volume", "label": "当日量能放大", "detail": "量比 ≥ 1.2（或当日量 / 5 日均量 ≥ 1.3）"},
    {"key": "bottom", "label": "价格处于 3 月内底部", "detail": "(现价 − 60 日最低) / (60 日最高 − 60 日最低) ≤ 30%"},
    {"key": "trend", "label": "趋势即将转入多头排列", "detail": "MA5 ≥ MA10，且 MA10 尚未远离 MA20（均线粘合待多头）"},
    {"key": "capital", "label": "多头资金净流入", "detail": "主力资金净流入为正，按净流入额取前五名"},
    {"key": "unlock", "label": "未来 3 月无解禁", "detail": "未来 90 天内无新增限售股解禁"},
]

RULE_KEYS = [r["key"] for r in RULES]
CAP_LIMIT_YI = 200.0
VOLUME_RATIO_MIN = 1.2
VOLUME_MA_MIN = 1.3
BOTTOM_POS_MAX = 0.30
TREND_GAP_MAX = 0.06  # MA10 与 MA20 的相对距离阈值（6%）


def _num(v: Any, default: float | None = None) -> float | None:
    try:
        if v is None or v == "" or v == "-":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def evaluate(stock: Dict[str, Any]) -> Dict[str, Any]:
    """对单只股票逐条判定六条件，返回带 hits / hit_count / passed 的副本。"""
    item = dict(stock)
    cap = _num(item.get("market_cap_yi"))
    vr = _num(item.get("volume_ratio"))
    vol = _num(item.get("volume"))
    vol5 = _num(item.get("vol_ma5"))
    price = _num(item.get("price"))
    low60 = _num(item.get("low60"))
    high60 = _num(item.get("high60"))
    ma5 = _num(item.get("ma5"))
    ma10 = _num(item.get("ma10"))
    ma20 = _num(item.get("ma20"))
    inflow = _num(item.get("main_inflow"), 0.0) or 0.0
    unlock = item.get("unlock_in_3m")

    # 1 市值
    c_cap = cap is not None and 0 < cap < CAP_LIMIT_YI
    # 2 量能：量比优先，其次当日量 / 5 日均量
    if vr is not None:
        c_vol = vr >= VOLUME_RATIO_MIN
    elif vol is not None and vol5:
        c_vol = vol / vol5 >= VOLUME_MA_MIN
    else:
        c_vol = False
    # 3 三个月底部位置
    pos = None
    if price is not None and low60 is not None and high60 is not None and high60 > low60:
        pos = (price - low60) / (high60 - low60)
        c_bottom = pos <= BOTTOM_POS_MAX
    else:
        c_bottom = False
    # 4 趋势即将多头：MA5 ≥ MA10，且 MA10 与 MA20 距离在阈值内（粘合待发散）
    if ma5 is not None and ma10 is not None and ma10 > 0:
        c_trend = ma5 >= ma10
        if ma20 is not None and ma20 > 0:
            c_trend = c_trend and abs(ma10 - ma20) / ma20 <= TREND_GAP_MAX
    else:
        c_trend = False
    # 5 资金净流入为正
    c_capital = inflow > 0
    # 6 未来三个月无解禁：未知按不通过处理
    c_unlock = unlock is False

    hits = {
        "market_cap": c_cap,
        "volume": c_vol,
        "bottom": c_bottom,
        "trend": c_trend,
        "capital": c_capital,
        "unlock": c_unlock,
    }
    item["hits"] = hits
    item["hit_count"] = sum(1 for v in hits.values() if v)
    item["passed"] = all(hits.values())
    item["bottom_pos"] = round(pos * 100, 1) if pos is not None else None
    item["market_cap_yi"] = round(cap, 2) if cap is not None else None
    item["main_inflow"] = round(inflow, 2)
    return item


def screen(candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """执行筛选，返回 fully passed 的 Top5（按主力净流入降序）与临界候选。"""
    evaluated = [evaluate(s) for s in candidates]
    passed = [s for s in evaluated if s["passed"]]
    passed.sort(key=lambda x: x["main_inflow"], reverse=True)
    # 临界候选：命中 5 条但未全中，用于 failed 不足 5 只时展示
    near = [s for s in evaluated if not s["passed"] and s["hit_count"] >= 5]
    near.sort(key=lambda x: (x["hit_count"], x["main_inflow"]), reverse=True)

    return {
        "rules": RULES,
        "total_screened": len(evaluated),
        "passed_count": len(passed),
        "top5": passed[:5],
        "near_miss": near[:5],
        "relaxed": len(passed) < 5,
    }
