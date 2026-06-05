# data_layer/historical_data.py

from datetime import datetime, timedelta

import baostock as bs
import pandas as pd


def convert_code_to_baostock(code: str) -> str:
    """
    将普通 A 股代码转换为 BaoStock 格式。

    Examples:
    600519 -> sh.600519
    000001 -> sz.000001
    300750 -> sz.300750
    688001 -> sh.688001
    """

    code = str(code).zfill(6)

    if code.startswith("6"):
        return f"sh.{code}"

    return f"sz.{code}"


def get_stock_history_from_baostock(
    code: str,
    start_date: str,
    end_date: str,
    adjustflag: str = "2"
) -> pd.DataFrame:
    """
    使用 BaoStock 获取单只 A 股历史日线行情。

    Parameters
    ----------
    code:
        普通 6 位股票代码，例如 600519。
    start_date:
        起始日期，格式 YYYY-MM-DD。
    end_date:
        结束日期，格式 YYYY-MM-DD。
    adjustflag:
        复权类型：
        1 = 后复权
        2 = 前复权
        3 = 不复权
    """

    bs_code = convert_code_to_baostock(code)

    login_result = bs.login()

    if login_result.error_code != "0":
        raise RuntimeError(f"BaoStock 登录失败: {login_result.error_msg}")

    try:
        rs = bs.query_history_k_data_plus(
            bs_code,
            "date,code,open,high,low,close,volume,amount,adjustflag",
            start_date=start_date,
            end_date=end_date,
            frequency="d",
            adjustflag=adjustflag
        )

        if rs.error_code != "0":
            raise RuntimeError(f"BaoStock 查询失败: {rs.error_msg}")

        data_list = []

        while rs.next():
            data_list.append(rs.get_row_data())

        df = pd.DataFrame(data_list, columns=rs.fields)

    finally:
        bs.logout()

    if df.empty:
        return df

    df = df.rename(columns={
        "date": "日期",
        "code": "baostock_code",
        "open": "开盘",
        "high": "最高",
        "low": "最低",
        "close": "收盘",
        "volume": "成交量",
        "amount": "成交额",
        "adjustflag": "复权状态",
    })

    df["代码"] = str(code).zfill(6)

    numeric_cols = ["开盘", "最高", "最低", "收盘", "成交量", "成交额"]

    for col in numeric_cols:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df["日期"] = pd.to_datetime(df["日期"], errors="coerce")

    df = df.dropna(subset=["日期", "收盘"])
    df = df.sort_values("日期").reset_index(drop=True)

    return df


def get_recent_history(
    code: str,
    lookback_days: int = 160
) -> pd.DataFrame:
    """
    获取最近一段时间的历史行情。

    这里用自然日向前推 lookback_days，
    目的是覆盖足够多的交易日，例如 160 个自然日通常足够覆盖 20-60 个交易日。
    """

    end_date = datetime.today().strftime("%Y-%m-%d")
    start_date = (datetime.today() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")

    return get_stock_history_from_baostock(
        code=code,
        start_date=start_date,
        end_date=end_date,
        adjustflag="2"
    )


def calculate_recent_volatility(
    code: str,
    window: int = 20,
    lookback_days: int = 160
) -> float | None:
    """
    计算最近 window 个交易日的收益率标准差。

    Returns
    -------
    float | None
        最近 window 个交易日收益率标准差。
        如果数据不足或获取失败，则返回 None。
    """

    try:
        df = get_recent_history(
            code=code,
            lookback_days=lookback_days
        )

        if df.empty:
            print(f"[BaoStock Volatility Warning] {code}: 历史数据为空")
            return None

        if len(df) < window + 1:
            print(f"[BaoStock Volatility Warning] {code}: 历史数据不足，len={len(df)}")
            return None

        df["收盘"] = pd.to_numeric(df["收盘"], errors="coerce")
        df["return"] = df["收盘"].pct_change()

        vol = df["return"].tail(window).std()

        if pd.isna(vol):
            return None

        return float(vol)

    except Exception as e:
        print(f"[BaoStock Volatility Error] {code}: {e}")
        return None