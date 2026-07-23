# -*- coding: utf-8 -*-
"""
阶段三：买前终审（空头路径证伪）
扮演极度苛刻的空头 → 逐一审查替代风险 → 技术颠覆风险 → 价格战风险
任何一条路径成立即标红回避
"""

import pandas as pd
import numpy as np
from typing import List, Dict, Optional
from dataclasses import dataclass, field
from datetime import datetime
import logging

from config import Stage3Config, CONFIG
from data.fetcher import DataFetcher
from screening.stage2_quarterly import Stage2Result

logger = logging.getLogger(__name__)


@dataclass
class FalsificationPath:
    """单一证伪路径"""
    path_name: str              # 路径名称
    risk_level: str             # LOW / MEDIUM / HIGH / CRITICAL
    evidence: str               # 证据描述
    probability: float          # 0-1 风险概率
    impact: str                 # 影响描述
    conclusion: str             # "通过" / "存疑" / "证伪"


@dataclass
class Stage3Result:
    """阶段三终审结果"""
    stock_code: str
    stock_name: str
    stage2_result: Stage2Result = None
    # 证伪路径结果
    paths: List[FalsificationPath] = field(default_factory=list)
    # 客户集中度
    customer_concentration: float = 0.0
    top_customer_name: str = ""
    top_customer_risk: str = ""
    # 自研替代风险
    self_dev_risk: FalsificationPath = None
    # 二供风险
    second_source_risk: FalsificationPath = None
    # 技术颠覆风险
    tech_obsolescence_risk: FalsificationPath = None
    # 价格战风险
    price_war_risk: FalsificationPath = None
    # 综合
    stage3_pass: bool = False
    risk_summary: str = ""
    bearish_score: float = 0.0  # 空头评分（越高越危险）


class Stage3Bearish:
    """买前终审引擎（空头视角）"""

    def __init__(self, config: Stage3Config = None, fetcher: DataFetcher = None):
        self.config = config or CONFIG.stage3
        self.fetcher = fetcher or DataFetcher()

    def run(self, stage2_passed: List[Stage2Result]) -> List[Stage3Result]:
        """
        执行买前终审
        Args:
            stage2_passed: 阶段二通过的股票
        Returns:
            阶段三终审结果
        """
        logger.info("=" * 60)
        logger.info("【阶段三·买前终审】开始执行")
        logger.info("⚠️  模式：极度苛刻的空头视角")
        logger.info(f"输入股票: {len(stage2_passed)} 只")
        logger.info("=" * 60)

        results = []
        for i, s2 in enumerate(stage2_passed):
            if not s2.stage2_pass:
                continue
            logger.debug(f"证伪 [{i+1}/{len(stage2_passed)}] {s2.stock_code} {s2.stock_name}")
            result = self._falsify_single(s2)
            results.append(result)

        passed = [r for r in results if r.stage3_pass]
        flagged = [r for r in results if not r.stage3_pass]

        logger.info(f"【阶段三·买前终审】完成:")
        logger.info(f"  通过: {len(passed)} 只")
        logger.info(f"  回避: {len(flagged)} 只")

        for r in flagged:
            logger.warning(f"  🚨 {r.stock_code} {r.stock_name}: {r.risk_summary}")

        return results

    def _falsify_single(self, s2: Stage2Result) -> Stage3Result:
        """对单只股票执行全面证伪"""
        code = s2.stock_code
        result = Stage3Result(
            stock_code=code,
            stock_name=s2.stock_name,
            stage2_result=s2,
        )

        # ===== 路径1: 大客户自研替代风险 =====
        result.self_dev_risk = self._check_self_development(code, s2)
        result.paths.append(result.self_dev_risk)

        # ===== 路径2: 大客户引入二供风险 =====
        result.second_source_risk = self._check_second_source(code, s2)
        result.paths.append(result.second_source_risk)

        # ===== 路径3: 技术被绕过/淘汰风险 =====
        result.tech_obsolescence_risk = self._check_tech_obsolescence(code, s2)
        result.paths.append(result.tech_obsolescence_risk)

        # ===== 路径4: 同行价格战风险 =====
        result.price_war_risk = self._check_price_war(code, s2)
        result.paths.append(result.price_war_risk)

        # ===== 路径5: 政策风险 =====
        policy_risk = self._check_policy_risk(code, s2)
        result.paths.append(policy_risk)

        # ===== 路径6: 产能过剩周期风险 =====
        overcapacity_risk = self._check_overcapacity(code, s2)
        result.paths.append(overcapacity_risk)

        # ===== 客户集中度分析 =====
        self._analyze_customer_concentration(code, result)

        # ===== 综合判定 =====
        result.bearish_score = self._calc_bearish_score(result)
        result.stage3_pass = self._judge_pass(result)
        result.risk_summary = self._generate_risk_summary(result)

        return result

    def _check_self_development(self, code: str, s2: Stage2Result) -> FalsificationPath:
        """检查大客户自研替代风险"""
        path = FalsificationPath(
            path_name="大客户自研替代",
            risk_level="LOW",
            evidence="",
            probability=0.0,
            impact="",
            conclusion="通过",
        )

        # 获取客户信息
        customers_df = self.fetcher.get_top10_customers(code)
        if customers_df is None or customers_df.empty:
            path.evidence = "无法获取客户数据，风险无法评估"
            path.risk_level = "MEDIUM"
            path.probability = 0.3
            path.conclusion = "存疑"
            return path

        # 分析前五大客户
        top5 = customers_df.head(5)
        total_concentration = top5["revenue_pct"].sum() if "revenue_pct" in top5.columns else 0

        # 大客户自研的信号：
        # 1. 客户集中度高（>40%）
        # 2. 客户本身有研发能力（如大型制造企业）
        # 3. 该环节成本占比虽低但客户在意供应链安全

        high_concentration_customers = []
        for _, row in top5.iterrows():
            pct = row.get("revenue_pct", 0)
            name = row.get("customer", "")
            if pct > 0.15:  # 单客户>15%
                high_concentration_customers.append(f"{name}({pct*100:.1f}%)")

        if high_concentration_customers:
            path.evidence = (
                f"高集中度客户: {', '.join(high_concentration_customers)}。"
                f"大客户有动机自研以保障供应链安全。"
            )
            if total_concentration > 0.6:
                path.risk_level = "HIGH"
                path.probability = 0.5
                path.conclusion = "证伪"
            elif total_concentration > 0.4:
                path.risk_level = "MEDIUM"
                path.probability = 0.3
                path.conclusion = "存疑"
            else:
                path.risk_level = "LOW"
                path.probability = 0.15
                path.conclusion = "通过"
        else:
            path.evidence = "客户分散，单客户占比均<15%，自研动机弱"
            path.risk_level = "LOW"
            path.probability = 0.05
            path.conclusion = "通过"

        path.impact = f"若发生，营收可能下降{total_concentration*100:.0f}%"
        return path

    def _check_second_source(self, code: str, s2: Stage2Result) -> FalsificationPath:
        """检查大客户引入二供风险"""
        path = FalsificationPath(
            path_name="大客户引入二供",
            risk_level="LOW",
            evidence="",
            probability=0.0,
            impact="",
            conclusion="通过",
        )

        # 获取同行业竞争对手
        peers = self.fetcher.get_industry_peers(code)

        # 分析逻辑：
        # 1. 同行数量越多，二供可选方案越多
        # 2. 技术壁垒越低，二供切换成本越低
        # 3. 国产化率在提升意味着更多竞争者进入

        if len(peers) > 10:
            path.evidence = f"同行业可比公司{len(peers)}家，客户有充足二供选择"
            path.risk_level = "MEDIUM"
            path.probability = 0.35
            path.conclusion = "存疑"
        elif len(peers) > 5:
            path.evidence = f"同行业可比公司{len(peers)}家，存在二供可能性"
            path.risk_level = "LOW"
            path.probability = 0.2
            path.conclusion = "通过"
        else:
            path.evidence = f"同行业可比公司仅{len(peers)}家，二供选择有限"
            path.risk_level = "LOW"
            path.probability = 0.1
            path.conclusion = "通过"

        # 检查公司自身毛利率是否异常高（可能吸引竞争者）
        if s2.gross_margin_series and len(s2.gross_margin_series) > 0:
            latest_margin = s2.gross_margin_series[-1]
            if latest_margin > 50:
                path.evidence += f"。毛利率{latest_margin:.1f}%偏高，易吸引竞争者进入"
                path.probability = min(path.probability + 0.15, 0.9)
                if path.risk_level == "LOW":
                    path.risk_level = "MEDIUM"

        path.impact = "若二供切换，市场份额可能被稀释30-50%"
        return path

    def _check_tech_obsolescence(self, code: str, s2: Stage2Result) -> FalsificationPath:
        """检查技术被绕过/淘汰风险（18个月维度）"""
        path = FalsificationPath(
            path_name="技术被绕过/淘汰",
            risk_level="LOW",
            evidence="",
            probability=0.0,
            impact="",
            conclusion="通过",
        )

        # 获取公司研发投入数据
        fin_df = self.fetcher.get_financial_report(code, periods=4)

        if fin_df is not None and not fin_df.empty and "rd_expense" in fin_df.columns and "revenue" in fin_df.columns:
            latest_rd = fin_df["rd_expense"].iloc[-1] if len(fin_df) > 0 else 0
            latest_rev = fin_df["revenue"].iloc[-1] if len(fin_df) > 0 else 1
            rd_ratio = latest_rd / latest_rev if latest_rev > 0 else 0

            # 研发费用率低 → 技术护城河薄
            if rd_ratio < self.config.rd_expense_ratio_min:
                path.evidence = (
                    f"研发费用率仅{rd_ratio*100:.1f}%"
                    f"（<{self.config.rd_expense_ratio_min*100:.0f}%），"
                    f"技术投入不足，存在被替代风险"
                )
                path.risk_level = "MEDIUM"
                path.probability = 0.3
                path.conclusion = "存疑"
            else:
                path.evidence = f"研发费用率{rd_ratio*100:.1f}%，研发投入充足"
                path.risk_level = "LOW"
                path.probability = 0.1
                path.conclusion = "通过"

            # 趋势分析：研发费用率是否下降
            if len(fin_df) >= 2:
                rd_ratios = fin_df["rd_expense"] / fin_df["revenue"].replace(0, np.nan)
                rd_ratios = rd_ratios.dropna().tolist()
                if len(rd_ratios) >= 2 and rd_ratios[-1] < rd_ratios[0] * 0.8:
                    path.evidence += "。且研发费用率持续下降，技术护城河可能在收窄"
                    path.probability = min(path.probability + 0.1, 0.9)
        else:
            path.evidence = "研发数据缺失，无法评估"
            path.risk_level = "MEDIUM"
            path.probability = 0.25
            path.conclusion = "存疑"

        # 获取BOM信息判断技术迭代速度
        for sector, segments in CONFIG.sector_bom.items():
            for seg in segments:
                if seg["龙头"] in s2.stock_name:
                    if sector in ["半导体设备", "半导体材料"]:
                        path.evidence += "。所在赛道技术迭代快，需持续跟踪"
                        path.probability = min(path.probability + 0.1, 0.9)
                    break

        path.impact = "若技术被绕过，公司可能失去全部市场份额"
        return path

    def _check_price_war(self, code: str, s2: Stage2Result) -> FalsificationPath:
        """检查同行价格战风险"""
        path = FalsificationPath(
            path_name="同行价格战",
            risk_level="LOW",
            evidence="",
            probability=0.0,
            impact="",
            conclusion="通过",
        )

        peers = self.fetcher.get_industry_peers(code)

        if not peers:
            path.evidence = "无法获取同行数据"
            path.conclusion = "存疑"
            path.risk_level = "MEDIUM"
            return path

        # 分析同行毛利率分布
        peer_margins = []
        for peer_code in peers[:10]:
            peer_fin = self.fetcher.get_financial_report(peer_code, periods=1)
            if peer_fin is not None and not peer_fin.empty and "gross_margin" in peer_fin.columns:
                peer_margins.append(peer_fin["gross_margin"].iloc[-1])

        if peer_margins and s2.gross_margin_series:
            industry_avg = np.mean(peer_margins)
            company_margin = s2.gross_margin_series[-1]
            margin_diff = company_margin - industry_avg

            if margin_diff < self.config.gross_margin_vs_industry_min_pp:
                path.evidence = (
                    f"公司毛利率{company_margin:.1f}%低于行业均值"
                    f"{industry_avg:.1f}%达{abs(margin_diff):.1f}pp，"
                    f"可能已在价格战中"
                )
                path.risk_level = "HIGH"
                path.probability = 0.6
                path.conclusion = "证伪"
            elif margin_diff > 20:
                path.evidence = (
                    f"公司毛利率{company_margin:.1f}%显著高于行业均值"
                    f"{industry_avg:.1f}%（+{margin_diff:.1f}pp），"
                    f"可能引发同行价格战"
                )
                path.risk_level = "MEDIUM"
                path.probability = 0.3
                path.conclusion = "存疑"
            else:
                path.evidence = (
                    f"公司毛利率{company_margin:.1f}%与行业均值"
                    f"{industry_avg:.1f}%接近，价格战风险可控"
                )
                path.risk_level = "LOW"
                path.probability = 0.1
                path.conclusion = "通过"
        else:
            path.evidence = "同行财务数据不足"
            path.risk_level = "MEDIUM"
            path.probability = 0.2

        path.impact = "价格战可能导致毛利率下降5-15pp，净利润腰斩"
        return path

    def _check_policy_risk(self, code: str, s2: Stage2Result) -> FalsificationPath:
        """检查政策风险"""
        path = FalsificationPath(
            path_name="政策风险",
            risk_level="LOW",
            evidence="公司处于国产替代/自主可控政策支持赛道",
            probability=0.05,
            impact="政策变化可能影响补贴和采购",
            conclusion="通过",
        )
        # 卡脖子环节通常是政策支持方向，风险较低
        # 但需要关注出口管制反制风险
        if s2.stage1_result and s2.stage1_result.matched_segments:
            seg = s2.stage1_result.matched_segments[0]
            if seg.localization_rate < 0.10:
                path.evidence = f"国产化率{seg.localization_rate*100:.0f}%极低，政策支持力度大"
                path.probability = 0.05
            else:
                path.evidence = f"国产化率{seg.localization_rate*100:.0f}%已有一定基础，政策边际减弱"
                path.probability = 0.15
        return path

    def _check_overcapacity(self, code: str, s2: Stage2Result) -> FalsificationPath:
        """检查产能过剩风险"""
        path = FalsificationPath(
            path_name="产能过剩周期",
            risk_level="LOW",
            evidence="",
            probability=0.0,
            impact="",
            conclusion="通过",
        )

        # 如果CAPEX和在建工程都在爬坡，需要警惕全行业同时扩产
        if s2.capex_ramping and s2.cip_ramping:
            peers = self.fetcher.get_industry_peers(code)
            ramping_peers = 0
            for peer_code in peers[:5]:
                peer_fin = self.fetcher.get_financial_report(peer_code, periods=4)
                if peer_fin is not None and len(peer_fin) >= 2:
                    # 简化：检查营收增长是否也在加速
                    revs = peer_fin["revenue"].tolist()
                    if len(revs) >= 2 and revs[-1] > revs[0]:
                        ramping_peers += 1

            if ramping_peers > len(peers[:5]) * 0.6:
                path.evidence = f"同行{ramping_peers}/{min(len(peers),5)}家也在扩产，警惕产能过剩"
                path.risk_level = "MEDIUM"
                path.probability = 0.3
                path.conclusion = "存疑"
            else:
                path.evidence = "同行扩产节奏温和，产能过剩风险可控"
                path.probability = 0.1
        else:
            path.evidence = "公司自身扩产信号不强，产能过剩风险低"
            path.probability = 0.05

        path.impact = "产能过剩可能导致价格战和毛利率下滑"
        return path

    def _analyze_customer_concentration(self, code: str, result: Stage3Result):
        """分析客户集中度"""
        customers_df = self.fetcher.get_top10_customers(code)
        if customers_df is not None and not customers_df.empty:
            top5 = customers_df.head(5)
            result.customer_concentration = top5["revenue_pct"].sum() if "revenue_pct" in top5.columns else 0
            if len(top5) > 0:
                result.top_customer_name = top5.iloc[0].get("customer", "未知")
                top_pct = top5.iloc[0].get("revenue_pct", 0)
                if top_pct > 0.3:
                    result.top_customer_risk = "高"
                elif top_pct > 0.15:
                    result.top_customer_risk = "中"
                else:
                    result.top_customer_risk = "低"

    def _calc_bearish_score(self, result: Stage3Result) -> float:
        """
        计算空头评分（0-100，越高越危险）
        """
        score = 0.0
        for path in result.paths:
            if path.conclusion == "证伪":
                score += 25 * path.probability
            elif path.conclusion == "存疑":
                score += 15 * path.probability
            else:
                score += 5 * path.probability

        # 客户集中度惩罚
        if result.customer_concentration > 0.6:
            score += 15
        elif result.customer_concentration > 0.4:
            score += 8

        return round(min(score, 100), 2)

    def _judge_pass(self, result: Stage3Result) -> bool:
        """判定是否通过终审"""
        # 任何一条路径"证伪"即不通过
        critical_paths = [p for p in result.paths if p.conclusion == "证伪"]
        if critical_paths:
            return False

        # 存疑路径超过2条不通过
        suspicious_paths = [p for p in result.paths if p.conclusion == "存疑"]
        if len(suspicious_paths) >= 3:
            return False

        # 客户集中度过高不通过
        if result.customer_concentration > self.config.customer_concentration_max:
            return False

        return True

    def _generate_risk_summary(self, result: Stage3Result) -> str:
        """生成风险摘要"""
        issues = []
        for path in result.paths:
            if path.conclusion == "证伪":
                issues.append(f"❌ {path.path_name}: {path.evidence}")
            elif path.conclusion == "存疑":
                issues.append(f"⚠️ {path.path_name}: {path.evidence}")

        if result.customer_concentration > self.config.customer_concentration_max:
            issues.append(f"❌ 客户集中度过高: 前五大{result.customer_concentration*100:.1f}%")

        if not issues:
            return "✅ 各证伪路径均通过，风险可控"

        return "；".join(issues)
