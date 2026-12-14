"""复盘迭代：记录历史推荐，用后续价格回填结果，形成可追踪的闭环。"""
from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from common.app_factory import sample_notes
from common.storage import add_note, delete_record, list_records, summary, update_outcomes

bp = Blueprint("review", __name__)


@bp.route("/review")
def index():
    market = current_app.config["MARKET"]
    key = current_app.config["MARKET_KEY"]
    candidates = market.candidates()
    prices = {
        str(s.get("code")): float(s.get("price"))
        for s in candidates.data if s.get("price")
    }
    update_outcomes(key, prices)
    return render_template(
        "review.html",
        active="review.index",
        title="复盘迭代",
        records=list_records(key),
        stats=summary(key),
        notes=sample_notes(candidates),
    )


@bp.route("/review/note", methods=["POST"])
def note():
    record_id = request.form.get("id", "")
    text = request.form.get("note", "")
    if add_note(record_id, text):
        flash("复盘笔记已保存")
    else:
        flash("未找到该记录")
    theme = request.form.get("theme", "")
    return redirect(url_for("review.index", theme=theme) if theme else url_for("review.index"))


@bp.route("/review/delete", methods=["POST"])
def remove():
    record_id = request.form.get("id", "")
    if delete_record(record_id):
        flash("记录已删除")
    theme = request.form.get("theme", "")
    return redirect(url_for("review.index", theme=theme) if theme else url_for("review.index"))
