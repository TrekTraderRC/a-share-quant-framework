# generate_top_related_stocks.py

from __future__ import annotations

from pathlib import Path
from datetime import datetime, timedelta
import time
import argparse

import baostock as bs
import pandas as pd


UNIVERSE_PATH = Path("cache") / "market" / "stock_universe.csv"
OUTPUT_DIR = Path("cache") / "correlation"

WINDOW = 60
TOP_N = 20
LOOKBACK_NATURAL_DAYS = 180
MIN_VALID_DAYS = 45


def convert_plain_code_to_baostock(code: str) -> str:
    """
    普通6位A股代码转BaoStock代码。
    600519 -> sh.600519
    000001 -> sz.000001
    300750 -> sz.300750
    688001 -> sh.688001
    """

    code = str(code).zfill(6)

    if code.startswith("6"):
        return f"sh.{code}"

    return f"sz.{code}"


def load_universe(path: Path = UNIVERSE_PATH) -> pd.DataFrame:
    """
    读取股票池。
    """

    if not path.exists():
        raise FileNotFoundError(
            f"股票池文件不存在: {path}. 请先运行 python generate_stock_universe.py"
        )

    df = pd.read_csv(path, dtype={"代码": str})
    df["代码"] = df["代码"].astype(str).str.zfill(6)

    if "名称" not in df.columns:
        df["名称"] = df["代码"]

    return df


def fetch_close_series(
    plain_code: str,
    stock_name: str,
    start_date: str,
    end_date: str
) -> pd.Series | None:
    """
    使用 BaoStock 获取单只股票的收盘价序列。
    注意：本函数假设外部已经 bs.login()。
    """

    bs_code = convert_plain_code_to_baostock(plain_code)

    rs = bs.query_history_k_data_plus(
        bs_code,
        "date,code,close",
        start_date=start_date,
        end_date=end_date,
        frequency="d",
        adjustflag="2"   # 前复权
    )

    if rs.error_code != "0":
        print(f"[History Error] {plain_code} {stock_name}: {rs.error_msg}")
        return None

    rows = []

    while rs.next():
        rows.append(rs.get_row_data())

    if not rows:
        print(f"[History Empty] {plain_code} {stock_name}: 无历史数据")
        return None

    df = pd.DataFrame(rows, columns=rs.fields)

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["close"] = pd.to_numeric(df["close"], errors="coerce")

    df = df.dropna(subset=["date", "close"])
    df = df.sort_values("date")

    if df.empty:
        return None

    series = pd.Series(
        data=df["close"].values,
        index=df["date"],
        name=str(plain_code).zfill(6)
    )

    return series


def build_close_panel(
    universe: pd.DataFrame,
    start_date: str,
    end_date: str,
    max_stocks: int | None = None,
    request_sleep: float = 0.02
) -> pd.DataFrame:
    """
    下载股票池内所有股票的历史收盘价，并合并成 close panel。
    行：日期
    列：股票代码
    值：收盘价
    """

    if max_stocks is not None:
        universe = universe.head(max_stocks).copy()

    total = len(universe)
    close_series_list = []

    login_result = bs.login()

    if login_result.error_code != "0":
        raise RuntimeError(f"BaoStock 登录失败: {login_result.error_msg}")

    try:
        for idx, row in universe.iterrows():
            code = str(row["代码"]).zfill(6)
            name = str(row.get("名称", ""))

            current_no = len(close_series_list) + 1
            print(f"[{idx + 1}/{total}] 正在获取历史收盘价: {code} {name}")

            try:
                series = fetch_close_series(
                    plain_code=code,
                    stock_name=name,
                    start_date=start_date,
                    end_date=end_date
                )

                if series is not None and not series.empty:
                    close_series_list.append(series)

            except Exception as e:
                print(f"[Fetch Exception] {code} {name}: {e}")

            time.sleep(request_sleep)

    finally:
        bs.logout()

    if not close_series_list:
        raise RuntimeError("没有获取到任何股票历史收盘价。")

    close_panel = pd.concat(close_series_list, axis=1)
    close_panel = close_panel.sort_index()

    return close_panel


def build_returns_panel(close_panel: pd.DataFrame, window: int = WINDOW) -> pd.DataFrame:
    """
    根据收盘价计算日收益率，并取最近 window 个交易日。
    """

    returns = close_panel.pct_change(fill_method=None)
    returns = returns.tail(window)

    valid_counts = returns.notna().sum()
    keep_cols = valid_counts[valid_counts >= MIN_VALID_DAYS].index.tolist()

    returns = returns[keep_cols]

    return returns


def generate_top_related_table(
    returns_panel: pd.DataFrame,
    universe: pd.DataFrame,
    window: int = WINDOW,
    top_n: int = TOP_N
) -> pd.DataFrame:
    """
    计算收益率相关系数，并输出每只股票相关性最高的前 top_n 只。
    """

    print("正在计算相关系数矩阵...")
    corr_matrix = returns_panel.corr(method="pearson", min_periods=MIN_VALID_DAYS)

    name_map = dict(zip(universe["代码"], universe["名称"]))

    records = []
    update_date = datetime.today().strftime("%Y-%m-%d")

    all_codes = corr_matrix.columns.tolist()
    total = len(all_codes)

    print(f"正在生成每只股票 Top {top_n} 相关股票表，共 {total} 只股票...")

    for i, ref_code in enumerate(all_codes, start=1):
        if i % 100 == 0:
            print(f"已处理 {i}/{total}")

        corr_series = corr_matrix[ref_code].dropna()

        # 排除自己
        corr_series = corr_series.drop(index=ref_code, errors="ignore")

        if corr_series.empty:
            continue

        top_related = corr_series.sort_values(ascending=False).head(top_n)

        for rank, (related_code, corr_value) in enumerate(top_related.items(), start=1):
            records.append({
                "ref_code": str(ref_code).zfill(6),
                "ref_name": name_map.get(str(ref_code).zfill(6)),
                "related_code": str(related_code).zfill(6),
                "related_name": name_map.get(str(related_code).zfill(6)),
                "correlation": float(corr_value),
                "rank": rank,
                "window": window,
                "update_date": update_date,
            })

    result = pd.DataFrame(records)

    return result


def main():
    parser = argparse.ArgumentParser(
        description="Generate A-share top related stocks table based on 60-day daily returns correlation."
    )

    parser.add_argument(
        "--max-stocks",
        type=int,
        default=None,
        help="测试用：最多处理多少只股票。默认 None 表示全股票池。"
    )

    parser.add_argument(
        "--window",
        type=int,
        default=WINDOW,
        help="相关性计算窗口，默认60个交易日。"
    )

    parser.add_argument(
        "--top-n",
        type=int,
        default=TOP_N,
        help="每只股票保留相关性最高的前N只，默认20。"
    )

    parser.add_argument(
        "--sleep",
        type=float,
        default=0.02,
        help="每只股票请求后的暂停秒数，默认0.02。"
    )

    args = parser.parse_args()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    end_date = datetime.today().strftime("%Y-%m-%d")
    start_date = (datetime.today() - timedelta(days=LOOKBACK_NATURAL_DAYS)).strftime("%Y-%m-%d")

    print("=" * 80)
    print("A股相关性表生成器")
    print(f"起始日期: {start_date}")
    print(f"结束日期: {end_date}")
    print(f"收益率窗口: {args.window} 个交易日")
    print(f"Top N: {args.top_n}")
    print(f"max_stocks: {args.max_stocks}")
    print("=" * 80)

    universe = load_universe(UNIVERSE_PATH)

    print(f"股票池数量: {len(universe)}")

    close_panel = build_close_panel(
        universe=universe,
        start_date=start_date,
        end_date=end_date,
        max_stocks=args.max_stocks,
        request_sleep=args.sleep
    )

    close_path = OUTPUT_DIR / f"close_panel_{args.window}d.pkl"
    close_panel.to_pickle(close_path)

    print(f"收盘价面板已保存: {close_path}")
    print(f"close_panel shape: {close_panel.shape}")

    returns_panel = build_returns_panel(
        close_panel=close_panel,
        window=args.window
    )

    returns_path = OUTPUT_DIR / f"returns_panel_{args.window}d.pkl"
    returns_panel.to_pickle(returns_path)

    print(f"收益率面板已保存: {returns_path}")
    print(f"returns_panel shape: {returns_panel.shape}")

    top_related = generate_top_related_table(
        returns_panel=returns_panel,
        universe=universe,
        window=args.window,
        top_n=args.top_n
    )

    output_path = OUTPUT_DIR / f"top_related_{args.window}d.csv"
    top_related.to_csv(output_path, index=False, encoding="utf-8-sig")

    print("=" * 80)
    print("相关性表生成完成。")
    print(f"输出文件: {output_path}")
    print(f"记录数量: {len(top_related)}")
    print(top_related.head(30))
    print("=" * 80)


if __name__ == "__main__":
    main()