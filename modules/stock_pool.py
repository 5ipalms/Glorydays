"""选股池：事件/基本面/估值/资金/技术五维打分，给出下一交易日 Top5 与主线判断。"""
from __future__ import annotations

from flask import (
    Blueprint, current_app, flash, redirect, render_template, url_for,
)

from common.app_factory import sample_notes
from common.news_tagger import sector_sentiment
from common.scoring import score_universe
from common.storage import record_recommendations

bp = Blueprint("stock_pool", __name__)


def _build_score():
    market = current_app.config["MARKET"]
    candidates = market.candidates()
    sector_result = market.sectors()
    sector_pct = {
        str(s.get("name")): float(s.get("pct") or 0)
        for s in sector_result.data
    }
    domestic = market.news("domestic")
    international = market.news("international")
    sentiment = sector_sentiment(domestic.data + international.data)
    scored = score_universe(candidates.data, sector_pct, sentiment)
    notes = sample_notes(candidates, sector_result, domestic, international)
    return scored, candidates, notes


@bp.route("/pool")
def index():
    scored, _candidates, notes = _build_score()
    return render_template(
        "stock_pool.html",
        active="stock_pool.index",
        title="选股池",
        scored=scored,
        notes=notes,
    )


@bp.route("/pool/record", methods=["POST"])
def record():
    scored, _candidates, _notes = _build_score()
    market_key = current_app.config["MARKET_KEY"]
    added = record_recommendations(market_key, scored.get("top5", []))
    if added:
        flash(f"已记录 {added} 条推荐，可在复盘迭代中跟踪结果")
    else:
        flash("今日推荐已记录过，未重复写入")
    return redirect(url_for("stock_pool.index"))
