"""A 股双策略选股筛选器（规则化、可解释、不依赖 Wind 付费能力）。

条件 A —— 用户先前指定的六条件（市值/量能/3月底部/趋势/资金/解禁）：
  1. 总市值 < 200 亿
  2. 当日量能放大（量比 ≥ 1.2，或无量比时用 当日量/5日均量 ≥ 1.3）
  3. 价格处于 3 个月（60 交易日）内底部（区间位置 ≤ 30%）
  4. 趋势即将转入多头排列（MA5 上穿 MA10，且 MA10 仍在 MA20 附近待跟随）
  5. 多头资金净流入为正，最终按净流入排序取前五名
  6. 未来 3 个月无解禁股

条件 B —— 用户提供的通达信公式（腰斩 + 250日底部 + 新多头排列 + 放量）：
  MA5:=MA(C,5); MA10:=MA(C,10); MA20:=MA(C,20);
  DT:=MA5>MA10 AND MA10>MA20;
  NEWDT:=DT AND BARSLAST(NOT DT)<=3;                       { 多头排列为近3日内新形成 }
  DIED:=(HHV(H,250)-C)/HHV(H,250)*100>=50;                 { 较250日最高价跌幅≥50% }
  POS:=(C-LLV(L,250))/(HHV(H,250)-LLV(L,250)+0.0001)*100;
  LOWP0S:=POS<35;                                          { 处于250日区间底部35% }
  VOLUP:=EXISTS(V>MA(V,5)*2 AND V>REF(V,1),3);             { 近3日存在放量 }
  XG:NEWDT AND DIED AND LOWP0S AND VOLUP;

每只股票输出 tag：AB（两者都命中） / A（仅条件A） / B（仅条件B） / None（均未命中）。
判定只使用传入的真实字段；缺失字段一律按“未命中/未知”处理，绝不臆造数值。
"""
from __future__ import annotations

from typing import Any, Dict, List

# ---------------- 条件 A ----------------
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

# ---------------- 条件 B ----------------
RULES_B = [
    {"key": "newdt", "label": "NEWDT", "detail": "MA5>MA10>MA20，且多头排列为近 3 日内新形成（上次取反≤3日）"},
    {"key": "died", "label": "DIED", "detail": "(250日最高价 − 现价)/250日最高价 ×100 ≥ 50（腰斩）"},
    {"key": "lowpos", "label": "LOWP0S", "detail": "POS=(现价−250日低)/(250日高−250日低)×100 < 35"},
    {"key": "volup", "label": "VOLUP", "detail": "最近 3 日内存在：成交量 > 5日均量×2 且 量 > 前一日量"},
]
RULE_KEYS_B = [r["key"] for r in RULES_B]
DIED_MIN = 50.0        # 跌幅百分比阈值
LOWP0S_MAX = 35.0      # 250日区间位置阈值
NEWDT_BARS_MAX = 3     # 上次取反距今天数阈值
VOLUP_WINDOW = 3       # 放量回溯窗口


def _num(v: Any, default: float | None = None) -> float | None:
    try:
        if v is None or v == "" or v == "-":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def evaluate_a(stock: Dict[str, Any]) -> Dict[str, Any]:
    """对单只股票逐条判定条件 A 的六条件。"""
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

    c_cap = cap is not None and 0 < cap < CAP_LIMIT_YI
    if vr is not None:
        c_vol = vr >= VOLUME_RATIO_MIN
    elif vol is not None and vol5:
        c_vol = vol / vol5 >= VOLUME_MA_MIN
    else:
        c_vol = False
    pos = None
    if price is not None and low60 is not None and high60 is not None and high60 > low60:
        pos = (price - low60) / (high60 - low60)
        c_bottom = pos <= BOTTOM_POS_MAX
    else:
        c_bottom = False
    if ma5 is not None and ma10 is not None and ma10 > 0:
        c_trend = ma5 >= ma10
        if ma20 is not None and ma20 > 0:
            c_trend = c_trend and abs(ma10 - ma20) / ma20 <= TREND_GAP_MAX
    else:
        c_trend = False
    c_capital = inflow > 0
    c_unlock = unlock is False

    hits = {
        "market_cap": c_cap, "volume": c_vol, "bottom": c_bottom,
        "trend": c_trend, "capital": c_capital, "unlock": c_unlock,
    }
    return {
        "a_hits": hits,
        "a_hit_count": sum(1 for v in hits.values() if v),
        "a_passed": all(hits.values()),
        "bottom_pos": round(pos * 100, 1) if pos is not None else None,
        "market_cap_yi": round(cap, 2) if cap is not None else None,
        "main_inflow": round(inflow, 2),
    }


def evaluate_b(stock: Dict[str, Any]) -> Dict[str, Any]:
    """按通达信公式判定条件 B 的四个子条件。"""
    price = _num(stock.get("price"))
    ma5 = _num(stock.get("ma5"))
    ma10 = _num(stock.get("ma10"))
    ma20 = _num(stock.get("ma20"))
    hhv250 = _num(stock.get("hhv250"))
    llv250 = _num(stock.get("llv250"))
    bars = _num(stock.get("newdt_bars"))
    volup3d = stock.get("volup3d")

    # DT: 完全多头排列
    dt = ma5 is not None and ma10 is not None and ma20 is not None and (ma5 > ma10 > ma20)
    # NEWDT: DT 且 上次取反距今 ≤ 3 日（bars=None 表示从未取反或数据不足 → 不算新形成）
    c_newdt = bool(dt and bars is not None and 0 <= bars <= NEWDT_BARS_MAX)
    # DIED: 较 250 日最高价跌幅 ≥ 50%
    died_pct = None
    if price is not None and hhv250 is not None and hhv250 > 0:
        died_pct = (hhv250 - price) / hhv250 * 100
    c_died = died_pct is not None and died_pct >= DIED_MIN
    # POS / LOWP0S: 250 日区间位置 < 35
    pos250 = None
    if price is not None and hhv250 is not None and llv250 is not None:
        pos250 = (price - llv250) / (hhv250 - llv250 + 0.0001) * 100
    c_lowpos = pos250 is not None and pos250 < LOWP0S_MAX
    # VOLUP: 近 3 日存在放量（由实时层/样例按成交量序列预计算）
    c_volup = volup3d is True

    hits = {
        "newdt": c_newdt, "died": c_died,
        "lowpos": c_lowpos, "volup": c_volup,
    }
    return {
        "b_hits": hits,
        "b_hit_count": sum(1 for v in hits.values() if v),
        "b_passed": all(hits.values()),
        "died_pct": round(died_pct, 1) if died_pct is not None else None,
        "pos250": round(pos250, 1) if pos250 is not None else None,
        "newdt_bars": int(bars) if bars is not None else None,
        "dt": dt,
    }


def evaluate(stock: Dict[str, Any]) -> Dict[str, Any]:
    """综合评估：合并条件 A、B 判定并给出命中标签 tag。

    tag: 'AB'（都命中）/ 'A'（仅A）/ 'B'（仅B）/ None（均未命中）。
    同时保留 hits / hit_count / passed 作为条件 A 的兼容别名。
    """
    item = dict(stock)
    a = evaluate_a(item)
    b = evaluate_b(item)
    item.update(a)
    item.update(b)
    # 兼容旧字段（模板/旧脚本按条件 A 使用）
    item["hits"] = a["a_hits"]
    item["hit_count"] = a["a_hit_count"]
    item["passed"] = a["a_passed"]
    if a["a_passed"] and b["b_passed"]:
        item["tag"] = "AB"
    elif a["a_passed"]:
        item["tag"] = "A"
    elif b["b_passed"]:
        item["tag"] = "B"
    else:
        item["tag"] = None
    return item


_TAG_WEIGHT = {"AB": 3, "A": 2, "B": 1, None: 0}


def screen(candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """执行双策略筛选，返回命中 A 或 B 的股票并标注标签。

    排序：AB 优先于 A 优先于 B；同标签内按主力净流入降序。top5 取前五。
    """
    evaluated = [evaluate(s) for s in candidates]
    selected = [s for s in evaluated if s["tag"] is not None]
    selected.sort(
        key=lambda x: (_TAG_WEIGHT.get(x["tag"], 0), x.get("main_inflow") or 0),
        reverse=True,
    )
    # 临界候选：A 命中 5 条或 B 命中 3 条但未达完全命中，用于不足 5 只时展示
    near = [
        s for s in evaluated
        if s["tag"] is None and (s["a_hit_count"] >= 5 or s["b_hit_count"] >= 3)
    ]
    near.sort(
        key=lambda x: (x["a_hit_count"] + x["b_hit_count"], x.get("main_inflow") or 0),
        reverse=True,
    )
    return {
        "rules": RULES,
        "rules_b": RULES_B,
        "total_screened": len(evaluated),
        "a_count": sum(1 for s in evaluated if s["a_passed"]),
        "b_count": sum(1 for s in evaluated if s["b_passed"]),
        "ab_count": sum(1 for s in evaluated if s["tag"] == "AB"),
        "hit_count": len(selected),
        "passed_count": len(selected),  # 兼容旧模板字段
        "top5": selected[:5],
        "near_miss": near[:5],
        "relaxed": len(selected) < 5,
    }
