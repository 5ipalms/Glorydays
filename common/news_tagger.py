"""资讯分类、情绪标注与板块关联（纯关键词规则，无外部依赖）。

- 分类：时政 / 金融 / 科技 / 军事
- 情绪：利好 / 利空 / 中性
- 板块关联：把新闻映射到细分板块，供事件影响维度打分使用
规则可解释、可调整；标注结果不等于事实判断。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    "军事": ["军事", "国防", "导弹", "北约", "军队", "演习", "武器", "冲突", "战机", "舰艇", "部署", "局势"],
    "科技": ["芯片", "半导体", "集成电路", "人工智能", "AI", "大模型", "算力", "5G", "通信", "云计算", "数据中心", "出口管制", "机器人", "光刻"],
    "金融": ["利率", "降准", "降息", "通胀", "GDP", "工业增加值", "营收", "利润", "股价", "资金", "汇率", "油价", "央行", "美联储", "财政", "税收", "市场", "业绩"],
    "时政": ["国务院", "政策", "会议", "监管", "外交", "部署", "开放", "关税", "会见", "签署", "规划", "通知", "国常会"],
}

BULLISH = ["增长", "上涨", "支持", "减免", "降息", "降准", "扩大", "改善", "突破", "增加", "回升", "便利", "获批", "超预期", "走强", "订单", "支撑", "延续", "提升", "加码"]
BEARISH = ["下跌", "下滑", "限制", "管制", "收紧", "风险", "减少", "亏损", "警告", "冲突", "趋紧", "调查", "制裁", "下降", "压制", "担忧", "放缓"]

SECTOR_KEYWORDS: List[Tuple[str, List[str], str, str]] = [
    # (板块名A股, 关键词, 板块名美股, 说明)
    ("半导体", ["芯片", "半导体", "集成电路", "光刻", "晶圆", "制程", "存储"], "科技", "tech"),
    ("通信设备", ["5G", "通信", "算力", "数据中心", "光模块", "服务器", "云计算", "AI"], "通信服务", "comms"),
    ("电子元件", ["消费电子", "元件", "面板", "传感器"], "科技", "tech"),
    ("电池", ["新能源车", "电动车", "宁德", "动力电池", "锂电", "购置税"], "可选消费", "ev"),
    ("银行", ["银行", "存款", "净息差", "信贷"], "金融", "finance"),
    ("保险", ["保险", "保费"], "金融", "finance"),
    ("证券", ["券商", "证券", "IPO", "注册制"], "金融", "finance"),
    ("医药制造", ["医药", "创新药", "疫苗", "医疗", "生物"], "医疗保健", "health"),
    ("食品饮料", ["白酒", "食品", "饮料", "茅台", "消费"], "必需消费", "consumer"),
    ("房地产", ["房地产", "楼市", "商品房", "地产"], "房地产", "realestate"),
    ("煤炭", ["煤炭", "焦煤", "动力煤"], "能源", "energy"),
    ("有色金属", ["有色", "黄金", "铜", "锂", "稀土"], "原材料", "materials"),
    ("军工", ["国防", "军事", "导弹", "军工", "北约", "战机"], "工业", "defense"),
    ("石油石化", ["原油", "油价", "石油", "天然气"], "能源", "energy"),
]


def classify(title: str) -> str:
    for category, keywords in CATEGORY_KEYWORDS.items():
        if any(k.lower() in title.lower() for k in keywords):
            return category
    return "金融" if any(k in title for k in ["市场", "经济", "资金"]) else "时政"


def sentiment(title: str) -> str:
    bull = sum(1 for k in BULLISH if k in title)
    bear = sum(1 for k in BEARISH if k in title)
    if bull > bear:
        return "利好"
    if bear > bull:
        return "利空"
    return "中性"


def sentiment_value(label: str) -> float:
    return {"利好": 1.0, "利空": -1.0, "中性": 0.0}.get(label, 0.0)


def related_sectors(title: str, market: str = "a_share") -> List[str]:
    found: List[str] = []
    for a_name, keywords, us_name, _ in SECTOR_KEYWORDS:
        if any(k.lower() in title.lower() for k in keywords):
            found.append(a_name if market == "a_share" else us_name)
    return list(dict.fromkeys(found))[:3]


FOREIGN_MARKERS = [
    "美联储", "美国", "北约", "欧洲", "欧盟", "日本", "韩国", "国际", "全球",
    "海外", "俄", "乌克兰", "以色列", "伊朗", "联合国", "OPEC", "华尔街",
]


def scope_of(title: str) -> str:
    """把实时快讯粗分为国内版 / 国外版。"""
    return "international" if any(k in title for k in FOREIGN_MARKERS) else "domestic"


def tag_news(items: List[Dict[str, Any]], market: str = "a_share") -> List[Dict[str, Any]]:
    tagged = []
    for item in items:
        title = str(item.get("title") or "")
        row = dict(item)
        row["category"] = classify(title)
        row["sentiment"] = sentiment(title)
        row["sectors"] = related_sectors(title, market)
        tagged.append(row)
    return tagged


def sector_sentiment(tagged: List[Dict[str, Any]]) -> Dict[str, float]:
    """聚合每个板块的净情绪：-1 ~ +1。"""
    scores: Dict[str, List[float]] = {}
    for item in tagged:
        value = sentiment_value(item.get("sentiment", "中性"))
        for sector in item.get("sectors", []):
            scores.setdefault(sector, []).append(value)
    return {
        sector: round(sum(values) / len(values), 3)
        for sector, values in scores.items()
    }
