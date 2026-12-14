"""风控中心：聚合市场波动、宽度、板块集中度、技术超买与估值风险。"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List

from flask import Blueprint, current_app, render_template

from common.app_factory import sample_notes
from common.news_tagger import sector_sentiment
from common.scoring import score_universe

bp = Blueprint("risk_center", __name__)


def _mean(values: List[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _level(value: float, low: float, high: float) -> str:
    return "高" if value >= high else ("中" if value >= low else "低")


@bp.route("/risk")
def index():
    market = current_app.config["MARKET"]
    indices = market.indices()
    breadth = market.breadth()
    sectors = market.sectors()
    candidates = market.candidates()
    domestic = market.news("domestic")
    international = market.news("international")

    sector_pct = {str(s.get("name")): float(s.get("pct") or 0) for s in sectors.data}
    sentiment = sector_sentiment(domestic.data + international.data)
    scored = score_universe(candidates.data, sector_pct, sentiment)
    top5 = scored.get("top5", [])

    all_indices = indices.data
    avg_abs_pct = _mean([abs(float(i.get("pct") or 0)) for i in all_indices])
    volatility_level = _level(avg_abs_pct, 1.0, 2.0)

    breadth_data = breadth.data or {}
    up = breadth_data.get("up")
    down = breadth_data.get("down")
    if up is None:
        up = len(breadth_data.get("gainers", []))
        down = len(breadth_data.get("losers", []))
    total_breadth = (up or 0) + (down or 0)
    weak_ratio = (down or 0) / total_breadth if total_breadth else 0.5
    breadth_level = _level(weak_ratio, 0.45, 0.65)

    sector_counter = Counter(str(s.get("sector") or "其他") for s in top5)
    concentration = max(sector_counter.values()) / len(top5) * 100 if top5 else 0.0
    concentration_level = _level(concentration, 40, 60)

    rsis = [float(s.get("rsi") or 50) for s in top5]
    avg_rsi = _mean(rsis)
    rsi_level = _level(avg_rsi, 65, 75)

    high_pe = sum(
        1 for s in candidates.data
        if (float(s.get("pe") or 0) > 80 or not s.get("pe"))
    )
    valuation_ratio = high_pe / len(candidates.data) * 100 if candidates.data else 0.0
    valuation_level = _level(valuation_ratio, 30, 50)

    items: List[Dict[str, Any]] = [
        {
            "name": "市场波动",
            "value": f"主要指数平均绝对涨跌 {avg_abs_pct:.2f}%",
            "level": volatility_level,
            "note": "指数波动越大，短线仓位越应保守",
        },
        {
            "name": "市场宽度",
            "value": f"下跌占比 {weak_ratio * 100:.1f}%（涨 {up} / 跌 {down}）",
            "level": breadth_level,
            "note": "下跌家数占比高说明赚钱效应偏弱",
        },
        {
            "name": "板块集中度",
            "value": f"Top5 中第一大板块占比 {concentration:.0f}%",
            "level": concentration_level,
            "note": "过度集中于单一板块会放大回撤",
        },
        {
            "name": "技术超买",
            "value": f"Top5 平均 RSI {avg_rsi:.1f}",
            "level": rsi_level,
            "note": "RSI 高于 70 提示短线过热风险",
        },
        {
            "name": "估值风险",
            "value": f"候选池中高估值/缺估值标的占 {valuation_ratio:.0f}%",
            "level": valuation_level,
            "note": "高估值对业绩不及预期更敏感",
        },
    ]
    weights = {"低": 0, "中": 1, "高": 2}
    score = _mean([weights[i["level"]] for i in items])
    overall = "高风险" if score >= 1.5 else ("中等风险" if score >= 0.8 else "低风险")
    suggestions = {
        "高风险": "降低总仓位，优先低估值与现金流稳定的标的，严格执行止损。",
        "中等风险": "控制单一板块暴露，分批建仓，保留现金应对波动。",
        "低风险": "可按计划分批布局，仍需跟踪事件面变化。",
    }[overall]

    return render_template(
        "risk_center.html",
        active="risk_center.index",
        title="风控中心",
        items=items,
        overall=overall,
        suggestions=suggestions,
        notes=sample_notes(indices, breadth, sectors, candidates, domestic, international),
    )
