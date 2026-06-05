# track_next_day_performance.py

from __future__ import annotations

import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

from pathlib import Path
from datetime import datetime, timedelta
import argparse

import pandas as pd

from data_layer.historical_data import get_stock_history_from_baostock


CANDIDATE_POOL_DIR = Path("outputs") / "candidate_pool"
TRACKING_OUTPUT_DIR = Path("outputs") / "tracking"


def find_latest_candidate_pool() -> Path:
    """
    自动寻找最新的候选池 CSV 文件。
    """

    files = sorted(
        CANDIDATE_POOL_DIR.glob("limitup_spillover_candidate_pool_*.csv"),
        reverse=True
    )

    if not files:
        raise FileNotFoundError(
            f"没有找到候选池文件，请检查目录: {CANDIDATE_POOL_DIR}"
        )

    return files[0]


def parse_trade_date(value) -> pd.Timestamp:
    """
    解析 trade_date 字段。
    """

    date = pd.to_datetime(value, errors="coerce")

    if pd.isna(date):
        raise ValueError(f"无法解析 trade_date: {value}")

    return pd.Timestamp(date.date())


def format_pct(value) -> str:
    """
    将小数格式化为百分比字符串。
    """

    if value is None or pd.isna(value):
        return ""

    return f"{float(value) * 100:.2f}%"


def get_next_trading_day_bar(
    code: str,
    signal_date: pd.Timestamp,
    search_days: int = 15
) -> tuple[pd.Series | None, str]:
    """
    获取信号日之后的下一个交易日K线。

    返回：
    - next_bar: 下一交易日行情
    - note: 说明
    """

    start_date = signal_date.strftime("%Y-%m-%d")
    end_date = (signal_date + timedelta(days=search_days)).strftime("%Y-%m-%d")

    df = get_stock_history_from_baostock(
        code=code,
        start_date=start_date,
        end_date=end_date,
        adjustflag="2"
    )

    if df.empty:
        return None, "BaoStock未返回历史行情"

    df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
    df = df.dropna(subset=["日期"])
    df = df.sort_values("日期")

    future_df = df[df["日期"] > signal_date].copy()

    if future_df.empty:
        return None, "未找到信号日之后的交易日，可能次日数据尚未更新"

    return future_df.iloc[0], "OK"


def build_tracking_table(candidate_pool_path: Path) -> pd.DataFrame:
    """
    根据候选池文件生成次日表现跟踪表。
    """

    candidate_pool_path = Path(candidate_pool_path)

    if not candidate_pool_path.exists():
        raise FileNotFoundError(f"候选池文件不存在: {candidate_pool_path}")

    df = pd.read_csv(
        candidate_pool_path,
        dtype={
            "reference_code": str,
            "selected_code": str,
            "candidate_1_code": str,
            "candidate_2_code": str,
            "candidate_3_code": str,
        }
    )

    if df.empty:
        return pd.DataFrame()

    if "status" not in df.columns:
        raise ValueError("候选池文件缺少 status 字段。")

    selected_df = df[df["status"] == "selected"].copy()

    if selected_df.empty:
        print("候选池中没有 selected 记录，无需跟踪。")
        return pd.DataFrame()

    records = []

    total = len(selected_df)

    for i, (_, row) in enumerate(selected_df.iterrows(), start=1):
        selected_code = str(row.get("selected_code", "")).zfill(6)
        selected_name = row.get("selected_name", "")

        print(f"[{i}/{total}] 正在跟踪: {selected_code} {selected_name}")

        try:
            signal_date = parse_trade_date(row.get("trade_date"))
        except Exception as e:
            records.append({
                "status": "error",
                "tracking_note": f"trade_date解析失败: {e}",
                **row.to_dict()
            })
            continue

        entry_price = pd.to_numeric(row.get("selected_price"), errors="coerce")

        if pd.isna(entry_price) or entry_price <= 0:
            records.append({
                "status": "error",
                "tracking_note": "selected_price无效，无法计算次日表现",
                **row.to_dict()
            })
            continue

        next_bar, note = get_next_trading_day_bar(
            code=selected_code,
            signal_date=signal_date
        )

        base_record = {
            "signal_date": signal_date.strftime("%Y-%m-%d"),
            "reference_code": str(row.get("reference_code", "")).zfill(6),
            "reference_name": row.get("reference_name"),
            "reference_pct_change": row.get("reference_pct_change"),
            "reference_volatility": row.get("reference_volatility"),

            "selected_code": selected_code,
            "selected_name": selected_name,
            "entry_price": entry_price,
            "selected_pct_change": row.get("selected_pct_change"),
            "selected_correlation": row.get("selected_correlation"),
            "selected_corr_rank": row.get("selected_corr_rank"),
            "selected_rank_in_group": row.get("selected_rank_in_group"),

            "candidate_1_display": row.get("candidate_1_display"),
            "candidate_2_display": row.get("candidate_2_display"),
            "candidate_3_display": row.get("candidate_3_display"),
            "reason": row.get("reason"),
        }

        if next_bar is None:
            base_record.update({
                "tracking_status": "pending",
                "tracking_note": note,
                "next_trade_date": None,
                "next_open": None,
                "next_high": None,
                "next_low": None,
                "next_close": None,
                "next_open_return": None,
                "next_high_return": None,
                "next_low_return": None,
                "next_close_return": None,
                "max_floating_profit": None,
                "max_intraday_drawdown": None,
                "continued_up": None,
            })

            records.append(base_record)
            continue

        next_trade_date = pd.to_datetime(next_bar["日期"]).strftime("%Y-%m-%d")
        next_open = float(next_bar["开盘"])
        next_high = float(next_bar["最高"])
        next_low = float(next_bar["最低"])
        next_close = float(next_bar["收盘"])

        next_open_return = next_open / entry_price - 1
        next_high_return = next_high / entry_price - 1
        next_low_return = next_low / entry_price - 1
        next_close_return = next_close / entry_price - 1

        max_floating_profit = next_high_return
        max_intraday_drawdown = next_low_return
        continued_up = next_close > entry_price

        base_record.update({
            "tracking_status": "done",
            "tracking_note": note,

            "next_trade_date": next_trade_date,
            "next_open": next_open,
            "next_high": next_high,
            "next_low": next_low,
            "next_close": next_close,

            "next_open_return": next_open_return,
            "next_high_return": next_high_return,
            "next_low_return": next_low_return,
            "next_close_return": next_close_return,

            "next_open_return_pct": format_pct(next_open_return),
            "next_high_return_pct": format_pct(next_high_return),
            "next_low_return_pct": format_pct(next_low_return),
            "next_close_return_pct": format_pct(next_close_return),

            "max_floating_profit": max_floating_profit,
            "max_floating_profit_pct": format_pct(max_floating_profit),

            "max_intraday_drawdown": max_intraday_drawdown,
            "max_intraday_drawdown_pct": format_pct(max_intraday_drawdown),

            "continued_up": continued_up,
            "continued_up_text": "是" if continued_up else "否",
        })

        records.append(base_record)

    result = pd.DataFrame(records)

    return result


def print_summary(result: pd.DataFrame) -> None:
    """
    打印简要统计。
    """

    if result.empty:
        print("跟踪结果为空。")
        return

    done_df = result[result["tracking_status"] == "done"].copy()

    if done_df.empty:
        print("暂无完成的次日跟踪记录。可能次日行情尚未更新。")
        print(result[["selected_code", "selected_name", "tracking_status", "tracking_note"]])
        return

    total = len(done_df)
    win_count = done_df["continued_up"].sum()
    win_rate = win_count / total if total > 0 else 0

    avg_open = done_df["next_open_return"].mean()
    avg_high = done_df["next_high_return"].mean()
    avg_close = done_df["next_close_return"].mean()
    avg_drawdown = done_df["max_intraday_drawdown"].mean()

    print("=" * 80)
    print("次日跟踪统计")
    print(f"完成跟踪数量: {total}")
    print(f"继续上涨数量: {int(win_count)}")
    print(f"继续上涨比例: {win_rate * 100:.2f}%")
    print(f"平均次日开盘涨幅: {avg_open * 100:.2f}%")
    print(f"平均次日最高涨幅: {avg_high * 100:.2f}%")
    print(f"平均次日收盘涨幅: {avg_close * 100:.2f}%")
    print(f"平均最大回撤/最低浮动收益: {avg_drawdown * 100:.2f}%")
    print("=" * 80)

    show_cols = [
        "selected_code",
        "selected_name",
        "entry_price",
        "next_trade_date",
        "next_open_return_pct",
        "next_high_return_pct",
        "next_low_return_pct",
        "next_close_return_pct",
        "continued_up_text",
    ]

    existing_cols = [col for col in show_cols if col in done_df.columns]

    print(done_df[existing_cols])


def save_tracking_result(
    result: pd.DataFrame,
    candidate_pool_path: Path
) -> Path:
    """
    保存跟踪结果。
    """

    TRACKING_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # 从候选池文件名中提取日期
    stem = candidate_pool_path.stem
    date_part = stem.split("_")[-1]

    output_path = TRACKING_OUTPUT_DIR / f"next_day_tracking_{date_part}.csv"

    result.to_csv(output_path, index=False, encoding="utf-8-sig")

    return output_path


def main():
    parser = argparse.ArgumentParser(
        description="Track next-day performance for limit-up spillover candidate pool."
    )

    parser.add_argument(
        "--input",
        type=str,
        default=None,
        help="候选池CSV路径。默认自动使用 outputs/candidate_pool 下最新文件。"
    )

    args = parser.parse_args()

    if args.input:
        candidate_pool_path = Path(args.input)
    else:
        candidate_pool_path = find_latest_candidate_pool()

    print("=" * 80)
    print("涨停扩散候选池：次日表现跟踪")
    print(f"候选池文件: {candidate_pool_path}")
    print("=" * 80)

    result = build_tracking_table(candidate_pool_path)

    output_path = save_tracking_result(
        result=result,
        candidate_pool_path=candidate_pool_path
    )

    print_summary(result)

    print(f"跟踪结果已保存到: {output_path}")


if __name__ == "__main__":
    main()