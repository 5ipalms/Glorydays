"""应用工厂：同一个代码库按 market 参数生成 A 股版或美股版。"""
from __future__ import annotations

from typing import Any, List

from flask import Flask, request

from markets.a_share import AShareMarket
from markets.us_stock import USStockMarket

NAV = [
    ("overview.index", "今日概览"),
    ("global_news.index", "全球资讯"),
    ("sector_heat.index", "板块热力"),
    ("stock_pool.index", "选股池"),
    ("deep_research.index", "深度调研"),
    ("risk_center.index", "风控中心"),
    ("review.index", "复盘迭代"),
]

MARKETS = {
    "a_share": AShareMarket,
    "us_stock": USStockMarket,
}


def sample_notes(*results: Any) -> List[str]:
    """汇总页面中所有样例数据提示，供顶部横幅展示。"""
    notes = []
    for result in results:
        if getattr(result, "is_sample", False):
            note = getattr(result, "note", "") or "样例数据"
            if note not in notes:
                notes.append(note)
    return notes


def create_app(market_key: str = "a_share") -> Flask:
    if market_key not in MARKETS:
        raise ValueError(f"未知市场: {market_key}")
    market = MARKETS[market_key]()

    # root_path 为 common/ 目录，模板与静态资源也放在该目录下
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config["MARKET"] = market
    app.config["MARKET_KEY"] = market_key
    app.secret_key = "market-radar-local-only"

    def trend(value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return "flat"
        return "up" if number > 0 else ("down" if number < 0 else "flat")

    def signed(value, digits=2):
        try:
            return f"{float(value):+.{digits}f}"
        except (TypeError, ValueError):
            return "-"

    app.jinja_env.filters["trend"] = trend
    app.jinja_env.filters["signed"] = signed

    from modules import (
        deep_research, global_news, overview, risk_center,
        review, sector_heat, stock_pool,
    )

    for blueprint in (
        overview.bp, global_news.bp, sector_heat.bp, stock_pool.bp,
        deep_research.bp, risk_center.bp, review.bp,
    ):
        app.register_blueprint(blueprint)

    @app.context_processor
    def inject_globals():
        # 主题：?theme=dark 切深色，其余为默认荷绿浅色。
        # 通过 URL 参数传递，便于两个标签页并排对比、且链接可分享。
        theme = "dark" if request.args.get("theme", "").lower() == "dark" else "light"
        return {
            "market": market,
            "market_key": market_key,
            "nav": NAV,
            "theme": theme,
        }

    @app.errorhandler(404)
    def not_found(_error):
        return "页面不存在", 404

    return app
