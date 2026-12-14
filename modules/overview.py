"""今日概览：指数行情 + 市场宽度。A 股看涨跌家数/涨停跌停，美股看大涨大跌。"""
from __future__ import annotations

from flask import Blueprint, current_app, render_template

from common.app_factory import sample_notes

bp = Blueprint("overview", __name__)


@bp.route("/")
@bp.route("/overview")
def index():
    market = current_app.config["MARKET"]
    indices = market.indices()
    breadth = market.breadth()
    return render_template(
        "overview.html",
        active="overview.index",
        title="今日概览",
        indices=indices.data,
        breadth=breadth.data,
        notes=sample_notes(indices, breadth),
    )
