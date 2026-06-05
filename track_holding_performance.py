# track_holding_performance.py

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
HOLDING_OUTPUT_DIR = Path("outputs") / "tracking"


def find_latest_candidate_pool() -> Path:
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
    date = pd.to_datetime(value, errors="coerce")

    if pd.isna(date):
        raise ValueError(f"无法解析 trade_date: {value}")

    return pd.Timestamp(date.date())


def format_pct(value) -> str:
    if value is None or pd.isna(value):
        return ""

    return f"{float(value) * 100:.2f}%"


def get_holding_bars(
    code: str,
    signal_date: pd.Timestamp,
    search_days: int = 60
) -> tuple[pd.DataFrame, str]:
    """
    获取信号日之后到最新可用交易日的全部日K。
    """

    start_date = signal_date.strftime("%Y-%m-%d")
    end_date = (datetime.today() + timedelta(days=search_days)).strftime("%Y-%m-%d")

    df = get_stock_history_from_baostock(
        code=code,
        start_date=start_date,
        end_date=end_date,
        adjustflag="2"
    )

    if df.empty:
        return pd.DataFrame(), "BaoStock未返回历史行情"

    df["日期"] = pd.to_datetime(df["日期"], errors="coerce")
    df = df.dropna(subset=["日期"])
    df = df.sort_values("日期")

    future_df = df[df["日期"] > signal_date].copy()

    if future_df.empty:
        return pd.DataFrame(), "未找到信号日之后的交易日，可能数据尚未更新"

    return future_df, "OK"


def build_holding_summary(candidate_pool_path: Path) -> pd.DataFrame:
    """
    生成持仓追踪汇总表：
    每只 selected 股票输出一行，表示持有到最新交易日的状态。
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
        print("候选池中没有 selected 记录，无需持仓追踪。")
        return pd.DataFrame()

    records = []
    total = len(selected_df)

    for i, (_, row) in enumerate(selected_df.iterrows(), start=1):
        selected_code = str(row.get("selected_code", "")).zfill(6)
        selected_name = row.get("selected_name", "")

        print(f"[{i}/{total}] 正在持仓追踪: {selected_code} {selected_name}")

        try:
            signal_date = parse_trade_date(row.get("trade_date"))
        except Exception as e:
            records.append({
                "holding_status": "error",
                "tracking_note": f"trade_date解析失败: {e}",
                **row.to_dict()
            })
            continue

        entry_price = pd.to_numeric(row.get("selected_price"), errors="coerce")

        if pd.isna(entry_price) or entry_price <= 0:
            records.append({
                "holding_status": "error",
                "tracking_note": "selected_price无效，无法计算持仓表现",
                **row.to_dict()
            })
            continue

        bars, note = get_holding_bars(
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

        if bars.empty:
            base_record.update({
                "holding_status": "pending",
                "tracking_note": note,
                "latest_trade_date": None,
                "holding_days": 0,
                "latest_close": None,
                "current_return": None,
                "current_return_pct": None,
                "holding_high": None,
                "holding_low": None,
                "max_floating_profit": None,
                "max_floating_profit_pct": None,
                "max_drawdown": None,
                "max_drawdown_pct": None,
            })

            records.append(base_record)
            continue

        latest_bar = bars.iloc[-1]

        latest_trade_date = pd.to_datetime(latest_bar["日期"]).strftime("%Y-%m-%d")
        holding_days = len(bars)

        latest_close = float(latest_bar["收盘"])

        bars["开盘"] = pd.to_numeric(bars["开盘"], errors="coerce")
        bars["最高"] = pd.to_numeric(bars["最高"], errors="coerce")
        bars["最低"] = pd.to_numeric(bars["最低"], errors="coerce")
        bars["收盘"] = pd.to_numeric(bars["收盘"], errors="coerce")

        holding_high = float(bars["最高"].max())
        holding_low = float(bars["最低"].min())

        current_return = latest_close / entry_price - 1
        max_floating_profit = holding_high / entry_price - 1
        max_drawdown = holding_low / entry_price - 1

        latest_open = float(latest_bar["开盘"])
        latest_high = float(latest_bar["最高"])
        latest_low = float(latest_bar["最低"])

        latest_open_return = latest_open / entry_price - 1
        latest_high_return = latest_high / entry_price - 1
        latest_low_return = latest_low / entry_price - 1
        latest_close_return = latest_close / entry_price - 1

        base_record.update({
            "holding_status": "holding",
            "tracking_note": note,

            "latest_trade_date": latest_trade_date,
            "holding_days": holding_days,

            "latest_open": latest_open,
            "latest_high": latest_high,
            "latest_low": latest_low,
            "latest_close": latest_close,

            "latest_open_return": latest_open_return,
            "latest_high_return": latest_high_return,
            "latest_low_return": latest_low_return,
            "latest_close_return": latest_close_return,

            "latest_open_return_pct": format_pct(latest_open_return),
            "latest_high_return_pct": format_pct(latest_high_return),
            "latest_low_return_pct": format_pct(latest_low_return),
            "latest_close_return_pct": format_pct(latest_close_return),

            "current_return": current_return,
            "current_return_pct": format_pct(current_return),

            "holding_high": holding_high,
            "holding_low": holding_low,

            "max_floating_profit": max_floating_profit,
            "max_floating_profit_pct": format_pct(max_floating_profit),

            "max_drawdown": max_drawdown,
            "max_drawdown_pct": format_pct(max_drawdown),
        })

        records.append(base_record)

    result = pd.DataFrame(records)

    return result


def build_holding_daily_detail(candidate_pool_path: Path) -> pd.DataFrame:
    """
    生成持仓每日明细表：
    每只 selected 股票每天一行，用于画曲线或后续更细复盘。
    """

    candidate_pool_path = Path(candidate_pool_path)

    df = pd.read_csv(
        candidate_pool_path,
        dtype={
            "reference_code": str,
            "selected_code": str,
        }
    )

    if df.empty or "status" not in df.columns:
        return pd.DataFrame()

    selected_df = df[df["status"] == "selected"].copy()

    records = []

    for _, row in selected_df.iterrows():
        selected_code = str(row.get("selected_code", "")).zfill(6)
        selected_name = row.get("selected_name", "")

        try:
            signal_date = parse_trade_date(row.get("trade_date"))
        except Exception:
            continue

        entry_price = pd.to_numeric(row.get("selected_price"), errors="coerce")

        if pd.isna(entry_price) or entry_price <= 0:
            continue

        bars, note = get_holding_bars(
            code=selected_code,
            signal_date=signal_date
        )

        if bars.empty:
            continue

        for day_no, (_, bar) in enumerate(bars.iterrows(), start=1):
            trade_date = pd.to_datetime(bar["日期"]).strftime("%Y-%m-%d")

            open_price = float(bar["开盘"])
            high_price = float(bar["最高"])
            low_price = float(bar["最低"])
            close_price = float(bar["收盘"])

            records.append({
                "signal_date": signal_date.strftime("%Y-%m-%d"),
                "trade_date": trade_date,
                "holding_day_no": day_no,

                "reference_code": str(row.get("reference_code", "")).zfill(6),
                "reference_name": row.get("reference_name"),

                "selected_code": selected_code,
                "selected_name": selected_name,
                "entry_price": entry_price,

                "open": open_price,
                "high": high_price,
                "low": low_price,
                "close": close_price,

                "open_return": open_price / entry_price - 1,
                "high_return": high_price / entry_price - 1,
                "low_return": low_price / entry_price - 1,
                "close_return": close_price / entry_price - 1,

                "open_return_pct": format_pct(open_price / entry_price - 1),
                "high_return_pct": format_pct(high_price / entry_price - 1),
                "low_return_pct": format_pct(low_price / entry_price - 1),
                "close_return_pct": format_pct(close_price / entry_price - 1),

                "selected_correlation": row.get("selected_correlation"),
                "tracking_note": note,
            })

    return pd.DataFrame(records)


def print_summary(result: pd.DataFrame) -> None:
    if result.empty:
        print("持仓追踪结果为空。")
        return

    done_df = result[result["holding_status"] == "holding"].copy()

    if done_df.empty:
        print("暂无完成的持仓追踪记录。")
        print(result[["selected_code", "selected_name", "holding_status", "tracking_note"]])
        return

    total = len(done_df)

    profitable_count = (done_df["current_return"] > 0).sum()
    profitable_rate = profitable_count / total if total > 0 else 0

    avg_current = done_df["current_return"].mean()
    avg_max_profit = done_df["max_floating_profit"].mean()
    avg_max_drawdown = done_df["max_drawdown"].mean()

    print("=" * 80)
    print("持仓追踪统计")
    print(f"完成追踪数量: {total}")
    print(f"当前盈利数量: {int(profitable_count)}")
    print(f"当前盈利比例: {profitable_rate * 100:.2f}%")
    print(f"平均当前收益: {avg_current * 100:.2f}%")
    print(f"平均最大浮盈: {avg_max_profit * 100:.2f}%")
    print(f"平均最大回撤: {avg_max_drawdown * 100:.2f}%")
    print("=" * 80)

    show_cols = [
        "selected_code",
        "selected_name",
        "entry_price",
        "latest_trade_date",
        "holding_days",
        "latest_close",
        "current_return_pct",
        "max_floating_profit_pct",
        "max_drawdown_pct",
        "holding_status",
    ]

    existing_cols = [col for col in show_cols if col in done_df.columns]

    print(done_df[existing_cols])


def save_holding_result(
    summary: pd.DataFrame,
    detail: pd.DataFrame,
    candidate_pool_path: Path
) -> tuple[Path, Path]:
    HOLDING_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    stem = candidate_pool_path.stem
    date_part = stem.split("_")[-1]

    summary_path = HOLDING_OUTPUT_DIR / f"holding_tracking_{date_part}.csv"
    detail_path = HOLDING_OUTPUT_DIR / f"holding_tracking_detail_{date_part}.csv"

    summary.to_csv(summary_path, index=False, encoding="utf-8-sig")
    detail.to_csv(detail_path, index=False, encoding="utf-8-sig")

    return summary_path, detail_path


def main():
    parser = argparse.ArgumentParser(
        description="Track holding performance for limit-up spillover candidate pool."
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
    print("涨停扩散候选池：持仓表现追踪")
    print(f"候选池文件: {candidate_pool_path}")
    print("=" * 80)

    summary = build_holding_summary(candidate_pool_path)
    detail = build_holding_daily_detail(candidate_pool_path)

    summary_path, detail_path = save_holding_result(
        summary=summary,
        detail=detail,
        candidate_pool_path=candidate_pool_path
    )

    print_summary(summary)

    print(f"持仓追踪汇总结果已保存到: {summary_path}")
    print(f"持仓追踪每日明细已保存到: {detail_path}")


if __name__ == "__main__":
    main()