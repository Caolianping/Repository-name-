# -*- coding: utf-8 -*-
"""
工具函数集
"""

import re
from datetime import datetime, timedelta
from typing import List, Optional


def parse_quarter(quarter_str: str) -> datetime:
    """
    解析季度字符串为日期
    '2026Q3' -> 2026-09-30
    """
    match = re.match(r'(\d{4})Q([1-4])', quarter_str)
    if not match:
        raise ValueError(f"无效季度格式: {quarter_str}")
    year, quarter = int(match.group(1)), int(match.group(2))
    month = quarter * 3
    return datetime(year, month, 28)  # 简化处理


def get_quarter_label(dt: datetime) -> str:
    """获取季度标签"""
    quarter = (dt.month - 1) // 3 + 1
    return f"{dt.year}Q{quarter}"


def format_market_cap(cap: float) -> str:
    """格式化市值显示"""
    if cap >= 10000:
        return f"{cap/10000:.1f}万亿"
    elif cap >= 1:
        return f"{cap:.1f}亿"
    else:
        return f"{cap*10000:.0f}万"


def format_percentage(value: float, decimals: int = 1) -> str:
    """格式化百分比"""
    return f"{value*100:.{decimals}f}%"


def calculate_yoy_growth(current: float, previous: float) -> float:
    """计算同比增速"""
    if previous == 0:
        return 0.0
    return (current - previous) / abs(previous)


def is_st(name: str) -> bool:
    """判断是否ST股票"""
    if not name:
        return False
    return bool(re.search(r'ST|\\*ST', name, re.IGNORECASE))


def infer_board_from_code(code: str) -> str:
    """根据代码推断板块"""
    if code.startswith("688"):
        return "科创板"
    elif code.startswith("300") or code.startswith("301"):
        return "创业板"
    elif code.startswith("8"):
        return "北交所"
    elif code.startswith("6"):
        return "沪主板"
    elif code.startswith("0"):
        return "深主板"
    return "未知"


def clean_stock_code(code: str) -> str:
    """清洗股票代码，保留6位数字"""
    code = str(code).strip()
    match = re.search(r'(\d{6})', code)
    return match.group(1) if match else code


def batch_split(items: list, batch_size: int = 50):
    """将列表分批"""
    for i in range(0, len(items), batch_size):
        yield items[i:i + batch_size]


def safe_divide(numerator: float, denominator: float, default: float = 0.0) -> float:
    """安全除法"""
    if denominator == 0:
        return default
    return numerator / denominator
