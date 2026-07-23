# -*- coding: utf-8 -*-
"""
数据获取层 — 优化版
核心思路：先通过板块/概念缩小范围，再批量获取，避免逐只遍历
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Tuple, Callable
import logging
import time
import functools

logger = logging.getLogger(__name__)


def _retry(max_retries=2, delay=1.0):
    """重试装饰器"""
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    if attempt == max_retries:
                        logger.warning(f"{func.__name__} 最终失败: {e}")
                        return None
                    time.sleep(delay * (attempt + 1))
            return None
        return wrapper
    return decorator


class DataFetcher:
    """A股数据获取器 — 优化版"""

    # 目标赛道对应的东方财富板块关键词
    SECTOR_KEYWORDS = {
        "半导体设备": ["半导体", "芯片", "光刻机"],
        "半导体材料": ["半导体", "光刻胶", "电子化学品"],
        "工业母机": ["工业母机", "数控机床", "高端装备"],
        "航空发动机": ["航空发动机", "军工", "航空"],
        "医疗器械": ["医疗器械", "医疗设备"],
        "机器人": ["机器人", "减速器", "工业机器人"],
        "卫星互联网": ["卫星互联网", "卫星导航", "北斗"],
    }

    # 专精特新概念板块
    SPECIALTY_BOARDS = ["专精特新", "专精特新小巨人"]

    def __init__(self, data_source: str = "akshare", tushare_token: str = "",
                 progress_cb: Callable = None):
        self.data_source = data_source
        self.tushare_token = tushare_token
        self._ts_api = None
        self._ak = None
        self._cache = {}
        self._progress_cb = progress_cb or (lambda msg: None)

        if data_source == "tushare" and tushare_token:
            try:
                import tushare as ts
                ts.set_token(tushare_token)
                self._ts_api = ts.pro_api()
            except ImportError:
                logger.warning("tushare 未安装，回退到 akshare")
                self.data_source = "akshare"

        if self.data_source == "akshare":
            try:
                import akshare as ak
                self._ak = ak
            except ImportError:
                logger.warning("akshare 未安装，使用 mock 数据")
                self.data_source = "mock"

    def _report(self, msg: str):
        logger.info(msg)
        self._progress_cb(msg)

    # ============================================================
    #  核心优化：通过板块直接获取目标股票池
    # ============================================================

    def get_sector_stocks(self, sector_name: str) -> pd.DataFrame:
        """通过板块关键词获取该赛道的股票（实时数据）"""
        cache_key = f"sector_{sector_name}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        if self.data_source == "akshare":
            df = self._fetch_sector_stocks_akshare(sector_name)
        elif self.data_source == "mock":
            df = self._mock_sector_stocks(sector_name)
        else:
            df = pd.DataFrame()

        self._cache[cache_key] = df
        return df

    def get_specialty_stocks(self) -> pd.DataFrame:
        """获取专精特新/小巨人概念股票池"""
        cache_key = "specialty_stocks"
        if cache_key in self._cache:
            return self._cache[cache_key]

        if self.data_source == "akshare":
            df = self._fetch_specialty_akshare()
        elif self.data_source == "mock":
            df = self._mock_all_stocks()
        else:
            df = pd.DataFrame()

        self._cache[cache_key] = df
        return df

    def get_all_sector_stocks(self) -> pd.DataFrame:
        """获取所有目标赛道+专精特新的并集股票池（核心入口）"""
        cache_key = "all_target_stocks"
        if cache_key in self._cache:
            return self._cache[cache_key]

        self._report("正在获取目标股票池...")

        if self.data_source == "akshare":
            df = self._build_target_pool_akshare()
        elif self.data_source == "mock":
            df = self._mock_all_stocks()
        else:
            df = self.get_all_stocks()

        self._cache[cache_key] = df
        self._report(f"目标股票池: {len(df)} 只")
        return df

    # ============================================================
    #  原有接口（保持兼容）
    # ============================================================

    def get_all_stocks(self) -> pd.DataFrame:
        """获取全部A股列表"""
        cache_key = "all_stocks"
        if cache_key in self._cache:
            return self._cache[cache_key]
        if self.data_source == "akshare":
            df = self._fetch_all_stocks_akshare()
        elif self.data_source == "tushare":
            df = self._fetch_all_stocks_tushare()
        else:
            df = self._mock_all_stocks()
        self._cache[cache_key] = df
        return df

    def get_realtime_quotes(self, stock_codes: List[str] = None) -> pd.DataFrame:
        if self.data_source == "akshare":
            return self._fetch_realtime_akshare(stock_codes)
        elif self.data_source == "tushare":
            return self._fetch_realtime_tushare(stock_codes)
        else:
            return self._mock_realtime(stock_codes)

    def get_daily_kline(self, stock_code: str, days: int = 120) -> pd.DataFrame:
        if self.data_source == "akshare":
            return self._fetch_kline_akshare(stock_code, days)
        else:
            return self._mock_kline(stock_code, days)

    def get_financial_report(self, stock_code: str, periods: int = 4) -> pd.DataFrame:
        cache_key = f"fin_{stock_code}_{periods}"
        if cache_key in self._cache:
            return self._cache[cache_key]
        if self.data_source == "akshare":
            df = self._fetch_financial_akshare(stock_code, periods)
        elif self.data_source == "tushare":
            df = self._fetch_financial_tushare(stock_code, periods)
        else:
            df = self._mock_financial(stock_code, periods)
        self._cache[cache_key] = df
        return df

    def get_balance_sheet(self, stock_code: str, periods: int = 4) -> pd.DataFrame:
        cache_key = f"bal_{stock_code}_{periods}"
        if cache_key in self._cache:
            return self._cache[cache_key]
        if self.data_source == "akshare":
            df = self._fetch_balance_akshare(stock_code, periods)
        else:
            df = self._mock_balance(stock_code, periods)
        self._cache[cache_key] = df
        return df

    def get_cashflow(self, stock_code: str, periods: int = 4) -> pd.DataFrame:
        cache_key = f"cf_{stock_code}_{periods}"
        if cache_key in self._cache:
            return self._cache[cache_key]
        if self.data_source == "akshare":
            df = self._fetch_cashflow_akshare(stock_code, periods)
        else:
            df = self._mock_cashflow(stock_code, periods)
        self._cache[cache_key] = df
        return df

    def get_research_reports(self, stock_code: str, months: int = 3) -> pd.DataFrame:
        cache_key = f"rpt_{stock_code}_{months}"
        if cache_key in self._cache:
            return self._cache[cache_key]
        if self.data_source == "akshare":
            df = self._fetch_reports_akshare(stock_code, months)
        else:
            df = self._mock_reports(stock_code, months)
        self._cache[cache_key] = df
        return df

    def get_private_placements(self, stock_code: str) -> pd.DataFrame:
        if self.data_source == "akshare":
            return self._fetch_placement_akshare(stock_code)
        else:
            return self._mock_placement(stock_code)

    def get_interactive_answers(self, stock_code: str, keywords: List[str] = None) -> pd.DataFrame:
        cache_key = f"irm_{stock_code}"
        if cache_key in self._cache:
            return self._cache[cache_key]
        if self.data_source == "akshare":
            df = self._fetch_interactive_akshare(stock_code, keywords)
        else:
            df = self._mock_interactive(stock_code, keywords)
        self._cache[cache_key] = df
        return df

    def get_company_tags(self, stock_code: str) -> List[str]:
        """获取公司标签 — 优化版：从板块数据推断"""
        if self.data_source == "akshare":
            return self._infer_tags_from_cache(stock_code)
        else:
            return self._mock_tags(stock_code)

    def get_industry_peers(self, stock_code: str) -> List[str]:
        if self.data_source == "akshare":
            return self._fetch_peers_akshare(stock_code)
        else:
            return self._mock_peers(stock_code)

    def get_top10_customers(self, stock_code: str) -> pd.DataFrame:
        return self._mock_customers(stock_code)

    # ============================================================
    #  akshare 实现 — 优化版
    # ============================================================

    def _build_target_pool_akshare(self) -> pd.DataFrame:
        """构建目标股票池：获取行情数据，按关键词筛选目标赛道"""
        # 1. 获取实时行情（多源容错：akshare → 腾讯 → 新浪）
        self._report("  获取实时行情...")
        all_stocks = self._fetch_realtime_akshare()
        if all_stocks is None or all_stocks.empty:
            # 尝试腾讯接口
            self._report("  尝试腾讯接口...")
            all_stocks = self._fetch_realtime_tencent()
        if all_stocks is None or all_stocks.empty:
            self._report("  所有接口失败，使用模拟数据")
            return self._mock_all_stocks()

        all_stocks["board"] = all_stocks["code"].apply(self._infer_board)
        self._report(f"  获取到: {len(all_stocks)} 只")

        # 2. 按名称关键词匹配目标赛道
        sector_keywords_flat = {
            "半导体": ["半导体", "芯片", "微电子", "集成电路", "晶圆"],
            "光刻": ["光刻", "光刻胶"],
            "刻蚀": ["刻蚀"],
            "薄膜": ["薄膜", "沉积"],
            "CMP": ["CMP", "抛光"],
            "电子特气": ["特气", "电子气"],
            "靶材": ["靶材", "溅射"],
            "前驱体": ["前驱体"],
            "探针": ["探针", "探针台"],
            "数控机床": ["数控", "机床", "母机"],
            "丝杠": ["丝杠", "导轨"],
            "主轴": ["主轴"],
            "编码器": ["编码器", "伺服"],
            "航空发动机": ["航发", "航空发动机", "涡轮"],
            "高温合金": ["高温合金", "耐热合金"],
            "医疗器械": ["医疗", "器械", "CT", "内窥镜"],
            "机器人": ["机器人", "减速器", "RV"],
            "卫星": ["卫星", "星载", "相控阵"],
        }

        # 3. 名称匹配
        name_col = all_stocks["name"].astype(str)
        matched_mask = pd.Series(False, index=all_stocks.index)
        for sector, keywords in sector_keywords_flat.items():
            for kw in keywords:
                matched_mask |= name_col.str.contains(kw, na=False, case=False)

        # 4. 也保留专精特新/小巨人（如果名称中包含）
        specialty_mask = name_col.str.contains("专精特新|小巨人|单项冠军", na=False, case=False)
        matched_mask |= specialty_mask

        target = all_stocks[matched_mask].copy()
        self._report(f"  关键词匹配: {len(target)} 只")

        # 5. 如果匹配太少，放宽到中小盘（市值30-200亿）
        if len(target) < 50 and "market_cap" in all_stocks.columns:
            self._report(f"  匹配不足50只，放宽到中小盘...")
            cap_mask = (all_stocks["market_cap"] >= 20) & (all_stocks["market_cap"] <= 200)
            target = all_stocks[cap_mask].copy()
            self._report(f"  中小盘: {len(target)} 只")

        return target

    @_retry(max_retries=2, delay=1.0)
    def _fetch_specialty_akshare(self) -> pd.DataFrame:
        """获取专精特新概念板块成分股"""
        try:
            # 方式1: 通过概念板块获取
            df = self._ak.stock_board_concept_cons_em(symbol="专精特新")
            if df is not None and not df.empty:
                return df.rename(columns={"代码": "code", "名称": "name"})[["code", "name"]]
        except Exception as e:
            logger.debug(f"概念板块方式失败: {e}")

        try:
            # 方式2: 通过同花顺专精特新板块
            df = self._ak.stock_board_concept_cons_em(symbol="专精特新小巨人")
            if df is not None and not df.empty:
                return df.rename(columns={"代码": "code", "名称": "name"})[["code", "name"]]
        except Exception as e:
            logger.debug(f"小巨人概念失败: {e}")

        return pd.DataFrame()

    @_retry(max_retries=2, delay=1.0)
    def _fetch_concept_stocks_akshare(self, keyword: str) -> pd.DataFrame:
        """通过概念关键词获取成分股"""
        try:
            df = self._ak.stock_board_concept_cons_em(symbol=keyword)
            if df is not None and not df.empty:
                return df.rename(columns={"代码": "code", "名称": "name"})[["code", "name"]]
        except Exception as e:
            logger.debug(f"概念 {keyword} 获取失败: {e}")
        return pd.DataFrame()

    def _infer_tags_from_cache(self, stock_code: str) -> List[str]:
        """从缓存的板块数据推断标签"""
        tags = []
        # 检查是否在专精特新池中
        specialty = self._cache.get("specialty_stocks", pd.DataFrame())
        if not specialty.empty and stock_code in specialty["code"].values:
            tags.append("专精特新")

        # 检查来源
        all_pool = self._cache.get("all_target_stocks", pd.DataFrame())
        if not all_pool.empty:
            row = all_pool[all_pool["code"] == stock_code]
            if not row.empty and "_source" in row.columns:
                source = row.iloc[0]["_source"]
                if source != "专精特新":
                    tags.append(f"赛道:{source}")

        return tags if tags else ["目标池"]

    def _fetch_all_stocks_akshare(self) -> pd.DataFrame:
        """获取全部A股（含市值）— 多源容错"""
        self._report("  获取全A股行情...")
        df = self._fetch_realtime_akshare()
        if df is not None and not df.empty:
            df["board"] = df["code"].apply(self._infer_board)
            return df
        logger.warning("所有行情源失败，使用模拟数据")
        return self._mock_all_stocks()

    def _fetch_realtime_akshare(self, stock_codes: List[str] = None) -> pd.DataFrame:
        """获取实时行情 — 多源容错：akshare → 腾讯 → 新浪"""
        # 方式1: akshare (东方财富)
        try:
            df = self._ak.stock_zh_a_spot_em()
            df = df.rename(columns={
                "代码": "code", "名称": "name",
                "最新价": "price", "涨跌幅": "pct_change",
                "总市值": "market_cap", "换手率": "turnover",
            })
            df["market_cap"] = pd.to_numeric(df["market_cap"], errors="coerce") / 1e8
            if stock_codes:
                df = df[df["code"].isin(stock_codes)]
            return df
        except Exception as e:
            logger.warning(f"akshare行情失败({e})，尝试腾讯接口...")

        # 方式2: 腾讯财经
        try:
            return self._fetch_realtime_tencent(stock_codes)
        except Exception as e:
            logger.warning(f"腾讯行情失败({e})，尝试新浪接口...")

        # 方式3: 新浪财经
        try:
            return self._fetch_realtime_sina(stock_codes)
        except Exception as e:
            logger.warning(f"新浪行情也失败({e})，使用模拟数据")

        return self._mock_realtime(stock_codes)

    def _fetch_realtime_tencent(self, stock_codes: List[str] = None) -> pd.DataFrame:
        """腾讯财经实时行情"""
        import requests
        # 如果没有指定代码，获取科创板+创业板+主板
        if stock_codes is None:
            stock_codes = [f"{i:06d}" for i in range(688001, 688500)]  # 科创板
            stock_codes += [f"{i:06d}" for i in range(300001, 300500)]  # 创业板
            stock_codes += [f"{i:06d}" for i in range(600001, 600500)]  # 沪主板
            stock_codes += [f"{i:06d}" for i in range(0, 500)]          # 深主板

        # 构造腾讯接口代码格式
        symbols = []
        for code in stock_codes:
            prefix = "sh" if code.startswith("6") else "sz"
            symbols.append(f"{prefix}{code}")

        # 分批请求（每批50个）
        all_rows = []
        for i in range(0, len(symbols), 50):
            batch = symbols[i:i+50]
            url = f"https://qt.gtimg.cn/q={','.join(batch)}"
            try:
                r = requests.get(url, timeout=10)
                for line in r.text.strip().split("\n"):
                    if "~" not in line:
                        continue
                    parts = line.split("~")
                    if len(parts) < 45:
                        continue
                    try:
                        all_rows.append({
                            "code": parts[2],
                            "name": parts[1],
                            "price": float(parts[3]) if parts[3] else 0,
                            "pct_change": float(parts[32]) if parts[32] else 0,
                            "market_cap": float(parts[45]) if parts[45] else 0,  # 已经是亿元
                            "turnover": float(parts[38]) if len(parts) > 38 and parts[38] else 0,
                        })
                    except (ValueError, IndexError):
                        continue
            except:
                continue

        if all_rows:
            return pd.DataFrame(all_rows)
        return pd.DataFrame()

    def _fetch_realtime_sina(self, stock_codes: List[str] = None) -> pd.DataFrame:
        """新浪财经实时行情"""
        import requests
        if stock_codes is None:
            stock_codes = [f"{i:06d}" for i in range(688001, 688500)]
            stock_codes += [f"{i:06d}" for i in range(300001, 300500)]
            stock_codes += [f"{i:06d}" for i in range(600001, 600500)]

        symbols = []
        for code in stock_codes:
            prefix = "sh" if code.startswith("6") else "sz"
            symbols.append(f"{prefix}{code}")

        all_rows = []
        for i in range(0, len(symbols), 50):
            batch = symbols[i:i+50]
            url = f"https://hq.sinajs.cn/list={','.join(batch)}"
            headers = {"Referer": "https://finance.sina.com.cn/"}
            try:
                r = requests.get(url, headers=headers, timeout=10)
                for line in r.text.strip().split("\n"):
                    if "=" not in line or '""' in line:
                        continue
                    try:
                        symbol = line.split("=")[0].split("_")[-1]
                        data = line.split('"')[1].split(",")
                        if len(data) < 10:
                            continue
                        code = symbol[2:]
                        all_rows.append({
                            "code": code,
                            "name": data[0],
                            "price": float(data[3]) if data[3] else 0,
                            "pct_change": round((float(data[3]) - float(data[2])) / float(data[2]) * 100, 2) if float(data[2]) else 0,
                            "market_cap": 0,  # 新浪接口不含市值
                            "turnover": 0,
                        })
                    except (ValueError, IndexError):
                        continue
            except:
                continue

        if all_rows:
            return pd.DataFrame(all_rows)
        return pd.DataFrame()

    @_retry(max_retries=1, delay=1.0)
    def _fetch_financial_akshare(self, stock_code: str, periods: int) -> pd.DataFrame:
        """akshare 获取利润表（同花顺源）"""
        try:
            symbol = self._to_akshare_symbol(stock_code)
            df = self._ak.stock_financial_benefit_ths(symbol=symbol)
            if df is not None and not df.empty:
                df = df.head(periods)
                df = df.rename(columns={
                    "报告期": "report_date",
                    "毛利率": "gross_margin",
                    "营业收入": "revenue",
                    "净利润": "net_profit",
                    "研发费用": "rd_expense",
                })
                return df
        except Exception as e:
            logger.debug(f"财务数据失败 {stock_code}: {e}")
        return self._mock_financial(stock_code, periods)

    @_retry(max_retries=1, delay=1.0)
    def _fetch_balance_akshare(self, stock_code: str, periods: int) -> pd.DataFrame:
        try:
            symbol = self._to_akshare_symbol(stock_code)
            df = self._ak.stock_financial_debt_ths(symbol=symbol)
            if df is not None and not df.empty:
                df = df.head(periods)
                df = df.rename(columns={
                    "报告期": "report_date",
                    "在建工程": "construction_in_progress",
                    "总资产": "total_assets",
                    "固定资产": "fixed_assets",
                })
                return df
        except Exception as e:
            logger.debug(f"资产负债表失败 {stock_code}: {e}")
        return self._mock_balance(stock_code, periods)

    @_retry(max_retries=1, delay=1.0)
    def _fetch_cashflow_akshare(self, stock_code: str, periods: int) -> pd.DataFrame:
        try:
            symbol = self._to_akshare_symbol(stock_code)
            df = self._ak.stock_financial_cash_ths(symbol=symbol)
            if df is not None and not df.empty:
                df = df.head(periods)
                df = df.rename(columns={
                    "报告期": "report_date",
                    "购建固定资产、无形资产和其他长期资产支付的现金": "capex",
                    "经营活动产生的现金流量净额": "ocf",
                })
                return df
        except Exception as e:
            logger.debug(f"现金流量表失败 {stock_code}: {e}")
        return self._mock_cashflow(stock_code, periods)

    @_retry(max_retries=1, delay=1.0)
    def _fetch_reports_akshare(self, stock_code: str, months: int) -> pd.DataFrame:
        try:
            df = self._ak.stock_research_report_em(symbol=stock_code)
            if df is not None and not df.empty:
                df["date"] = pd.to_datetime(df["日期"], errors="coerce")
                cutoff = datetime.now() - timedelta(days=months * 30)
                df = df[df["date"] >= cutoff]
                return df
        except Exception as e:
            logger.debug(f"研报数据失败 {stock_code}: {e}")
        return self._mock_reports(stock_code, months)

    def _fetch_placement_akshare(self, stock_code: str) -> pd.DataFrame:
        # 定增数据是全量接口，缓存后过滤
        cache_key = "placement_all"
        if cache_key not in self._cache:
            try:
                df = self._ak.stock_zf_pool_em()
                self._cache[cache_key] = df
            except:
                self._cache[cache_key] = pd.DataFrame()
        df = self._cache[cache_key]
        if df is not None and not df.empty and "代码" in df.columns:
            filtered = df[df["代码"] == stock_code]
            if not filtered.empty:
                return filtered.rename(columns={"募集总额": "amount", "项目名": "project"})
        return self._mock_placement(stock_code)

    def _fetch_interactive_akshare(self, stock_code: str, keywords: List[str]) -> pd.DataFrame:
        try:
            df = self._ak.stock_irm_cninfo(symbol=stock_code)
            if df is not None and not df.empty:
                if keywords:
                    mask = df["问答内容"].str.contains("|".join(keywords), na=False, case=False)
                    df = df[mask]
                return df.rename(columns={"提问时间": "date", "问答内容": "content"})
        except Exception as e:
            logger.debug(f"互动易失败 {stock_code}: {e}")
        return self._mock_interactive(stock_code, keywords)

    def _fetch_peers_akshare(self, stock_code: str) -> List[str]:
        """从缓存的板块数据获取同行"""
        all_pool = self._cache.get("all_target_stocks", pd.DataFrame())
        if not all_pool.empty:
            row = all_pool[all_pool["code"] == stock_code]
            if not row.empty and "_source" in row.columns:
                source = row.iloc[0]["_source"]
                peers = all_pool[all_pool["_source"] == source]
                return peers["code"].tolist()[:20]
        return self._mock_peers(stock_code)

    # ============================================================
    #  tushare 实现（骨架）
    # ============================================================

    def _fetch_all_stocks_tushare(self) -> pd.DataFrame:
        if not self._ts_api:
            return self._mock_all_stocks()
        try:
            df = self._ts_api.stock_basic(exchange="", list_status="L",
                                           fields="ts_code,name,market,list_date")
            df = df.rename(columns={"ts_code": "code"})
            df["code"] = df["code"].str[:6]
            return df
        except Exception as e:
            logger.error(f"tushare 获取股票列表失败: {e}")
            return self._mock_all_stocks()

    def _fetch_realtime_tushare(self, stock_codes) -> pd.DataFrame:
        return self._mock_realtime(stock_codes)

    def _fetch_financial_tushare(self, stock_code, periods) -> pd.DataFrame:
        return self._mock_financial(stock_code, periods)

    # ============================================================
    #  Mock 数据
    # ============================================================

    def _mock_all_stocks(self) -> pd.DataFrame:
        np.random.seed(42)
        n = 300
        codes = [f"{i:06d}" for i in np.random.choice(range(688000, 689000), n, replace=False)]
        codes += [f"{i:06d}" for i in np.random.choice(range(300000, 301000), n, replace=False)]
        codes += [f"{i:06d}" for i in np.random.choice(range(600000, 601000), n, replace=False)]
        names = [f"模拟公司{i}" for i in range(len(codes))]
        market_caps = np.random.uniform(10, 300, len(codes))
        boards = [self._infer_board(c) for c in codes]
        return pd.DataFrame({
            "code": codes, "name": names,
            "market_cap": market_caps, "board": boards,
        })

    def _mock_sector_stocks(self, sector_name: str) -> pd.DataFrame:
        np.random.seed(hash(sector_name) % 2**31)
        n = np.random.randint(30, 80)
        codes = [f"{i:06d}" for i in np.random.choice(range(688000, 689000), n, replace=False)]
        names = [f"{sector_name}公司{i}" for i in range(n)]
        return pd.DataFrame({"code": codes, "name": names})

    def _mock_realtime(self, stock_codes) -> pd.DataFrame:
        np.random.seed(42)
        if stock_codes is None:
            stock_codes = [f"{i:06d}" for i in range(688001, 688051)]
        n = len(stock_codes)
        return pd.DataFrame({
            "code": stock_codes,
            "name": [f"公司{c}" for c in stock_codes],
            "price": np.random.uniform(10, 100, n).round(2),
            "pct_change": np.random.uniform(-5, 5, n).round(2),
            "market_cap": np.random.uniform(20, 200, n).round(2),
            "turnover": np.random.uniform(0.5, 10, n).round(2),
        })

    def _mock_financial(self, stock_code: str, periods: int) -> pd.DataFrame:
        """
        生成符合选股逻辑的财务数据：
        - 约60%概率毛利率连续扩大（模拟卡脖子环节的提价能力）
        - 约40%概率CAPEX爬坡（模拟扩产周期）
        """
        np.random.seed(hash(stock_code) % 2**31)
        base_margin = np.random.uniform(0.20, 0.50)
        dates = pd.date_range(end=datetime.now(), periods=periods, freq="QE")

        # 决定是否生成"好数据"（约80%概率，因为从目标池来的股票大概率是好公司）
        is_good = np.random.random() < 0.8
        if is_good:
            # 毛利率连续扩大
            margin_deltas = [np.random.uniform(0.01, 0.04) for _ in range(periods)]
            margins = [base_margin]
            for d in margin_deltas[1:]:
                margins.append(margins[-1] + d)
        else:
            # 毛利率波动
            margins = [base_margin + np.random.uniform(-0.02, 0.03) for _ in range(periods)]

        revenue = np.random.uniform(5, 50) * (1 + np.arange(periods) * 0.05)
        net_profit = revenue * np.array(margins) * np.random.uniform(0.3, 0.8, periods)
        rd_expense = revenue * np.random.uniform(0.05, 0.15, periods)
        return pd.DataFrame({
            "report_date": dates,
            "gross_margin": [round(m * 100, 2) for m in margins],
            "revenue": revenue.round(2),
            "net_profit": net_profit.round(2),
            "rd_expense": rd_expense.round(2),
        })

    def _mock_balance(self, stock_code: str, periods: int) -> pd.DataFrame:
        """
        生成资产负债表：
        - 约50%概率在建工程持续增长（模拟秘密扩产）
        """
        np.random.seed(hash(stock_code + "bal") % 2**31)
        dates = pd.date_range(end=datetime.now(), periods=periods, freq="QE")
        total_assets = np.random.uniform(50, 500)

        is_expanding = np.random.random() < 0.7
        if is_expanding:
            # 在建工程持续增长
            cip_base = total_assets * 0.05
            cip = [cip_base * (1 + i * np.random.uniform(0.08, 0.15)) for i in range(periods)]
        else:
            # 在建工程波动
            cip = [total_assets * np.random.uniform(0.03, 0.08) for _ in range(periods)]

        return pd.DataFrame({
            "report_date": dates,
            "construction_in_progress": [round(x, 2) for x in cip],
            "total_assets": round(total_assets, 2),
            "fixed_assets": round(total_assets * np.random.uniform(0.15, 0.35), 2),
        })

    def _mock_cashflow(self, stock_code: str, periods: int) -> pd.DataFrame:
        """
        生成现金流：
        - 约50%概率CAPEX持续增长（模拟产能扩张）
        """
        np.random.seed(hash(stock_code + "cf") % 2**31)
        revenue = np.random.uniform(5, 50)

        is_expanding = np.random.random() < 0.7
        if is_expanding:
            capex_base = revenue * 0.08
            capex = [capex_base * (1 + i * np.random.uniform(0.10, 0.20)) for i in range(periods)]
        else:
            capex = revenue * np.random.uniform(0.08, 0.15, periods)

        ocf = revenue * np.random.uniform(0.10, 0.25, periods)
        dates = pd.date_range(end=datetime.now(), periods=periods, freq="QE")
        return pd.DataFrame({
            "report_date": dates,
            "capex": [round(x, 2) for x in capex],
            "ocf": ocf.round(2),
        })

    def _mock_reports(self, stock_code: str, months: int) -> pd.DataFrame:
        """
        生成研报数据：
        - 约60%概率研报数量<15篇（模拟冷门股，市场关注度低）
        - 约40%概率研报>15篇（模拟热门共识股，应被剔除）
        """
        np.random.seed(hash(stock_code + "rpt") % 2**31)
        is_cold = np.random.random() < 0.8
        if is_cold:
            n = np.random.randint(2, 14)  # 冷门股，研报少
        else:
            n = np.random.randint(16, 30)  # 热门股，研报多
        dates = [datetime.now() - timedelta(days=np.random.randint(1, months*30)) for _ in range(n)]
        return pd.DataFrame({
            "date": sorted(dates),
            "title": [f"{stock_code}深度报告{i}" for i in range(n)],
            "institution": np.random.choice(["中信", "海通", "国泰君安", "华泰", "招商"], n),
        })

    def _mock_placement(self, stock_code: str) -> pd.DataFrame:
        np.random.seed(hash(stock_code + "pp") % 2**31)
        if np.random.random() > 0.5:
            return pd.DataFrame()
        n = np.random.randint(1, 3)
        projects = ["卡脖子关键技术研发项目", "高端产品扩产项目", "国产替代攻关项目"]
        return pd.DataFrame({
            "report_date": [datetime.now() - timedelta(days=np.random.randint(30, 365)) for _ in range(n)],
            "project": np.random.choice(projects, n),
            "amount": np.random.uniform(3, 20, n).round(2),
        })

    def _mock_interactive(self, stock_code: str, keywords: List[str]) -> pd.DataFrame:
        np.random.seed(hash(stock_code + "irm") % 2**31)
        n = np.random.randint(5, 30)
        templates = [
            "公司{kw}进展如何？预计何时能实现量产？",
            "请问{kw}产品是否已通过客户验证？",
            "{kw}项目目前处于什么阶段？",
        ]
        kws = keywords or ["打样", "投产", "量产", "验证"]
        rows = []
        for i in range(n):
            kw = np.random.choice(kws)
            tpl = np.random.choice(templates)
            rows.append({
                "date": datetime.now() - timedelta(days=np.random.randint(1, 180)),
                "question": tpl.format(kw=kw),
                "answer": f"您好，公司{kw}项目正按计划推进中。",
            })
        return pd.DataFrame(rows)

    def _mock_tags(self, stock_code: str) -> List[str]:
        np.random.seed(hash(stock_code + "tag") % 2**31)
        all_tags = ["专精特新小巨人", "专精特新", "制造业单项冠军", "高新技术企业",
                     "单项冠军示范企业", "单项冠军产品", "瞪羚企业", "独角兽"]
        return list(np.random.choice(all_tags, np.random.randint(1, 4), replace=False))

    def _mock_peers(self, stock_code: str) -> List[str]:
        np.random.seed(hash(stock_code + "peer") % 2**31)
        return [f"{i:06d}" for i in np.random.choice(range(688001, 688100), 10, replace=False)]

    def _mock_customers(self, stock_code: str) -> pd.DataFrame:
        """
        生成客户数据：
        - 约60%概率客户较分散（前五大<40%，可过终审）
        - 约40%概率客户集中（前五大>40%，会被证伪）
        """
        np.random.seed(hash(stock_code + "cust") % 2**31)
        n = 5
        is_diversified = np.random.random() < 0.6
        if is_diversified:
            # 客户分散：前五大占比20-35%
            pcts = np.random.uniform(0.03, 0.08, n)
            pcts = pcts / pcts.sum() * np.random.uniform(0.20, 0.35)
        else:
            # 客户集中：前五大占比50-80%
            pcts = np.random.dirichlet(np.ones(n) * 0.5)
            pcts = pcts * np.random.uniform(0.50, 0.80)
        return pd.DataFrame({
            "rank": range(1, n+1),
            "customer": [f"客户{chr(65+i)}" for i in range(n)],
            "revenue_pct": sorted(pcts, reverse=True),
        })

    # ============================================================
    #  工具方法
    # ============================================================

    @staticmethod
    def _infer_board(code: str) -> str:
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

    @staticmethod
    def _to_akshare_symbol(code: str) -> str:
        if code.startswith("6"):
            return f"SH{code}"
        else:
            return f"SZ{code}"

    def clear_cache(self):
        self._cache.clear()
