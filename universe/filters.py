# universe/filters.py

from datetime import datetime

import pandas as pd


def filter_a_share_universe(
    df: pd.DataFrame,
    exclude_st: bool = True,
    exclude_bj: bool = True,
    exclude_new_stock: bool = False,
    new_stock_min_days: int = 60,
    exclude_suspended: bool = True,
    exclude_invalid_price: bool = True,
    filter_turnover: bool = False,
    min_turnover: float = 50_000_000,
) -> pd.DataFrame:
    """
    过滤 A 股股票池。

    支持过滤：
    - ST 股票
    - 北交所股票
    - 新股
    - 停牌 / 无效价格
    - 成交额过低股票
    """

    result = df.copy()

    if "代码" in result.columns:
        result["代码"] = result["代码"].astype(str).str.zfill(6)

    # 1. 排除 ST
    if exclude_st and "名称" in result.columns:
        result = result[~result["名称"].str.contains("ST", case=False, na=False)]

    # 2. 排除北交所
    if exclude_bj and "代码" in result.columns:
        result = result[
            ~result["代码"].str.startswith("8")
            & ~result["代码"].str.startswith("4")
        ]

    # 3. 排除新股
    if exclude_new_stock and "ipoDate" in result.columns:
        today = pd.Timestamp(datetime.today().date())

        ipo_dates = pd.to_datetime(result["ipoDate"], errors="coerce")
        listing_days = (today - ipo_dates).dt.days

        result = result[
            listing_days.isna()
            | (listing_days >= new_stock_min_days)
        ]

    # 4. 数值字段转换
    numeric_cols = [
        "最新价",
        "涨跌幅",
        "成交量",
        "成交额",
        "最高",
        "最低",
        "今开",
        "昨收",
    ]

    for col in numeric_cols:
        if col in result.columns:
            result[col] = pd.to_numeric(result[col], errors="coerce")

    # 5. 排除停牌 / 无效报价
    if exclude_suspended:
        if "最新价" in result.columns:
            result = result[result["最新价"].notna()]
            result = result[result["最新价"] > 0]

        if "涨跌幅" in result.columns:
            result = result[result["涨跌幅"].notna()]

        # 如果开高低昨收都有，则过滤明显无效行情
        for col in ["最高", "最低", "昨收"]:
            if col in result.columns:
                result = result[result[col].notna()]
                result = result[result[col] > 0]

    # 6. 排除价格异常
    if exclude_invalid_price:
        if "最新价" in result.columns:
            result = result[result["最新价"] > 0]

        if "最高" in result.columns and "最低" in result.columns:
            result = result[result["最高"] >= result["最低"]]

    # 7. 成交额过滤
    # 注意：mootdx 不一定稳定提供成交额，所以默认不启用
    if filter_turnover and "成交额" in result.columns:
        valid_turnover_count = result["成交额"].notna().sum()

        if valid_turnover_count > 0:
            result = result[result["成交额"].fillna(0) >= min_turnover]

    return result.reset_index(drop=True)