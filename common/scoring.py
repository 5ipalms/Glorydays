"""自实现五维打分模型（不依赖 Wind / 付费账号）。

五个维度：
1. 事件影响 event      —— 板块动量 + 资讯利好/利空对该板块的映射
2. 基本面   fundamental —— ROE、营收增速、净利润增速
3. 估值     valuation    —— PE / PB 在候选池中的分位（越低越优）
4. 资金     capital      —— 主力净流入在候选池中的分位
5. 技术     technical    —— 均线排列、RSI、距阶段高点、当日动量

每个维度 0~100 分，缺失字段按中性 50 分处理；总分 = 各维度按权重加权。
所有分数为规则化打分，仅用于量化比较，不构成投资建议。
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

DIMENSIONS: List[Tuple[str, str, float]] = [
    ("event", "事件影响", 0.20),
    ("fundamental", "基本面", 0.20),
    ("valuation", "估值", 0.20),
    ("capital", "资金", 0.20),
    ("technical", "技术", 0.20),
]
WEIGHTS = {key: weight for key, _, weight in DIMENSIONS}
LABELS = {key: label for key, label, _ in DIMENSIONS}


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _num(value: Any, default: float | None = None) -> float | None:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _scale(value: float | None, low: float, high: float, default: float = 50.0) -> float:
    if value is None:
        return default
    return clamp((value - low) / (high - low) * 100.0)


def _percentile_rank(values: List[float]) -> List[float]:
    """返回每个值在序列中的百分位（0~100），值越大分越高。"""
    if not values:
        return []
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    n = len(order)
    for pos, idx in enumerate(order):
        ranks[idx] = pos / (n - 1) * 100.0 if n > 1 else 50.0
    return ranks


def _event_score(stock: Dict[str, Any], sector_pct: Dict[str, float],
                 sector_sentiment: Dict[str, float]) -> float:
    sector = str(stock.get("sector") or "")
    momentum = _num(sector_pct.get(sector), 0.0) or 0.0
    sentiment = _num(sector_sentiment.get(sector), 0.0) or 0.0
    return clamp(50.0 + momentum * 7.0 + sentiment * 12.0)


def _fundamental_score(stock: Dict[str, Any]) -> float:
    parts = [
        _scale(_num(stock.get("roe")), 0, 30),
        _scale(_num(stock.get("rev_growth")), -20, 60),
        _scale(_num(stock.get("profit_growth")), -30, 100),
    ]
    available = [p for p in parts if p is not None]
    return sum(available) / len(available) if available else 50.0


def _valuation_score(pe_ranks: List[float], pb_ranks: List[float], index: int) -> float:
    # 估值越低分越高，因此用 100 - 分位
    pe = pe_ranks[index] if index < len(pe_ranks) else 50.0
    pb = pb_ranks[index] if index < len(pb_ranks) else 50.0
    return clamp(100.0 - (pe * 0.6 + pb * 0.4))


def _technical_score(stock: Dict[str, Any]) -> float:
    ma5 = _num(stock.get("ma5"))
    ma20 = _num(stock.get("ma20"))
    rsi = _num(stock.get("rsi"), 50.0) or 50.0
    dist = _num(stock.get("dist_high"), 10.0) or 10.0
    pct = _num(stock.get("pct"), 0.0) or 0.0

    score = 50.0
    if ma5 is not None and ma20 is not None:
        score += 10.0 if ma5 > ma20 else -10.0
    if rsi >= 80:
        score -= 12.0
    elif rsi >= 50:
        score += 8.0
    elif rsi < 30:
        score -= 6.0
    score += clamp(15.0 - dist * 1.5, -10.0, 15.0)
    score += clamp(pct * 2.0, -10.0, 10.0)
    return clamp(score)


def score_universe(
    candidates: List[Dict[str, Any]],
    sector_pct: Dict[str, float] | None = None,
    sector_sentiment: Dict[str, float] | None = None,
) -> Dict[str, Any]:
    """对候选池打分排序，返回 Top5 与主线判断。"""
    sector_pct = sector_pct or {}
    sector_sentiment = sector_sentiment or {}
    if not candidates:
        return {"ranked": [], "top5": [], "main_line": None, "weights": WEIGHTS, "labels": LABELS}

    pe_values = [_num(c.get("pe"), 999.0) or 999.0 for c in candidates]
    pb_values = [_num(c.get("pb"), 99.0) or 99.0 for c in candidates]
    # PE/PB 为负代表亏损，按最差分位处理
    pe_values = [999.0 if v <= 0 else v for v in pe_values]
    pb_values = [99.0 if v <= 0 else v for v in pb_values]
    pe_ranks = _percentile_rank(pe_values)
    pb_ranks = _percentile_rank(pb_values)
    inflow_values = [_num(c.get("main_inflow"), 0.0) or 0.0 for c in candidates]
    capital_ranks = _percentile_rank(inflow_values)

    ranked = []
    for i, stock in enumerate(candidates):
        scores = {
            "event": round(_event_score(stock, sector_pct, sector_sentiment), 1),
            "fundamental": round(_fundamental_score(stock), 1),
            "valuation": round(_valuation_score(pe_ranks, pb_ranks, i), 1),
            "capital": round(capital_ranks[i], 1),
            "technical": round(_technical_score(stock), 1),
        }
        total = round(sum(scores[k] * WEIGHTS[k] for k, _, _ in DIMENSIONS), 1)
        item = dict(stock)
        item["scores"] = scores
        item["total"] = total
        ranked.append(item)

    ranked.sort(key=lambda x: x["total"], reverse=True)
    top5 = ranked[:5]

    # 主线判断：Top5 中出现最多的板块，结合板块动量与资讯情绪
    sector_count: Dict[str, int] = {}
    for item in top5:
        sector = str(item.get("sector") or "其他")
        sector_count[sector] = sector_count.get(sector, 0) + 1
    main_line = None
    if sector_count:
        lead_sector = max(sector_count, key=lambda k: (sector_count[k], sector_pct.get(k, 0)))
        avg_pct = sector_pct.get(lead_sector, 0.0) or 0.0
        sentiment = sector_sentiment.get(lead_sector, 0.0) or 0.0
        if avg_pct > 0 and sentiment >= 0:
            tone = "资金与事件共振，短线主线特征较明确"
        elif avg_pct > 0:
            tone = "板块动量偏强，但事件面存在分歧"
        else:
            tone = "以个股逻辑为主，板块主线尚不清晰"
        main_line = {
            "sector": lead_sector,
            "count": sector_count[lead_sector],
            "sector_pct": round(float(avg_pct), 2),
            "sentiment": round(float(sentiment), 2),
            "tone": tone,
        }

    return {
        "ranked": ranked,
        "top5": top5,
        "main_line": main_line,
        "weights": WEIGHTS,
        "labels": LABELS,
        "dimensions": [{"key": k, "label": label, "weight": w} for k, label, w in DIMENSIONS],
    }


def trade_levels(price: float, technical: Dict[str, Any] | None = None) -> Dict[str, float]:
    """给出买入参考、止损、目标位（基于均线与固定百分比的规则化参考）。"""
    technical = technical or {}
    ma20 = _num(technical.get("ma20"))
    reference = min(price, ma20 * 1.01) if ma20 else price * 0.98
    stop = reference * 0.93
    target = reference * 1.15
    return {
        "buy": round(reference, 2),
        "stop": round(stop, 2),
        "target": round(target, 2),
        "risk_reward": round((target - reference) / max(reference - stop, 0.01), 2),
    }
