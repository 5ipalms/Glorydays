"""选股池：A 股为六条件筛选前五名，美股为五维打分层。"""
from __future__ import annotations

from flask import (
    Blueprint, current_app, flash, redirect, render_template, request, url_for,
)

from common.app_factory import sample_notes
from common.news_tagger import sector_sentiment
from common.screener import screen
from common.scoring import score_universe
from common.storage import record_recommendations
from common import realtime

bp = Blueprint("stock_pool", __name__)


def _a_share_screen():
    """A 股：构建候选池 → 六条件筛选 → Top5。"""
    market = current_app.config["MARKET"]
    universe = market.screening_universe()
    result = screen(universe.data)
    # 样例回退时明确标注，不把“无可用源”说成实时数据
    if universe.is_sample:
        result["source"] = "样例数据（实时源不可用，见顶部提示）"
    else:
        result["source"] = realtime.SOURCE_LABEL.get(
            realtime.realtime_source_hint(), "实时数据源"
        )
    result["is_sample"] = universe.is_sample
    return result, universe


def _us_score():
    """美股：沿用五维打分（六条件范围为 A 股专属）。"""
    market = current_app.config["MARKET"]
    candidates = market.candidates()
    sector_result = market.sectors()
    sector_pct = {str(s.get("name")): float(s.get("pct") or 0) for s in sector_result.data}
    domestic = market.news("domestic")
    international = market.news("international")
    sentiment = sector_sentiment(domestic.data + international.data)
    scored = score_universe(candidates.data, sector_pct, sentiment)
    notes = sample_notes(candidates, sector_result, domestic, international)
    return scored, notes


@bp.route("/pool")
def index():
    market_key = current_app.config["MARKET_KEY"]
    if market_key == "a_share":
        result, universe = _a_share_screen()
        return render_template(
            "stock_pool.html",
            active="stock_pool.index",
            title="选股池",
            screen=result,
            notes=sample_notes(universe),
            market_key=market_key,
        )
    scored, notes = _us_score()
    return render_template(
        "stock_pool.html",
        active="stock_pool.index",
        title="选股池",
        scored=scored,
        notes=notes,
        market_key=market_key,
    )


@bp.route("/pool/record", methods=["POST"])
def record():
    market_key = current_app.config["MARKET_KEY"]
    if market_key == "a_share":
        result, _universe = _a_share_screen()
        top5 = result.get("top5", [])
    else:
        scored, _notes = _us_score()
        top5 = scored.get("top5", [])
    added = record_recommendations(market_key, top5)
    if added:
        flash(f"已记录 {added} 条推荐，可在复盘迭代中跟踪结果")
    else:
        flash("今日推荐已记录过，未重复写入")
    theme = request.form.get("theme", "")
    return redirect(url_for("stock_pool.index", theme=theme) if theme else url_for("stock_pool.index"))
