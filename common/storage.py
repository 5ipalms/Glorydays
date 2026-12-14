"""复盘迭代存储：把推荐记录与后续结果落到本地 JSON 文件。

不依赖数据库，开箱即用；文件位于 data/review_store.json（已加入 .gitignore）。
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

from .scoring import trade_levels

STORE_PATH = Path(__file__).resolve().parent.parent / "data" / "review_store.json"
_lock = threading.Lock()


def _load() -> List[Dict[str, Any]]:
    if not STORE_PATH.exists():
        return []
    try:
        with STORE_PATH.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (ValueError, OSError):
        return []


def _save(records: List[Dict[str, Any]]) -> None:
    STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with STORE_PATH.open("w", encoding="utf-8") as fh:
        json.dump(records, fh, ensure_ascii=False, indent=2)


def list_records(market: str | None = None) -> List[Dict[str, Any]]:
    records = _load()
    if market:
        records = [r for r in records if r.get("market") == market]
    return sorted(records, key=lambda r: (r.get("date", ""), r.get("id", "")), reverse=True)


def record_recommendations(market: str, items: List[Dict[str, Any]], trade_date: str | None = None) -> int:
    """记录一次推荐（Top5），返回新增条数。同一天同一标的只记录一次。"""
    trade_date = trade_date or datetime.now().strftime("%Y-%m-%d")
    with _lock:
        records = _load()
        existing = {(r.get("market"), r.get("date"), r.get("code")) for r in records}
        added = 0
        for item in items:
            code = str(item.get("code") or "")
            if not code or (market, trade_date, code) in existing:
                continue
            price = float(item.get("price") or 0)
            levels = trade_levels(price, item)
            records.append({
                "id": f"{trade_date}-{market}-{code}",
                "market": market,
                "date": trade_date,
                "code": code,
                "name": item.get("name", ""),
                "sector": item.get("sector", ""),
                "total": item.get("total"),
                "score_detail": item.get("scores", {}),
                "price_at_record": price,
                "buy": levels["buy"],
                "stop": levels["stop"],
                "target": levels["target"],
                "latest_price": None,
                "checked_at": None,
                "pnl_pct": None,
                "status": "待跟踪",
                "note": "",
            })
            added += 1
        _save(records)
        return added


def update_outcomes(market: str, prices: Dict[str, float]) -> int:
    """用最新价格回填推荐结果，返回更新条数。"""
    updated = 0
    with _lock:
        records = _load()
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        for record in records:
            if record.get("market") != market:
                continue
            price = prices.get(str(record.get("code")))
            if price is None:
                continue
            price = float(price)
            buy = float(record.get("buy") or price)
            stop = float(record.get("stop") or 0)
            target = float(record.get("target") or 0)
            record["latest_price"] = price
            record["checked_at"] = now
            record["pnl_pct"] = round((price / buy - 1) * 100, 2) if buy else 0.0
            if target and price >= target:
                record["status"] = "命中目标"
            elif stop and price <= stop:
                record["status"] = "触发止损"
            else:
                record["status"] = "持有中"
            updated += 1
        _save(records)
    return updated


def add_note(record_id: str, note: str) -> bool:
    with _lock:
        records = _load()
        for record in records:
            if record.get("id") == record_id:
                record["note"] = note[:500]
                _save(records)
                return True
    return False


def delete_record(record_id: str) -> bool:
    with _lock:
        records = _load()
        remaining = [r for r in records if r.get("id") != record_id]
        if len(remaining) == len(records):
            return False
        _save(remaining)
        return True


def summary(market: str | None = None) -> Dict[str, Any]:
    records = list_records(market)
    if not records:
        return {"total": 0, "closed": 0, "win": 0, "loss": 0, "win_rate": None, "avg_pnl": None}
    closed = [r for r in records if r.get("status") in ("命中目标", "触发止损")]
    win = sum(1 for r in closed if r["status"] == "命中目标")
    pnls = [r["pnl_pct"] for r in records if r.get("pnl_pct") is not None]
    return {
        "total": len(records),
        "closed": len(closed),
        "win": win,
        "loss": len(closed) - win,
        "win_rate": round(win / len(closed) * 100, 1) if closed else None,
        "avg_pnl": round(sum(pnls) / len(pnls), 2) if pnls else None,
    }
