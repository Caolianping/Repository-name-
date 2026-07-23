# -*- coding: utf-8 -*-
"""
阶段四：持股监控
列出未来2-3季度硬核里程碑 → 设定最晚时限 → 互动易/公告确认
→ 逾期未确认则逻辑失效 → 以"事件最晚时限"为熔断阈值输出表格
"""

import pandas as pd
import numpy as np
from typing import List, Dict, Optional
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging

from config import Stage4Config, MilestoneEvent, CONFIG
from data.fetcher import DataFetcher
from screening.stage3_bearish import Stage3Result

logger = logging.getLogger(__name__)


@dataclass
class MonitorCard:
    """单只股票的监控卡"""
    stock_code: str
    stock_name: str
    entry_price: float = 0.0       # 建议买入价
    current_price: float = 0.0     # 当前价
    position_pct: float = 0.0      # 建议仓位
    # 里程碑事件
    milestones: List[MilestoneEvent] = field(default_factory=list)
    # 监控状态
    overall_status: str = "正常"    # 正常 / 预警 / 熔断
    circuit_breaker_triggered: bool = False
    circuit_breaker_reason: str = ""
    # 最近互动易回复
    latest_interactive: str = ""
    latest_interactive_date: str = ""
    # 关键假设（如果假设失效则卖出）
    key_assumptions: List[str] = field(default_factory=list)
    # 监控备注
    notes: str = ""


class Stage4Monitor:
    """持股监控引擎"""

    def __init__(self, config: Stage4Config = None, fetcher: DataFetcher = None):
        self.config = config or CONFIG.stage4
        self.fetcher = fetcher or DataFetcher()

    def create_monitor_cards(self, stage3_passed: List[Stage3Result]) -> List[MonitorCard]:
        """
        为通过终审的股票创建监控卡
        Args:
            stage3_passed: 阶段三通过的股票
        Returns:
            监控卡列表
        """
        logger.info("=" * 60)
        logger.info("【阶段四·持股监控】创建监控卡")
        logger.info(f"输入股票: {len(stage3_passed)} 只")
        logger.info("=" * 60)

        cards = []
        for s3 in stage3_passed:
            if not s3.stage3_pass:
                continue
            card = self._create_single_card(s3)
            cards.append(card)

        logger.info(f"创建 {len(cards)} 张监控卡")
        return cards

    def check_milestones(self, cards: List[MonitorCard]) -> List[MonitorCard]:
        """
        检查所有监控卡的里程碑状态
        应定期调用（如每日/每周）
        """
        logger.info("检查里程碑状态...")
        for card in cards:
            self._check_single_card(card)
        return cards

    def generate_monitor_table(self, cards: List[MonitorCard]) -> pd.DataFrame:
        """生成监控表格"""
        rows = []
        for card in cards:
            for ms in card.milestones:
                days_left = (ms.deadline - datetime.now()).days
                rows.append({
                    "代码": card.stock_code,
                    "名称": card.stock_name,
                    "仓位": f"{card.position_pct:.0f}%",
                    "里程碑事件": ms.event_desc,
                    "预期季度": ms.expected_quarter,
                    "最晚时限": ms.deadline.strftime("%Y-%m-%d"),
                    "剩余天数": days_left,
                    "确认来源": ms.confirmation_source,
                    "状态": ms.status,
                    "风险等级": ms.risk_level,
                    "整体状态": card.overall_status,
                    "备注": ms.notes,
                })

        df = pd.DataFrame(rows)
        if not df.empty:
            df = df.sort_values(by=["整体状态", "剩余天数"], ascending=[True, True])
        return df

    def generate_circuit_breaker_report(self, cards: List[MonitorCard]) -> pd.DataFrame:
        """生成熔断报告"""
        rows = []
        for card in cards:
            if card.circuit_breaker_triggered:
                rows.append({
                    "代码": card.stock_code,
                    "名称": card.stock_name,
                    "熔断原因": card.circuit_breaker_reason,
                    "整体状态": card.overall_status,
                    "操作建议": "立即评估是否卖出",
                })
            else:
                # 检查最近的里程碑
                urgent = [m for m in card.milestones
                          if m.status == "待确认" and (m.deadline - datetime.now()).days <= 15]
                if urgent:
                    rows.append({
                        "代码": card.stock_code,
                        "名称": card.stock_name,
                        "熔断原因": f"临近时限: {urgent[0].event_desc}（{urgent[0].deadline.strftime('%Y-%m-%d')}）",
                        "整体状态": "预警",
                        "操作建议": "密切关注互动易/公告",
                    })

        return pd.DataFrame(rows)

    def _create_single_card(self, s3: Stage3Result) -> MonitorCard:
        """为单只股票创建监控卡"""
        code = s3.stock_code
        card = MonitorCard(
            stock_code=code,
            stock_name=s3.stock_name,
        )

        # 获取当前价格
        try:
            quotes = self.fetcher.get_realtime_quotes([code])
            if quotes is not None and not quotes.empty:
                card.current_price = quotes.iloc[0].get("price", 0)
        except:
            pass

        # 根据BOM匹配生成里程碑
        if s3.stage2_result and s3.stage2_result.stage1_result:
            matched = s3.stage2_result.stage1_result.matched_segments
            for seg in matched:
                milestones = self._generate_milestones_for_segment(code, s3.stock_name, seg)
                card.milestones.extend(milestones)

        # 生成通用里程碑
        generic_ms = self._generate_generic_milestones(code, s3.stock_name)
        card.milestones.extend(generic_ms)

        # 生成关键假设
        card.key_assumptions = self._generate_key_assumptions(s3)

        # 建议仓位（等权分配，单只不超过10%）
        card.position_pct = 5.0  # 默认5%

        return card

    def _generate_milestones_for_segment(self, code: str, name: str, segment) -> List[MilestoneEvent]:
        """根据BOM环节生成里程碑事件"""
        milestones = []
        now = datetime.now()

        # 根据扩产周期推算里程碑
        expansion_months = getattr(segment, 'expansion_cycle', 18)
        seg_name = getattr(segment, 'segment', '核心产品')

        # 里程碑1：样品验证/送样
        ms1_deadline = now + timedelta(days=90)  # 3个月内
        milestones.append(MilestoneEvent(
            stock_code=code,
            stock_name=name,
            event_desc=f"{seg_name}样品送客户验证",
            expected_quarter=self._get_quarter_label(now + timedelta(days=90)),
            deadline=ms1_deadline,
            confirmation_source="互动易",
        ))

        # 里程碑2：小批量试产
        ms2_deadline = now + timedelta(days=180)  # 6个月内
        milestones.append(MilestoneEvent(
            stock_code=code,
            stock_name=name,
            event_desc=f"{seg_name}小批量试产启动",
            expected_quarter=self._get_quarter_label(now + timedelta(days=180)),
            deadline=ms2_deadline,
            confirmation_source="公告",
        ))

        # 里程碑3：量产/产能释放
        ms3_deadline = now + timedelta(days=expansion_months * 30)
        milestones.append(MilestoneEvent(
            stock_code=code,
            stock_name=name,
            event_desc=f"{seg_name}量产/产能释放",
            expected_quarter=self._get_quarter_label(now + timedelta(days=expansion_months * 30)),
            deadline=ms3_deadline,
            confirmation_source="公告",
        ))

        return milestones

    def _generate_generic_milestones(self, code: str, name: str) -> List[MilestoneEvent]:
        """生成通用财务里程碑"""
        milestones = []
        now = datetime.now()

        # 季报发布
        for q in range(1, 4):
            q_date = now + timedelta(days=q * 90)
            milestones.append(MilestoneEvent(
                stock_code=code,
                stock_name=name,
                event_desc=f"季度财报发布（验证毛利率趋势）",
                expected_quarter=self._get_quarter_label(q_date),
                deadline=q_date + timedelta(days=30),
                confirmation_source="公告",
            ))

        return milestones

    def _generate_key_assumptions(self, s3: Stage3Result) -> List[str]:
        """生成关键假设"""
        assumptions = [
            "下游需求持续增长",
            "国产替代政策延续",
            "公司技术路线未被颠覆",
        ]

        if s3.stage2_result and s3.stage2_result.gross_margin_expanding:
            assumptions.append("毛利率扩大趋势延续")

        if s3.self_dev_risk and s3.self_dev_risk.risk_level != "LOW":
            assumptions.append(f"大客户（{s3.top_customer_name}）未启动自研替代")

        if s3.second_source_risk and s3.second_source_risk.risk_level != "LOW":
            assumptions.append("未出现有力二供竞争者")

        return assumptions

    def _check_single_card(self, card: MonitorCard):
        """检查单张监控卡"""
        now = datetime.now()
        overdue_count = 0

        for ms in card.milestones:
            if ms.status == "已确认":
                continue

            days_left = (ms.deadline - now).days

            # 检查互动易/公告确认
            confirmed = self._check_confirmation(ms)
            if confirmed:
                ms.status = "已确认"
                ms.risk_level = "正常"
                continue

            # 逾期检查
            if days_left < 0:
                ms.status = "逾期未确认"
                ms.risk_level = "熔断"
                ms.notes = f"已逾期{abs(days_left)}天"
                overdue_count += 1
            elif days_left <= self.config.overdue_circuit_breaker_days:
                ms.status = "临近时限"
                ms.risk_level = "预警"
                ms.notes = f"剩余{days_left}天"
            else:
                ms.status = "待确认"
                ms.risk_level = "正常"

        # 更新卡片整体状态
        risk_levels = [ms.risk_level for ms in card.milestones if ms.status != "已确认"]
        if "熔断" in risk_levels:
            card.overall_status = "熔断"
            card.circuit_breaker_triggered = True
            breaker_ms = [m for m in card.milestones if m.risk_level == "熔断"]
            card.circuit_breaker_reason = f"里程碑逾期: {breaker_ms[0].event_desc}" if breaker_ms else "里程碑逾期"
        elif "预警" in risk_levels:
            card.overall_status = "预警"
        else:
            card.overall_status = "正常"

    def _check_confirmation(self, ms: MilestoneEvent) -> bool:
        """检查里程碑是否已被确认"""
        try:
            # 获取互动易数据
            interactive_df = self.fetcher.get_interactive_answers(
                ms.stock_code,
                keywords=self.config.interactive_keywords
            )

            if interactive_df is not None and not interactive_df.empty:
                # 检查是否有相关确认
                for _, row in interactive_df.iterrows():
                    content = str(row.get("content", "")) + str(row.get("question", ""))
                    # 简化匹配：检查是否包含里程碑关键词
                    event_keywords = ms.event_desc[:4]  # 取前4个字作为关键词
                    if event_keywords in content:
                        # 检查时间是否在截止日期之前
                        date_val = row.get("date")
                        if date_val:
                            try:
                                msg_date = pd.to_datetime(date_val)
                                if msg_date <= ms.deadline:
                                    ms.notes = f"确认来源: 互动易 {msg_date.strftime('%Y-%m-%d')}"
                                    return True
                            except:
                                pass

            return False
        except Exception as e:
            logger.debug(f"检查确认失败 {ms.stock_code}: {e}")
            return False

    @staticmethod
    def _get_quarter_label(dt: datetime) -> str:
        """获取季度标签，如 2026Q3"""
        quarter = (dt.month - 1) // 3 + 1
        return f"{dt.year}Q{quarter}"

    def export_monitor_cards(self, cards: List[MonitorCard], filepath: str):
        """导出监控卡到Excel"""
        with pd.ExcelWriter(filepath, engine='openpyxl') as writer:
            # Sheet 1: 里程碑总表
            ms_table = self.generate_monitor_table(cards)
            ms_table.to_excel(writer, sheet_name='里程碑监控', index=False)

            # Sheet 2: 熔断预警
            cb_report = self.generate_circuit_breaker_report(cards)
            cb_report.to_excel(writer, sheet_name='熔断预警', index=False)

            # Sheet 3: 关键假设
            assumption_rows = []
            for card in cards:
                for i, assumption in enumerate(card.key_assumptions):
                    assumption_rows.append({
                        "代码": card.stock_code,
                        "名称": card.stock_name,
                        "假设序号": i + 1,
                        "关键假设": assumption,
                        "验证状态": "待验证",
                    })
            pd.DataFrame(assumption_rows).to_excel(writer, sheet_name='关键假设', index=False)

        logger.info(f"监控卡已导出: {filepath}")
