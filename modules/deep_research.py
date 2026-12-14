"""深度调研：买入参考、止损位、目标位与打分拆解。"""
from __future__ import annotations

from flask import Blueprint, current_app, render_template, request

from common.app_factory import sample_notes
from common.scoring import LABELS, trade_levels

bp = Blueprint("deep_research", __name__)


@bp.route("/research")
def index():
    market = current_app.config["MARKET"]
    candidates = market.candidates()
    rows = []
    for stock in candidates.data:
        levels = trade_levels(float(stock.get("price") or 0), stock)
        rows.append({"stock": stock, "levels": levels})
    return render_template(
        "deep_research.html",
        active="deep_research.index",
        title="深度调研",
        rows=rows,
        labels=LABELS,
        notes=sample_notes(candidates),
    )


@bp.route("/research/<code>")
def detail(code: str):
    market = current_app.config["MARKET"]
    candidates = market.candidates()
    stock = next((s for s in candidates.data if str(s.get("code")) == code), None)
    quote = market.quote(code)
    if quote:
        stock = dict(stock or {"code": code, "name": code})
        stock["price"] = quote["price"]
        stock["pct"] = quote["pct"]
    levels = trade_levels(float((stock or {}).get("price") or 0), stock or {})
    return render_template(
        "research_detail.html",
        active="deep_research.index",
        title=f"深度调研 · {code}",
        stock=stock,
        levels=levels,
        labels=LABELS,
        notes=sample_notes(candidates),
    )
