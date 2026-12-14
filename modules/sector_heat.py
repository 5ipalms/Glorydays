"""板块热力：行业涨跌排行，点进去查看成分股与板块内占比。"""
from __future__ import annotations

from flask import Blueprint, current_app, render_template

from common.app_factory import sample_notes

bp = Blueprint("sector_heat", __name__)


@bp.route("/sectors")
def index():
    market = current_app.config["MARKET"]
    result = market.sectors()
    sectors = result.data
    total_turnover = sum(float(s.get("turnover_yi") or 0) for s in sectors) or 1.0
    for sector in sectors:
        sector["share"] = round(float(sector.get("turnover_yi") or 0) / total_turnover * 100, 2)
    return render_template(
        "sector_heat.html",
        active="sector_heat.index",
        title="板块热力",
        sectors=sectors,
        notes=sample_notes(result),
    )


@bp.route("/sectors/<code>")
def detail(code: str):
    market = current_app.config["MARKET"]
    all_sectors = market.sectors().data
    current = next((s for s in all_sectors if str(s.get("code")) == code), None)
    result = market.sector_constituents(code)
    return render_template(
        "sector_detail.html",
        active="sector_heat.index",
        title=f"板块详情 · {current.get('name', code) if current else code}",
        sector=current,
        code=code,
        constituents=result.data,
        notes=sample_notes(result),
    )
