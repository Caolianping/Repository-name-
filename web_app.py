# -*- coding: utf-8 -*-
"""
A股卡脖子选股器 — Web可视化服务
启动: python web_app.py
访问: http://localhost:5000
"""

import sys
import os
import json
import logging
from datetime import datetime
from dataclasses import asdict
from typing import Any

from flask import Flask, render_template, jsonify, request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import CONFIG, ScreenerConfig
from data.fetcher import DataFetcher
from screening.stage1_monthly import Stage1Monthly
from screening.stage2_quarterly import Stage2Quarterly
from screening.stage3_bearish import Stage3Bearish
from screening.stage4_monitor import Stage4Monitor, MonitorCard

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

app = Flask(__name__)

# ── 全局状态 ──────────────────────────────────────────────
state = {
    "running": False,
    "stage": 0,           # 当前阶段 0=空闲 1-4=运行中
    "progress": "",       # 进度文本
    "stage1_results": [],
    "stage2_results": [],
    "stage3_results": [],
    "monitor_cards": [],
    "bom_report": [],
    "error": None,
    "last_run": None,
}


# ── 序列化工具 ────────────────────────────────────────────
def _ser_stage1(r):
    return {
        "code": r.stock_code,
        "name": r.stock_name,
        "market_cap": round(r.market_cap, 2),
        "board": r.board,
        "bottleneck_score": r.bottleneck_score,
        "segments": [{"sector": m.sector, "segment": m.segment,
                       "loc_rate": m.localization_rate,
                       "cost_ratio": m.cost_ratio,
                       "expansion": m.expansion_cycle,
                       "monopoly": m.monopoly_level,
                       "leader": m.leader, "score": m.score}
                      for m in r.matched_segments],
        "tags": r.company_tags,
        "pass": r.stage1_pass,
        "reject": r.reject_reasons,
    }


def _ser_stage2(r):
    return {
        "code": r.stock_code,
        "name": r.stock_name,
        "gross_margins": [round(x, 2) for x in r.gross_margin_series],
        "gm_expanding": r.gross_margin_expanding,
        "gm_yoy": round(r.gross_margin_yoy_change, 2),
        "capex_ramp": r.capex_ramping,
        "capex_ratio_change": round(r.capex_revenue_ratio_change, 4),
        "cip_ramp": r.cip_ramping,
        "cip_ratio_change": round(r.cip_asset_ratio_change, 4),
        "placement": r.has_targeted_placement,
        "placement_detail": r.placement_details,
        "report_count": r.report_count,
        "score": r.composite_score,
        "pass": r.stage2_pass,
        "reject": r.reject_reasons,
        "signals": [{"type": s.signal_type, "desc": s.description,
                      "strength": round(s.strength, 4), "positive": s.is_positive}
                     for s in r.signals],
    }


def _ser_stage3(r):
    return {
        "code": r.stock_code,
        "name": r.stock_name,
        "bearish_score": r.bearish_score,
        "cust_concentration": round(r.customer_concentration * 100, 1),
        "top_customer": r.top_customer_name,
        "top_cust_risk": r.top_customer_risk,
        "paths": [{"name": p.path_name, "level": p.risk_level,
                    "evidence": p.evidence, "prob": round(p.probability, 2),
                    "impact": p.impact, "conclusion": p.conclusion}
                   for p in r.paths],
        "pass": r.stage3_pass,
        "risk_summary": r.risk_summary,
    }


def _ser_card(c: MonitorCard):
    return {
        "code": c.stock_code,
        "name": c.stock_name,
        "price": c.current_price,
        "position": c.position_pct,
        "status": c.overall_status,
        "breaker": c.circuit_breaker_triggered,
        "breaker_reason": c.circuit_breaker_reason,
        "assumptions": c.key_assumptions,
        "milestones": [{
            "desc": m.event_desc,
            "quarter": m.expected_quarter,
            "deadline": m.deadline.strftime("%Y-%m-%d"),
            "source": m.confirmation_source,
            "status": m.status,
            "risk": m.risk_level,
            "notes": m.notes,
            "days_left": (m.deadline - datetime.now()).days,
        } for m in c.milestones],
    }


# ── 页面路由 ──────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")


# ── API 路由 ──────────────────────────────────────────────
@app.route("/api/status")
def api_status():
    return jsonify({
        "running": state["running"],
        "stage": state["stage"],
        "progress": state["progress"],
        "last_run": state["last_run"],
        "error": state["error"],
        "counts": {
            "stage1": len([r for r in state["stage1_results"] if r.get("pass")]),
            "stage2": len([r for r in state["stage2_results"] if r.get("pass")]),
            "stage3": len([r for r in state["stage3_results"] if r.get("pass")]),
            "stage4": len(state["monitor_cards"]),
        }
    })


@app.route("/api/bom")
def api_bom():
    return jsonify(state["bom_report"])


@app.route("/api/stage1")
def api_stage1():
    return jsonify(state["stage1_results"])


@app.route("/api/stage2")
def api_stage2():
    return jsonify(state["stage2_results"])


@app.route("/api/stage3")
def api_stage3():
    return jsonify(state["stage3_results"])


@app.route("/api/stage4")
def api_stage4():
    return jsonify(state["monitor_cards"])


@app.route("/api/run", methods=["POST"])
def api_run():
    if state["running"]:
        return jsonify({"ok": False, "msg": "正在运行中，请等待完成"}), 409

    data = request.get_json(silent=True) or {}
    source = data.get("source", "akshare")

    # 在后台线程运行
    import threading
    t = threading.Thread(target=_run_pipeline, args=(source,), daemon=True)
    t.start()
    return jsonify({"ok": True, "msg": "筛选已启动"})


def _run_pipeline(source: str):
    """后台执行四阶段筛选"""
    state["running"] = True
    state["error"] = None
    state["stage1_results"] = []
    state["stage2_results"] = []
    state["stage3_results"] = []
    state["monitor_cards"] = []

    def progress_cb(msg):
        state["progress"] = msg

    try:
        fetcher = DataFetcher(data_source=source, progress_cb=progress_cb)

        # ── BOM报告 ──
        state["stage"] = 0
        state["progress"] = "加载BOM数据..."
        s1_engine = Stage1Monthly(config=CONFIG.stage1, fetcher=fetcher)
        bom_df = s1_engine.generate_bom_report()
        state["bom_report"] = bom_df.fillna("").to_dict(orient="records")

        # ── 阶段一 ──
        state["stage"] = 1
        state["progress"] = "阶段一：月度初筛（BOM逆向拆解）..."
        logger.info("Stage 1 running...")
        s1_results = s1_engine.run()
        state["stage1_results"] = [_ser_stage1(r) for r in s1_results]
        s1_passed = [r for r in s1_results if r.stage1_pass]
        state["progress"] = f"阶段一完成: {len(s1_passed)}/{len(s1_results)} 通过"
        logger.info(f"Stage 1 done: {len(s1_passed)} passed")

        if not s1_passed:
            state["progress"] = "阶段一无通过标的，筛选结束"
            return

        # ── 阶段二 ──
        state["stage"] = 2
        total = len(s1_passed)
        for i, s1 in enumerate(s1_passed):
            state["progress"] = f"阶段二：审计 {s1.stock_code} {s1.stock_name} ({i+1}/{total})..."
        logger.info("Stage 2 running...")
        s2_engine = Stage2Quarterly(config=CONFIG.stage2, fetcher=fetcher)
        s2_results = s2_engine.run(s1_passed)
        state["stage2_results"] = [_ser_stage2(r) for r in s2_results]
        s2_passed = [r for r in s2_results if r.stage2_pass]
        state["progress"] = f"阶段二完成: {len(s2_passed)}/{len(s2_results)} 通过"
        logger.info(f"Stage 2 done: {len(s2_passed)} passed")

        if not s2_passed:
            state["progress"] = "阶段二无通过标的，筛选结束"
            return

        # ── 阶段三 ──
        state["stage"] = 3
        state["progress"] = "阶段三：买前终审（空头路径证伪）..."
        logger.info("Stage 3 running...")
        s3_engine = Stage3Bearish(config=CONFIG.stage3, fetcher=fetcher)
        s3_results = s3_engine.run(s2_passed)
        state["stage3_results"] = [_ser_stage3(r) for r in s3_results]
        s3_passed = [r for r in s3_results if r.stage3_pass]
        state["progress"] = f"阶段三完成: {len(s3_passed)}/{len(s3_results)} 通过"
        logger.info(f"Stage 3 done: {len(s3_passed)} passed")

        if not s3_passed:
            state["progress"] = "阶段三全部被证伪，筛选结束"
            return

        # ── 阶段四 ──
        state["stage"] = 4
        state["progress"] = "阶段四：创建持股监控卡..."
        logger.info("Stage 4 running...")
        s4_engine = Stage4Monitor(config=CONFIG.stage4, fetcher=fetcher)
        cards = s4_engine.create_monitor_cards(s3_passed)
        cards = s4_engine.check_milestones(cards)
        state["monitor_cards"] = [_ser_card(c) for c in cards]
        logger.info(f"Stage 4 done: {len(cards)} cards")

        state["progress"] = f"筛选完成 — {len(cards)}只标的通过全部四阶段"
        state["last_run"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    except Exception as e:
        logger.exception("Pipeline error")
        state["error"] = str(e)
        state["progress"] = f"运行出错: {e}"
    finally:
        state["running"] = False
        state["stage"] = 0


# ── 启动 ──────────────────────────────────────────────────
if __name__ == "__main__":
    print("\n  A股卡脖子选股器 Web版")
    print("  访问: http://localhost:5000\n")
    app.run(host="0.0.0.0", port=5000, debug=False)
