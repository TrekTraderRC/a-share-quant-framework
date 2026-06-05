# data_layer/market_data.py

from pathlib import Path
import time

import akshare as ak
import pandas as pd

from data_layer.stock_universe import load_stock_universe


def normalize_market_columns(df: pd.DataFrame) -> pd.DataFrame:
    """
    统一行情字段格式。
    """

    result = df.copy()

    rename_map = {
        "股票代码": "代码",
        "股票名称": "名称",
        "最新价": "最新价",
        "涨跌幅": "涨跌幅",
        "涨跌额": "涨跌额",
        "成交量": "成交量",
        "成交额": "成交额",
        "振幅": "振幅",
        "最高": "最高",
        "最低": "最低",
        "今开": "今开",
        "昨收": "昨收",
    }

    result = result.rename(columns=rename_map)

    if "代码" in result.columns:
        result["代码"] = result["代码"].astype(str).str.extract(r"(\d{6})")[0]
        result["代码"] = result["代码"].astype(str).str.zfill(6)

    numeric_cols = [
        "最新价",
        "涨跌幅",
        "涨跌额",
        "成交量",
        "成交额",
        "振幅",
        "最高",
        "最低",
        "今开",
        "昨收",
    ]

    for col in numeric_cols:
        if col in result.columns:
            result[col] = pd.to_numeric(result[col], errors="coerce")

    required_cols = ["代码", "名称", "最新价", "涨跌幅"]
    missing_cols = [col for col in required_cols if col not in result.columns]

    if missing_cols:
        raise ValueError(f"行情数据缺少必要字段: {missing_cols}")

    return result


def get_realtime_from_mootdx_universe(
    universe_path: str | Path | None = None,
    batch_size: int = 80,
    sleep_seconds: float = 0.3,
    max_batches: int | None = None
) -> pd.DataFrame:
    """
    使用 mootdx 对股票池进行分批实时行情扫描。

    参数：
    - universe_path: stock_universe.csv 路径
    - batch_size: 每批请求股票数量
    - sleep_seconds: 每批之间等待时间
    - max_batches: 测试用，限制最多请求多少批；None 表示全量扫描
    """

    from mootdx.quotes import Quotes

    if universe_path is None:
        universe_path = Path("cache") / "market" / "stock_universe.csv"

    universe = load_stock_universe(universe_path)

    if universe.empty:
        raise ValueError("股票池为空。")

    universe["代码"] = universe["代码"].astype(str).str.zfill(6)

    symbols = universe["代码"].tolist()

    client = Quotes.factory(market="std")

    all_data = []
    total = len(symbols)
    batch_no = 0

    print(f"mootdx 准备扫描股票数量：{total}")

    for start in range(0, total, batch_size):
        batch_no += 1

        if max_batches is not None and batch_no > max_batches:
            print(f"已达到 max_batches={max_batches}，停止继续扫描。")
            break

        batch = symbols[start:start + batch_size]

        print(
            f"正在获取 mootdx 第 {batch_no} 批："
            f"{start + 1}-{min(start + batch_size, total)} / {total}"
        )

        try:
            df = client.quotes(symbol=batch)

            if df is not None and not df.empty:
                all_data.append(df)

        except Exception as e:
            print(f"mootdx 第 {batch_no} 批获取失败：{e}")

        time.sleep(sleep_seconds)

    if not all_data:
        raise RuntimeError("mootdx 未获取到任何行情数据。")

    raw_df = pd.concat(all_data, ignore_index=True)

    result = raw_df.copy()

    result["代码"] = result["code"].astype(str).str.zfill(6)
    result["最新价"] = pd.to_numeric(result["price"], errors="coerce")
    result["昨收"] = pd.to_numeric(result["last_close"], errors="coerce")
    result["今开"] = pd.to_numeric(result["open"], errors="coerce")
    result["最高"] = pd.to_numeric(result["high"], errors="coerce")
    result["最低"] = pd.to_numeric(result["low"], errors="coerce")

    if "volume" in result.columns:
        result["成交量"] = pd.to_numeric(result["volume"], errors="coerce")
    elif "vol" in result.columns:
        result["成交量"] = pd.to_numeric(result["vol"], errors="coerce")
    else:
        result["成交量"] = None

    # 计算涨跌幅
    result["涨跌幅"] = (result["最新价"] / result["昨收"] - 1) * 100

    # 合并名称、市场、行业
    merge_cols = ["代码"]

    for col in ["名称", "市场", "行业"]:
        if col in universe.columns:
            merge_cols.append(col)

    result = result.merge(
        universe[merge_cols],
        on="代码",
        how="left"
    )

    if "成交额" not in result.columns:
        result["成交额"] = None

    final_cols = [
        "代码",
        "名称",
        "最新价",
        "涨跌幅",
        "成交量",
        "成交额",
        "最高",
        "最低",
        "今开",
        "昨收",
        "行业",
    ]

    existing_cols = [col for col in final_cols if col in result.columns]

    final_df = result[existing_cols].copy()
    final_df = normalize_market_columns(final_df)

    return final_df


def get_realtime_from_akshare() -> pd.DataFrame:
    """
    使用 AKShare 获取实时行情。
    """

    df = ak.stock_zh_a_spot_em()
    return normalize_market_columns(df)


def get_realtime_from_efinance() -> pd.DataFrame:
    """
    使用 efinance 获取实时行情。
    """

    import efinance as ef

    df = ef.stock.get_realtime_quotes()
    return normalize_market_columns(df)


def get_realtime_from_local_csv(csv_path: str | Path) -> pd.DataFrame:
    """
    从本地 CSV 读取行情数据。
    """

    csv_path = Path(csv_path)

    if not csv_path.exists():
        raise FileNotFoundError(f"本地行情文件不存在: {csv_path}")

    df = pd.read_csv(csv_path, dtype={"代码": str})
    return normalize_market_columns(df)


def get_realtime_a_share_data(
    max_retries: int = 2,
    sleep_seconds: int = 2,
    use_local_fallback: bool = True,
    use_mootdx: bool = True,
    mootdx_batch_size: int = 80,
    mootdx_sleep_seconds: float = 0.3,
    mootdx_max_batches: int | None = None
) -> pd.DataFrame:
    """
    获取 A 股实时行情。

    顺序：
    1. mootdx 全股票池分批扫描
    2. AKShare
    3. efinance
    4. local CSV fallback
    """

    errors = []

    if use_mootdx:
        try:
            print("正在尝试 mootdx 全股票池分批实时行情扫描...")

            df = get_realtime_from_mootdx_universe(
                batch_size=mootdx_batch_size,
                sleep_seconds=mootdx_sleep_seconds,
                max_batches=mootdx_max_batches
            )

            if df.empty:
                raise ValueError("mootdx 返回空数据。")

            print(f"mootdx 实时行情获取成功，共 {len(df)} 条。")

            return df

        except Exception as e:
            errors.append(f"mootdx: {e}")
            print(f"mootdx 获取失败：{e}")

    for attempt in range(1, max_retries + 1):
        try:
            print(f"正在尝试 AKShare 实时行情，第 {attempt}/{max_retries} 次...")
            df = get_realtime_from_akshare()

            if df.empty:
                raise ValueError("AKShare 返回空数据。")

            print(f"AKShare 实时行情获取成功，共 {len(df)} 条。")

            return df

        except Exception as e:
            errors.append(f"AKShare attempt {attempt}: {e}")
            print(f"AKShare 获取失败：{e}")

            if attempt < max_retries:
                time.sleep(sleep_seconds)

    try:
        print("正在尝试备用数据源 efinance...")
        df = get_realtime_from_efinance()

        if df.empty:
            raise ValueError("efinance 返回空数据。")

        print(f"efinance 实时行情获取成功，共 {len(df)} 条。")

        return df

    except Exception as e:
        errors.append(f"efinance: {e}")
        print(f"efinance 获取失败：{e}")

    if use_local_fallback:
        try:
            print("正在使用本地 CSV 行情数据 fallback...")

            local_path = Path("cache") / "market" / "mock_realtime_market.csv"
            df = get_realtime_from_local_csv(local_path)

            print(f"本地行情数据读取成功，共 {len(df)} 条。")

            return df

        except Exception as e:
            errors.append(f"local_csv: {e}")
            print(f"本地 CSV fallback 失败：{e}")

    raise RuntimeError(
        "所有行情数据源均获取失败：\n"
        + "\n".join(errors)
    )