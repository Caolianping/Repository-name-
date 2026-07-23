# -*- coding: utf-8 -*-
"""
报告输出模块
生成各阶段的格式化报告（终端表格 + Excel文件）
"""

import pandas as pd
import numpy as np
from typing import List, Dict, Any, Optional
from datetime import datetime
import logging
import os
import sys

logger = logging.getLogger(__name__)

# Windows终端编码兼容
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except:
        pass


class Colors:
    """终端颜色"""
    RED = '\033[91m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    MAGENTA = '\033[95m'
    CYAN = '\033[96m'
    BOLD = '\033[1m'
    RESET = '\033[0m'

    @staticmethod
    def disable():
        Colors.RED = Colors.GREEN = Colors.YELLOW = ''
        Colors.BLUE = Colors.MAGENTA = Colors.CYAN = ''
        Colors.BOLD = Colors.RESET = ''


class Reporter:
    """报告生成器"""

    def __init__(self, output_dir: str = "output"):
        self.output_dir = output_dir
        os.makedirs(output_dir, exist_ok=True)

    def print_stage1_report(self, results, bom_report: pd.DataFrame = None):
        """打印阶段一报告"""
        print(f"\n{Colors.BOLD}{'='*70}{Colors.RESET}")
        print(f"{Colors.CYAN}{Colors.BOLD}  📋 阶段一·月度初筛报告{Colors.RESET}")
        print(f"{Colors.BOLD}{'='*70}{Colors.RESET}\n")

        # BOM全景
        if bom_report is not None:
            print(f"{Colors.YELLOW}▸ BOM卡脖子环节全景:{Colors.RESET}\n")
            print(bom_report.to_string(index=False))
            print()

        # 通过股票
        passed = [r for r in results if r.stage1_pass]
        rejected = [r for r in results if not r.stage1_pass]

        print(f"{Colors.GREEN}▸ 通过初筛: {len(passed)} 只{Colors.RESET}")
        print(f"{Colors.RED}▸ 淘汰: {len(rejected)} 只{Colors.RESET}\n")

        if passed:
            print(f"{Colors.GREEN}{Colors.BOLD}  通过清单:{Colors.RESET}")
            print(f"  {'代码':<10} {'名称':<12} {'市值(亿)':<10} {'板块':<8} {'卡脖子评分':<10} {'匹配环节'}")
            print(f"  {'-'*65}")
            for r in sorted(passed, key=lambda x: x.bottleneck_score, reverse=True):
                segments = ", ".join([m.segment for m in r.matched_segments[:2]])
                print(f"  {r.stock_code:<10} {r.stock_name:<12} {r.market_cap:<10.1f} "
                      f"{r.board:<8} {r.bottleneck_score:<10.1f} {segments}")

        if rejected[:5]:
            print(f"\n{Colors.RED}  淘汰样本（前5）:{Colors.RESET}")
            for r in rejected[:5]:
                reasons = "; ".join(r.reject_reasons[:2])
                print(f"  {r.stock_code} {r.stock_name}: {reasons}")

    def print_stage2_report(self, results):
        """打印阶段二报告"""
        print(f"\n{Colors.BOLD}{'='*70}{Colors.RESET}")
        print(f"{Colors.CYAN}{Colors.BOLD}  📊 阶段二·季度复审报告{Colors.RESET}")
        print(f"{Colors.BOLD}{'='*70}{Colors.RESET}\n")

        passed = [r for r in results if r.stage2_pass]
        rejected = [r for r in results if not r.stage2_pass]

        print(f"{Colors.GREEN}▸ 通过复审: {len(passed)} 只{Colors.RESET}")
        print(f"{Colors.RED}▸ 淘汰: {len(rejected)} 只{Colors.RESET}\n")

        if passed:
            print(f"{Colors.GREEN}{Colors.BOLD}  财务信号明细:{Colors.RESET}")
            print(f"  {'代码':<10} {'名称':<12} {'毛利率趋势':<15} {'CAPEX爬坡':<10} "
                  f"{'在建工程':<10} {'定增投向':<10} {'研报数':<8} {'评分'}")
            print(f"  {'-'*90}")
            for r in sorted(passed, key=lambda x: x.composite_score, reverse=True):
                gm_str = f"{r.gross_margin_series[0]:.1f}→{r.gross_margin_series[-1]:.1f}" if r.gross_margin_series else "N/A"
                capex_flag = "✅" if r.capex_ramping else "❌"
                cip_flag = "✅" if r.cip_ramping else "❌"
                pp_flag = "✅" if r.has_targeted_placement else "❌"
                print(f"  {r.stock_code:<10} {r.stock_name:<12} {gm_str:<15} {capex_flag:<10} "
                      f"{cip_flag:<10} {pp_flag:<10} {r.report_count:<8} {r.composite_score:.1f}")

        if rejected:
            print(f"\n{Colors.RED}  淘汰原因:{Colors.RESET}")
            for r in rejected:
                for reason in r.reject_reasons:
                    print(f"  {r.stock_code} {r.stock_name}: {reason}")

    def print_stage3_report(self, results):
        """打印阶段三报告"""
        print(f"\n{Colors.BOLD}{'='*70}{Colors.RESET}")
        print(f"{Colors.CYAN}{Colors.BOLD}  🔍 阶段三·买前终审（空头证伪）报告{Colors.RESET}")
        print(f"{Colors.BOLD}{'='*70}{Colors.RESET}\n")

        passed = [r for r in results if r.stage3_pass]
        flagged = [r for r in results if not r.stage3_pass]

        print(f"{Colors.GREEN}▸ 通过终审: {len(passed)} 只{Colors.RESET}")
        print(f"{Colors.RED}▸ 回避: {len(flagged)} 只{Colors.RESET}\n")

        for r in results:
            status_color = Colors.GREEN if r.stage3_pass else Colors.RED
            status_icon = "✅" if r.stage3_pass else "🚨"
            print(f"  {status_icon} {Colors.BOLD}{r.stock_code} {r.stock_name}{Colors.RESET}  "
                  f"空头评分: {status_color}{r.bearish_score:.1f}{Colors.RESET}")
            print(f"     客户集中度: {r.customer_concentration*100:.1f}%  "
                  f"最大客户: {r.top_customer_name}({r.top_customer_risk})")
            for path in r.paths:
                icon = {"通过": "✅", "存疑": "⚠️", "证伪": "❌"}.get(path.conclusion, "❓")
                print(f"     {icon} {path.path_name}: {path.evidence}")
            print()

    def print_stage4_report(self, cards, monitor_table: pd.DataFrame = None):
        """打印阶段四报告"""
        print(f"\n{Colors.BOLD}{'='*70}{Colors.RESET}")
        print(f"{Colors.CYAN}{Colors.BOLD}  📡 阶段四·持股监控面板{Colors.RESET}")
        print(f"{Colors.BOLD}{'='*70}{Colors.RESET}\n")

        # 汇总
        normal = [c for c in cards if c.overall_status == "正常"]
        warning = [c for c in cards if c.overall_status == "预警"]
        breaker = [c for c in cards if c.overall_status == "熔断"]

        print(f"  {Colors.GREEN}正常: {len(normal)}{Colors.RESET}  "
              f"{Colors.YELLOW}预警: {len(warning)}{Colors.RESET}  "
              f"{Colors.RED}熔断: {len(breaker)}{Colors.RESET}\n")

        # 熔断详情
        if breaker:
            print(f"{Colors.RED}{Colors.BOLD}  🚨 熔断标的:{Colors.RESET}")
            for card in breaker:
                print(f"     {card.stock_code} {card.stock_name}: {card.circuit_breaker_reason}")
            print()

        # 预警详情
        if warning:
            print(f"{Colors.YELLOW}{Colors.BOLD}  ⚠️ 预警标的:{Colors.RESET}")
            for card in warning:
                urgent = [m for m in card.milestones if m.risk_level == "预警"]
                for m in urgent:
                    print(f"     {card.stock_code} {card.stock_name}: {m.event_desc} "
                          f"（最晚{m.deadline.strftime('%Y-%m-%d')}，剩余{(m.deadline - datetime.now()).days}天）")
            print()

        # 监控表格
        if monitor_table is not None and not monitor_table.empty:
            print(f"{Colors.BLUE}  完整里程碑监控表:{Colors.RESET}\n")
            # 截断显示
            display_cols = ["代码", "名称", "里程碑事件", "最晚时限", "剩余天数", "状态", "风险等级"]
            available_cols = [c for c in display_cols if c in monitor_table.columns]
            print(monitor_table[available_cols].to_string(index=False))

    def export_full_report(self, stage1_results, stage2_results, stage3_results,
                           cards, monitor_table, bom_report):
        """导出完整Excel报告"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filepath = os.path.join(self.output_dir, f"选股报告_{timestamp}.xlsx")

        with pd.ExcelWriter(filepath, engine='openpyxl') as writer:
            # Sheet 1: BOM全景
            if bom_report is not None:
                bom_report.to_excel(writer, sheet_name='BOM卡脖子全景', index=False)

            # Sheet 2: 阶段一结果
            if stage1_results:
                s1_data = []
                for r in stage1_results:
                    if r.stage1_pass:
                        s1_data.append({
                            "代码": r.stock_code,
                            "名称": r.stock_name,
                            "市值(亿)": r.market_cap,
                            "板块": r.board,
                            "卡脖子评分": r.bottleneck_score,
                            "匹配环节": ", ".join([m.segment for m in r.matched_segments]),
                            "标签": ", ".join(r.company_tags),
                        })
                pd.DataFrame(s1_data).to_excel(writer, sheet_name='阶段一_初筛', index=False)

            # Sheet 3: 阶段二结果
            if stage2_results:
                s2_data = []
                for r in stage2_results:
                    if r.stage2_pass:
                        s2_data.append({
                            "代码": r.stock_code,
                            "名称": r.stock_name,
                            "毛利率趋势": "→".join([f"{m:.1f}" for m in r.gross_margin_series]),
                            "CAPEX爬坡": "是" if r.capex_ramping else "否",
                            "在建工程爬坡": "是" if r.cip_ramping else "否",
                            "定增投向卡脖子": "是" if r.has_targeted_placement else "否",
                            "研报数量": r.report_count,
                            "综合评分": r.composite_score,
                        })
                pd.DataFrame(s2_data).to_excel(writer, sheet_name='阶段二_复审', index=False)

            # Sheet 4: 阶段三结果
            if stage3_results:
                s3_data = []
                for r in stage3_results:
                    if r.stage3_pass:
                        paths_summary = "; ".join([
                            f"{p.path_name}:{p.conclusion}" for p in r.paths
                        ])
                        s3_data.append({
                            "代码": r.stock_code,
                            "名称": r.stock_name,
                            "空头评分": r.bearish_score,
                            "客户集中度": f"{r.customer_concentration*100:.1f}%",
                            "最大客户": r.top_customer_name,
                            "证伪路径": paths_summary,
                            "结论": "通过" if r.stage3_pass else "回避",
                        })
                pd.DataFrame(s3_data).to_excel(writer, sheet_name='阶段三_终审', index=False)

            # Sheet 5: 持股监控
            if monitor_table is not None:
                monitor_table.to_excel(writer, sheet_name='阶段四_监控', index=False)

            # Sheet 6: 熔断预警
            from screening.stage4_monitor import Stage4Monitor
            monitor = Stage4Monitor()
            cb_report = monitor.generate_circuit_breaker_report(cards)
            if not cb_report.empty:
                cb_report.to_excel(writer, sheet_name='熔断预警', index=False)

        logger.info(f"完整报告已导出: {filepath}")
        return filepath

    @staticmethod
    def print_summary(cards):
        """打印最终选股摘要"""
        print(f"\n{Colors.BOLD}{'='*70}{Colors.RESET}")
        print(f"{Colors.GREEN}{Colors.BOLD}  🏆 最终选股清单{Colors.RESET}")
        print(f"{Colors.BOLD}{'='*70}{Colors.RESET}\n")

        if not cards:
            print("  无标的通过全部筛选阶段")
            return

        print(f"  {'序号':<5} {'代码':<10} {'名称':<14} {'当前状态':<8} {'里程碑数':<8} {'关键假设'}")
        print(f"  {'-'*75}")
        for i, card in enumerate(cards, 1):
            status_icon = {"正常": "✅", "预警": "⚠️", "熔断": "🚨"}.get(card.overall_status, "❓")
            assumptions = card.key_assumptions[0] if card.key_assumptions else ""
            print(f"  {i:<5} {card.stock_code:<10} {card.stock_name:<14} "
                  f"{status_icon}{card.overall_status:<7} {len(card.milestones):<8} {assumptions}")

        print(f"\n  共 {len(cards)} 只标的")
        print(f"  {Colors.YELLOW}提示：请定期运行持股监控，关注里程碑确认状态{Colors.RESET}")
