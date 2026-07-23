# -*- coding: utf-8 -*-
"""
A股卡脖子选股器 - 主入口
==============================
策略框架：逆向拆解BOM → 财务验证 → 空头证伪 → 事件驱动监控

使用方法：
  python screener.py                    # 运行完整四阶段筛选
  python screener.py --stage 1          # 仅运行阶段一
  python screener.py --stage 4          # 仅运行持股监控
  python screener.py --source akshare   # 指定数据源
  python screener.py --export           # 导出Excel报告
"""

import sys
import os
import argparse
import logging
from datetime import datetime

# Windows终端编码兼容
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except:
        os.environ['PYTHONIOENCODING'] = 'utf-8'

# 确保项目根目录在path中
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import CONFIG, ScreenerConfig
from data.fetcher import DataFetcher
from screening.stage1_monthly import Stage1Monthly
from screening.stage2_quarterly import Stage2Quarterly
from screening.stage3_bearish import Stage3Bearish
from screening.stage4_monitor import Stage4Monitor
from output.reporter import Reporter, Colors


def setup_logging(level: str = "INFO"):
    """配置日志"""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
        datefmt='%H:%M:%S',
    )


def parse_args():
    """解析命令行参数"""
    parser = argparse.ArgumentParser(
        description="A股卡脖子选股器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  python screener.py                    # 完整四阶段筛选
  python screener.py --stage 1          # 仅月度初筛
  python screener.py --stage 2          # 仅季度复审
  python screener.py --stage 3          # 仅买前终审
  python screener.py --stage 4          # 仅持股监控
  python screener.py --source mock      # 使用模拟数据测试
  python screener.py --export           # 导出Excel
        """
    )
    parser.add_argument("--stage", type=int, choices=[1, 2, 3, 4],
                        help="仅运行指定阶段（1=初筛 2=复审 3=终审 4=监控）")
    parser.add_argument("--source", choices=["akshare", "tushare", "mock"],
                        default="akshare", help="数据源（默认akshare）")
    parser.add_argument("--tushare-token", default="", help="Tushare API Token")
    parser.add_argument("--export", action="store_true", help="导出Excel报告")
    parser.add_argument("--output-dir", default="output", help="输出目录")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING"],
                        help="日志级别")
    parser.add_argument("--bom-only", action="store_true", help="仅输出BOM卡脖子报告")
    return parser.parse_args()


def print_banner():
    """打印启动横幅"""
    print(f"""
{Colors.CYAN}{Colors.BOLD}
  ╔══════════════════════════════════════════════════════════════╗
  ║                                                              ║
  ║        A股卡脖子选股器 · 逆向拆解BOM策略框架                  ║
  ║                                                              ║
  ║  阶段一：月度初筛 → BOM逆向拆解 + 专精特新 + 中小盘           ║
  ║  阶段二：季度复审 → 毛利率连扩 + CAPEX爬坡 + 定增验证         ║
  ║  阶段三：买前终审 → 空头路径证伪（自研/二供/技术/价格战）      ║
  ║  阶段四：持股监控 → 里程碑跟踪 + 互动易确认 + 事件熔断        ║
  ║                                                              ║
  ╚══════════════════════════════════════════════════════════════╝
{Colors.RESET}""")


class Screener:
    """选股器主控"""

    def __init__(self, config: ScreenerConfig = None):
        self.config = config or CONFIG
        self.fetcher = DataFetcher(
            data_source=self.config.data_source,
            tushare_token=self.config.tushare_token,
        )
        self.reporter = Reporter(output_dir=self.config.output_dir)

        # 各阶段引擎
        self.stage1 = Stage1Monthly(config=self.config.stage1, fetcher=self.fetcher)
        self.stage2 = Stage2Quarterly(config=self.config.stage2, fetcher=self.fetcher)
        self.stage3 = Stage3Bearish(config=self.config.stage3, fetcher=self.fetcher)
        self.stage4 = Stage4Monitor(config=self.config.stage4, fetcher=self.fetcher)

        # 中间结果
        self._stage1_results = []
        self._stage2_results = []
        self._stage3_results = []
        self._cards = []

    def run_full(self, export: bool = False):
        """运行完整四阶段筛选"""
        print_banner()
        start_time = datetime.now()

        # ===== 阶段一：月度初筛 =====
        bom_report = self.stage1.generate_bom_report()
        self._stage1_results = self.stage1.run()
        self.reporter.print_stage1_report(self._stage1_results, bom_report)

        # 通过阶段一的股票
        s1_passed = [r for r in self._stage1_results if r.stage1_pass]
        if not s1_passed:
            print(f"\n{Colors.RED}无股票通过阶段一，流程终止{Colors.RESET}")
            return

        # ===== 阶段二：季度复审 =====
        self._stage2_results = self.stage2.run(s1_passed)
        self.reporter.print_stage2_report(self._stage2_results)

        # 通过阶段二的股票
        s2_passed = [r for r in self._stage2_results if r.stage2_pass]
        if not s2_passed:
            print(f"\n{Colors.RED}无股票通过阶段二，流程终止{Colors.RESET}")
            return

        # ===== 阶段三：买前终审 =====
        self._stage3_results = self.stage3.run(s2_passed)
        self.reporter.print_stage3_report(self._stage3_results)

        # 通过阶段三的股票
        s3_passed = [r for r in self._stage3_results if r.stage3_pass]
        if not s3_passed:
            print(f"\n{Colors.RED}无股票通过阶段三，全部被证伪{Colors.RESET}")
            return

        # ===== 阶段四：创建监控卡 =====
        self._cards = self.stage4.create_monitor_cards(s3_passed)
        self._cards = self.stage4.check_milestones(self._cards)
        monitor_table = self.stage4.generate_monitor_table(self._cards)
        self.reporter.print_stage4_report(self._cards, monitor_table)

        # ===== 最终摘要 =====
        Reporter.print_summary(self._cards)

        # ===== 导出报告 =====
        if export:
            filepath = self.reporter.export_full_report(
                self._stage1_results, self._stage2_results,
                self._stage3_results, self._cards,
                monitor_table, bom_report,
            )
            print(f"\n{Colors.GREEN}📁 报告已导出: {filepath}{Colors.RESET}")

        elapsed = (datetime.now() - start_time).total_seconds()
        print(f"\n{Colors.CYAN}⏱️  总耗时: {elapsed:.1f}秒{Colors.RESET}")

    def run_stage1_only(self):
        """仅运行阶段一"""
        print_banner()
        bom_report = self.stage1.generate_bom_report()
        self._stage1_results = self.stage1.run()
        self.reporter.print_stage1_report(self._stage1_results, bom_report)

    def run_stage4_only(self):
        """仅运行阶段四（从已有结果恢复）"""
        print_banner()
        if not self._cards:
            print(f"{Colors.YELLOW}无监控卡数据，请先运行完整筛选或手动添加{Colors.RESET}")
            return
        self._cards = self.stage4.check_milestones(self._cards)
        monitor_table = self.stage4.generate_monitor_table(self._cards)
        self.reporter.print_stage4_report(self._cards, monitor_table)
        Reporter.print_summary(self._cards)

    def get_stage1_results(self):
        return self._stage1_results

    def get_stage2_results(self):
        return self._stage2_results

    def get_stage3_results(self):
        return self._stage3_results

    def get_monitor_cards(self):
        return self._cards


def main():
    """主入口"""
    args = parse_args()
    setup_logging(args.log_level)

    # 更新全局配置
    CONFIG.data_source = args.source
    CONFIG.tushare_token = args.tushare_token
    CONFIG.output_dir = args.output_dir
    CONFIG.log_level = args.log_level

    screener = Screener(config=CONFIG)

    if args.bom_only:
        bom_report = screener.stage1.generate_bom_report()
        print(bom_report.to_string(index=False))
        return

    if args.stage == 1:
        screener.run_stage1_only()
    elif args.stage == 4:
        screener.run_stage4_only()
    else:
        screener.run_full(export=args.export)


if __name__ == "__main__":
    main()
