"""全球资讯：国内版 / 国外版，按时政/金融/科技/军事分类，标注利好利空并关联板块。"""
from __future__ import annotations

from flask import Blueprint, current_app, render_template, request

from common.app_factory import sample_notes
from common.news_tagger import scope_of, sector_sentiment

bp = Blueprint("global_news", __name__)


@bp.route("/news")
def index():
    market = current_app.config["MARKET"]
    scope = request.args.get("scope", "domestic")
    if scope not in ("domestic", "international"):
        scope = "domestic"

    result = market.news(scope)
    items = result.data
    # 实时快讯为同一信息流，这里按关键词拆成国内版/国外版
    if not result.is_sample:
        filtered = [item for item in items if scope_of(item.get("title", "")) == scope]
        if filtered:
            items = filtered
        else:
            result.note = (result.note + "；未识别到明确地域标签，暂展示全部快讯").strip("；")

    category = request.args.get("category", "全部")
    if category != "全部":
        items = [item for item in items if item.get("category") == category]

    return render_template(
        "global_news.html",
        active="global_news.index",
        title="全球资讯",
        items=items,
        scope=scope,
        category=category,
        categories=["全部", "时政", "金融", "科技", "军事"],
        sentiment_map=sector_sentiment(items),
        notes=sample_notes(result),
    )
