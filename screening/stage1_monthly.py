# -*- coding: utf-8 -*-
"""
阶段一：月度初筛
逆向拆解赛道BOM清单 → 锁定卡脖子环节 → 匹配专精特新/单项冠军 → 中小盘筛选
"""

import pandas as pd
import numpy as np
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass, field
from datetime import datetime
import logging

from config import Stage1Config, CONFIG
from data.fetcher import DataFetcher

logger = logging.getLogger(__name__)


@dataclass
class BOMMatch:
    """BOM匹配结果"""
    sector: str              # 赛道
    segment: str             # 环节
    localization_rate: float  # 国产化率
    cost_ratio: float         # 成本占比
    expansion_cycle: int      # 扩产周期（月）
    monopoly_level: str       # 垄断程度
    leader: str               # 龙头企业
    score: float = 0.0       # 卡脖子评分


@dataclass
class Stage1Result:
    """阶段一筛选结果"""
    stock_code: str
    stock_name: str
    market_cap: float         # 亿元
    board: str                # 板块
    matched_segments: List[BOMMatch] = field(default_factory=list)
    company_tags: List[str] = field(default_factory=list)
    bottleneck_score: float = 0.0  # 综合卡脖子评分
    stage1_pass: bool = False
    reject_reasons: List[str] = field(default_factory=list)


class Stage1Monthly:
    """月度初筛引擎"""

    def __init__(self, config: Stage1Config = None, fetcher: DataFetcher = None):
        self.config = config or CONFIG.stage1
        self.fetcher = fetcher or DataFetcher()
        self.bom_db = CONFIG.sector_bom

    def run(self, stock_pool: pd.DataFrame = None) -> List[Stage1Result]:
        """
        执行月度初筛
        优化：直接从板块/概念获取目标股票池，避免全市场遍历
        """
        logger.info("=" * 60)
        logger.info("【阶段一·月度初筛】开始执行")
        logger.info("=" * 60)

        # Step 1: 从BOM中筛选符合卡脖子条件的环节
        bottleneck_segments = self._identify_bottleneck_segments()
        logger.info(f"识别出 {len(bottleneck_segments)} 个卡脖子环节")

        # Step 2: 获取股票池 — 优先用板块缩小范围
        if stock_pool is None:
            stock_pool = self.fetcher.get_all_sector_stocks()
        logger.info(f"股票池总量: {len(stock_pool)} 只")

        # Step 3: ST过滤
        if self.config.exclude_st:
            stock_pool = self._exclude_st(stock_pool)
            logger.info(f"排除ST后: {len(stock_pool)} 只")

        # Step 4: 市值筛选（如果数据有market_cap字段）
        if "market_cap" in stock_pool.columns:
            cap_filtered = self._filter_by_market_cap(stock_pool)
            logger.info(f"市值筛选后: {len(cap_filtered)} 只")
        else:
            cap_filtered = stock_pool
            logger.info("无市值数据，跳过市值筛选")

        # Step 5: 直接进入BOM匹配（标签已通过板块来源隐含验证）
        results = []
        for _, row in cap_filtered.iterrows():
            result = self._match_stock_to_bom(row, bottleneck_segments)
            if result:
                results.append(result)

        # Step 6: 按卡脖子评分排序
        results.sort(key=lambda x: x.bottleneck_score, reverse=True)

        passed = [r for r in results if r.stage1_pass]
        logger.info(f"【阶段一·月度初筛】完成: {len(passed)}/{len(results)} 通过")
        return results

    def _identify_bottleneck_segments(self) -> List[BOMMatch]:
        """从BOM中识别卡脖子环节"""
        bottlenecks = []
        for sector, segments in self.bom_db.items():
            for seg in segments:
                # 核心过滤条件
                cond1 = seg["国产化率"] < self.config.localization_rate_max
                cond2 = seg["成本占比"] < self.config.cost_ratio_max
                cond3 = seg["扩产周期月"] >= self.config.expansion_cycle_min_months

                if cond1 and cond2 and cond3:
                    match = BOMMatch(
                        sector=sector,
                        segment=seg["环节"],
                        localization_rate=seg["国产化率"],
                        cost_ratio=seg["成本占比"],
                        expansion_cycle=seg["扩产周期月"],
                        monopoly_level=seg["垄断程度"],
                        leader=seg["龙头"],
                    )
                    # 计算卡脖子评分
                    match.score = self._calc_bottleneck_score(match)
                    bottlenecks.append(match)

        return bottlenecks

    def _calc_bottleneck_score(self, match: BOMMatch) -> float:
        """
        卡脖子评分模型（0-100）
        国产化率越低、成本占比越低、扩产周期越长 → 分越高
        """
        # 国产化率得分（反向：越低越好）
        loc_score = max(0, (1 - match.localization_rate / self.config.localization_rate_max)) * 40

        # 成本占比得分（反向：越低客户越不敏感，替代阻力小）
        cost_score = max(0, (1 - match.cost_ratio / self.config.cost_ratio_max)) * 25

        # 扩产周期得分（正向：越长壁垒越高）
        cycle_score = min(1, match.expansion_cycle / 36) * 25

        # 垄断程度得分
        monopoly_map = {"极高": 10, "高": 8, "中高": 6, "中": 4, "低": 2}
        mono_score = monopoly_map.get(match.monopoly_level, 5)

        return round(loc_score + cost_score + cycle_score + mono_score, 2)

    def _filter_by_market_cap(self, df: pd.DataFrame) -> pd.DataFrame:
        """市值筛选（跳过市值为0或NaN的股票）"""
        if "market_cap" not in df.columns:
            logger.warning("缺少市值数据，跳过市值筛选")
            return df
        # 只筛选有有效市值数据的股票
        valid = df["market_cap"] > 0
        if valid.sum() < 10:
            logger.warning("有效市值数据不足，跳过市值筛选")
            return df
        mask = valid & (df["market_cap"] >= self.config.market_cap_min) & \
               (df["market_cap"] <= self.config.market_cap_max)
        return df[mask].copy()

    def _filter_by_tags(self, df: pd.DataFrame) -> pd.DataFrame:
        """标签筛选：专精特新/单项冠军"""
        if self.fetcher.data_source == "mock":
            # mock模式：随机分配标签，模拟筛选
            np.random.seed(42)
            mask = np.random.random(len(df)) < 0.15  # 约15%有相关标签
            return df[mask].copy()

        # 实际模式：逐只查询标签
        target_tags = set(self.config.target_tags)
        passed_indices = []
        for idx, row in df.iterrows():
            tags = set(self.fetcher.get_company_tags(row["code"]))
            if tags & target_tags:  # 交集非空
                passed_indices.append(idx)
            if len(passed_indices) % 100 == 0:
                logger.debug(f"标签筛选进度: {len(passed_indices)}/{len(df)}")

        return df.loc[passed_indices].copy()

    def _exclude_st(self, df: pd.DataFrame) -> pd.DataFrame:
        """排除ST股票"""
        if "name" in df.columns:
            mask = ~df["name"].str.contains("ST|\\*ST", na=False, case=False)
            return df[mask].copy()
        return df

    def _match_stock_to_bom(self, stock_row: pd.Series, bottleneck_segments: List[BOMMatch]) -> Optional[Stage1Result]:
        """将个股与BOM卡脖子环节匹配"""
        code = stock_row["code"]
        name = stock_row.get("name", code)
        market_cap = stock_row.get("market_cap", 0)
        board = stock_row.get("board", "未知")

        result = Stage1Result(
            stock_code=code,
            stock_name=name,
            market_cap=market_cap,
            board=board,
        )

        # 获取公司标签（从板块缓存推断）
        tags = self.fetcher.get_company_tags(code)
        result.company_tags = tags

        # 匹配逻辑：多维度匹配卡脖子环节
        matched = []
        name_str = str(name)

        # 赛道名称关键词映射
        sector_name_keywords = {
            "半导体设备": ["半导体", "芯片", "微电子", "集成电路", "晶圆", "刻蚀", "光刻", "沉积", "CMP", "离子注入"],
            "半导体材料": ["半导体", "光刻胶", "电子特气", "靶材", "抛光", "前驱体", "掩膜"],
            "工业母机": ["数控", "机床", "母机", "丝杠", "主轴", "编码器", "伺服"],
            "航空发动机": ["航发", "航空", "发动机", "高温合金", "涡轮", "叶片"],
            "医疗器械": ["医疗", "器械", "CT", "内窥镜", "手术机器人", "测序"],
            "机器人": ["机器人", "减速器", "RV", "伺服", "传感器"],
            "卫星互联网": ["卫星", "星载", "相控阵", "激光通信", "T/R"],
        }

        for seg in bottleneck_segments:
            # 方式1: 龙头企业精确匹配
            if seg.leader in name_str:
                matched.append(seg)
                continue
            # 方式2: 通过板块来源匹配
            if stock_row.get("_source") and stock_row["_source"] == seg.sector:
                matched.append(seg)
                continue
            # 方式3: 通过公司名称关键词匹配赛道
            keywords = sector_name_keywords.get(seg.sector, [])
            for kw in keywords:
                if kw in name_str:
                    matched.append(seg)
                    break

        # mock模式下模拟匹配
        if not matched and self.fetcher.data_source == "mock":
            np.random.seed(hash(code) % 2**31)
            if np.random.random() < 0.3:
                matched = list(np.random.choice(bottleneck_segments,
                                                size=min(2, len(bottleneck_segments)),
                                                replace=False))

        if not matched:
            result.reject_reasons.append("未匹配到BOM卡脖子环节")
            return result

        result.matched_segments = matched
        result.bottleneck_score = max(m.score for m in matched)

        # 通过条件：来自目标板块池的股票视为标签合格
        # （已通过板块/概念预筛选，无需再逐只查标签）
        from_pool = "_source" in stock_row.index if hasattr(stock_row, 'index') else False
        target_tags = set(self.config.target_tags)
        has_tag = from_pool or bool(set(tags) & target_tags)

        if matched:
            result.stage1_pass = True

        return result

    def generate_bom_report(self) -> pd.DataFrame:
        """生成BOM卡脖子环节全景报告"""
        rows = []
        for sector, segments in self.bom_db.items():
            for seg in segments:
                is_bottleneck = (
                    seg["国产化率"] < self.config.localization_rate_max and
                    seg["成本占比"] < self.config.cost_ratio_max and
                    seg["扩产周期月"] >= self.config.expansion_cycle_min_months
                )
                score = 0
                if is_bottleneck:
                    match = BOMMatch(
                        sector=sector, segment=seg["环节"],
                        localization_rate=seg["国产化率"], cost_ratio=seg["成本占比"],
                        expansion_cycle=seg["扩产周期月"], monopoly_level=seg["垄断程度"],
                        leader=seg["龙头"],
                    )
                    score = self._calc_bottleneck_score(match)

                rows.append({
                    "赛道": sector,
                    "环节": seg["环节"],
                    "国产化率": f"{seg['国产化率']*100:.0f}%",
                    "成本占比": f"{seg['成本占比']*100:.1f}%",
                    "扩产周期": f"{seg['扩产周期月']}月",
                    "垄断程度": seg["垄断程度"],
                    "龙头企业": seg["龙头"],
                    "是否卡脖子": "✅" if is_bottleneck else "❌",
                    "卡脖子评分": score if is_bottleneck else 0,
                })

        df = pd.DataFrame(rows)
        df = df.sort_values(by="卡脖子评分", ascending=False, na_position="last")
        # 格式化显示：0分显示为"-"
        df["卡脖子评分"] = df["卡脖子评分"].apply(lambda x: "-" if x == 0 else x)
        return df
