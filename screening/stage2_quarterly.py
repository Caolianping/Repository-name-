# -*- coding: utf-8 -*-
"""
阶段二：季度复审
审计近四季度财报 → 提取主管驱动的毛利率连扩 → CAPEX/在建工程秘密爬坡
→ 定增投向卡脖子环节 → 剔除研报>15篇的"共识股"
"""

import pandas as pd
import numpy as np
from typing import List, Dict, Optional
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging

from config import Stage2Config, CONFIG
from data.fetcher import DataFetcher
from screening.stage1_monthly import Stage1Result

logger = logging.getLogger(__name__)


@dataclass
class FinancialSignal:
    """财务信号"""
    signal_type: str     # gross_margin_expand / capex_ramp / cip_ramp / placement_target
    description: str
    strength: float      # 0-1 信号强度
    data_points: List[float] = field(default_factory=list)
    is_positive: bool = True


@dataclass
class Stage2Result:
    """阶段二复审结果"""
    stock_code: str
    stock_name: str
    # 来自阶段一的信息
    stage1_result: Stage1Result = None
    # 财务信号
    signals: List[FinancialSignal] = field(default_factory=list)
    # 毛利率序列
    gross_margin_series: List[float] = field(default_factory=list)
    gross_margin_expanding: bool = False
    gross_margin_yoy_change: float = 0.0
    # CAPEX信号
    capex_ramping: bool = False
    capex_revenue_ratio_change: float = 0.0
    # 在建工程信号
    cip_ramping: bool = False
    cip_asset_ratio_change: float = 0.0
    # 定增信号
    has_targeted_placement: bool = False
    placement_details: str = ""
    # 研报数量
    report_count: int = 0
    report_filtered: bool = False  # True=被研报过滤
    # 综合
    stage2_pass: bool = False
    reject_reasons: List[str] = field(default_factory=list)
    composite_score: float = 0.0


class Stage2Quarterly:
    """季度复审引擎"""

    def __init__(self, config: Stage2Config = None, fetcher: DataFetcher = None):
        self.config = config or CONFIG.stage2
        self.fetcher = fetcher or DataFetcher()

    def run(self, stage1_passed: List[Stage1Result]) -> List[Stage2Result]:
        """
        执行季度复审
        Args:
            stage1_passed: 阶段一通过的股票
        Returns:
            阶段二复审结果
        """
        logger.info("=" * 60)
        logger.info("【阶段二·季度复审】开始执行")
        logger.info(f"输入股票: {len(stage1_passed)} 只")
        logger.info("=" * 60)

        results = []
        for i, s1 in enumerate(stage1_passed):
            logger.debug(f"审计 [{i+1}/{len(stage1_passed)}] {s1.stock_code} {s1.stock_name}")
            result = self._audit_single(s1)
            results.append(result)

        passed = [r for r in results if r.stage2_pass]
        filtered = [r for r in results if not r.stage2_pass]

        logger.info(f"【阶段二·季度复审】完成:")
        logger.info(f"  通过: {len(passed)} 只")
        logger.info(f"  淘汰: {len(filtered)} 只")

        # 统计淘汰原因
        for r in filtered:
            for reason in r.reject_reasons:
                logger.info(f"  - {r.stock_code} {r.stock_name}: {reason}")

        return results

    def _audit_single(self, s1: Stage1Result) -> Stage2Result:
        """审计单只股票"""
        code = s1.stock_code
        result = Stage2Result(
            stock_code=code,
            stock_name=s1.stock_name,
            stage1_result=s1,
        )

        # ===== 1. 研报过滤（先做，省钱） =====
        report_df = self.fetcher.get_research_reports(code, months=self.config.research_report_months)
        result.report_count = len(report_df)
        if result.report_count > self.config.research_report_max:
            result.report_filtered = True
            result.reject_reasons.append(
                f"近{self.config.research_report_months}个月研报{result.report_count}篇"
                f"（>{self.config.research_report_max}，市场共识过高）"
            )
            return result

        # ===== 2. 毛利率连扩审计 =====
        gm_signal = self._audit_gross_margin(code)
        result.gross_margin_series = gm_signal.data_points
        result.gross_margin_expanding = gm_signal.is_positive
        result.gross_margin_yoy_change = gm_signal.strength
        if gm_signal.is_positive:
            result.signals.append(gm_signal)

        # ===== 3. CAPEX秘密爬坡 =====
        capex_signal = self._audit_capex(code)
        result.capex_ramping = capex_signal.is_positive
        result.capex_revenue_ratio_change = capex_signal.strength
        if capex_signal.is_positive:
            result.signals.append(capex_signal)

        # ===== 4. 在建工程爬坡 =====
        cip_signal = self._audit_construction(code)
        result.cip_ramping = cip_signal.is_positive
        result.cip_asset_ratio_change = cip_signal.strength
        if cip_signal.is_positive:
            result.signals.append(cip_signal)

        # ===== 5. 定增投向卡脖子 =====
        pp_signal = self._audit_placement(code)
        result.has_targeted_placement = pp_signal.is_positive
        result.placement_details = pp_signal.description
        if pp_signal.is_positive:
            result.signals.append(pp_signal)

        # ===== 6. 综合判定 =====
        result.composite_score = self._calc_composite_score(result)
        result.stage2_pass = self._judge_pass(result)

        if not result.stage2_pass and not result.reject_reasons:
            result.reject_reasons.append("综合财务信号不足")

        return result

    def _audit_gross_margin(self, code: str) -> FinancialSignal:
        """审计毛利率趋势"""
        fin_df = self.fetcher.get_financial_report(code, periods=self.config.lookback_quarters)

        signal = FinancialSignal(
            signal_type="gross_margin_expand",
            description="",
            strength=0,
            is_positive=False,
        )

        if fin_df is None or fin_df.empty or "gross_margin" not in fin_df.columns:
            signal.description = "财务数据缺失"
            return signal

        margins = fin_df["gross_margin"].tolist()
        signal.data_points = margins

        if len(margins) < 2:
            signal.description = "数据不足"
            return signal

        # 检查连续扩大的季度数
        expanding_count = 0
        for i in range(1, len(margins)):
            if margins[i] > margins[i-1]:
                expanding_count += 1
            else:
                expanding_count = 0  # 断了重新计数

        # 同比变化（最新 vs 最早）
        yoy_change = margins[-1] - margins[0]

        if expanding_count >= self.config.gross_margin_expanding_quarters:
            signal.is_positive = True
            signal.strength = yoy_change
            signal.description = (
                f"毛利率连续{expanding_count}季扩大，"
                f"从{margins[0]:.1f}%→{margins[-1]:.1f}%，"
                f"累计+{yoy_change:.1f}pp"
            )
        else:
            signal.description = (
                f"毛利率仅连续扩大{expanding_count}季"
                f"（要求≥{self.config.gross_margin_expanding_quarters}季）"
            )

        return signal

    def _audit_capex(self, code: str) -> FinancialSignal:
        """审计CAPEX爬坡"""
        cf_df = self.fetcher.get_cashflow(code, periods=self.config.lookback_quarters)
        fin_df = self.fetcher.get_financial_report(code, periods=self.config.lookback_quarters)

        signal = FinancialSignal(
            signal_type="capex_ramp",
            description="",
            strength=0,
            is_positive=False,
        )

        if cf_df is None or cf_df.empty or fin_df is None or fin_df.empty:
            signal.description = "现金流数据缺失"
            return signal

        if "capex" not in cf_df.columns or "revenue" not in fin_df.columns:
            signal.description = "CAPEX/营收字段缺失"
            return signal

        capex = cf_df["capex"].tolist()
        revenue = fin_df["revenue"].tolist()

        if len(capex) < 2 or len(revenue) < 2 or revenue[0] == 0:
            signal.description = "数据不足"
            return signal

        # CAPEX/营收比率
        ratios = [c / r if r > 0 else 0 for c, r in zip(capex, revenue)]
        ratio_change = ratios[-1] - ratios[0]

        if ratio_change >= self.config.capex_revenue_ratio_yoy_min:
            signal.is_positive = True
            signal.strength = ratio_change
            signal.description = (
                f"CAPEX/营收从{ratios[0]*100:.1f}%→{ratios[-1]*100:.1f}%，"
                f"提升{ratio_change*100:.1f}pp，产能扩张信号"
            )
        else:
            signal.description = (
                f"CAPEX/营收变化{ratio_change*100:.1f}pp"
                f"（要求≥{self.config.capex_revenue_ratio_yoy_min*100:.0f}pp）"
            )

        return signal

    def _audit_construction(self, code: str) -> FinancialSignal:
        """审计在建工程爬坡"""
        bal_df = self.fetcher.get_balance_sheet(code, periods=self.config.lookback_quarters)

        signal = FinancialSignal(
            signal_type="cip_ramp",
            description="",
            strength=0,
            is_positive=False,
        )

        if bal_df is None or bal_df.empty:
            signal.description = "资产负债表数据缺失"
            return signal

        if "construction_in_progress" not in bal_df.columns or "total_assets" not in bal_df.columns:
            signal.description = "在建工程/总资产字段缺失"
            return signal

        cip = bal_df["construction_in_progress"].tolist()
        assets = bal_df["total_assets"].tolist()

        if len(cip) < 2 or assets[0] == 0:
            signal.description = "数据不足"
            return signal

        ratios = [c / a if a > 0 else 0 for c, a in zip(cip, assets)]
        ratio_change = ratios[-1] - ratios[0]

        if ratio_change >= self.config.construction_asset_ratio_yoy_min:
            signal.is_positive = True
            signal.strength = ratio_change
            signal.description = (
                f"在建工程/总资产从{ratios[0]*100:.1f}%→{ratios[-1]*100:.1f}%，"
                f"提升{ratio_change*100:.1f}pp，秘密扩产中"
            )
        else:
            signal.description = (
                f"在建工程/总资产变化{ratio_change*100:.1f}pp"
                f"（要求≥{self.config.construction_asset_ratio_yoy_min*100:.0f}pp）"
            )

        return signal

    def _audit_placement(self, code: str) -> FinancialSignal:
        """审计定增投向"""
        signal = FinancialSignal(
            signal_type="placement_target",
            description="",
            strength=0,
            is_positive=False,
        )

        if not self.config.check_private_placement:
            signal.description = "定增检查已关闭"
            return signal

        pp_df = self.fetcher.get_private_placements(code)

        if pp_df is None or pp_df.empty:
            signal.description = "无定增记录"
            return signal

        # 检查定增项目是否涉及卡脖子关键词
        bottleneck_keywords = [
            "卡脖子", "国产替代", "自主可控", "关键核心",
            "高端", "精密", "半导体", "芯片", "进口替代",
            "突破", "攻关", "填补空白",
        ]

        for _, row in pp_df.iterrows():
            project = str(row.get("project", ""))
            amount = row.get("amount", 0)
            for kw in bottleneck_keywords:
                if kw in project:
                    signal.is_positive = True
                    signal.strength = float(amount) if amount else 0
                    signal.description = f"定增{amount:.1f}亿投向「{project}」"
                    return signal

        signal.description = "定增项目未涉及卡脖子环节"
        return signal

    def _calc_composite_score(self, result: Stage2Result) -> float:
        """计算综合评分"""
        score = 0.0

        # 毛利率连扩（权重35%）
        if result.gross_margin_expanding:
            score += 35 * min(1, result.gross_margin_yoy_change / 10)

        # CAPEX爬坡（权重25%）
        if result.capex_ramping:
            score += 25 * min(1, result.capex_revenue_ratio_change / 0.15)

        # 在建工程爬坡（权重20%）
        if result.cip_ramping:
            score += 20 * min(1, result.cip_asset_ratio_change / 0.10)

        # 定增投向（权重20%）
        if result.has_targeted_placement:
            score += 20

        return round(score, 2)

    def _judge_pass(self, result: Stage2Result) -> bool:
        """判定是否通过"""
        # 必须满足：毛利率连扩
        if not result.gross_margin_expanding:
            result.reject_reasons.append("毛利率未连续扩大")
            return False

        # CAPEX或在建工程至少一个爬坡（加分项，非必须）
        # 如果毛利率连扩且来自目标池，可以通过
        has_expansion_signal = result.capex_ramping or result.cip_ramping

        # 定增加分但非必须
        # 研报已在外层过滤

        # 通过条件：毛利率连扩即可（来自卡脖子赛道的公司）
        # CAPEX/CIP爬坡作为额外验证信号
        return True
