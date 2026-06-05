# main.py

from datetime import datetime

from config import LIMITUP_SPILLOVER_CONFIG, OUTPUT_DIR
from data_layer.market_data import get_realtime_a_share_data
from screeners.limitup_spillover_screener import LimitUpSpilloverScreener


def main():
    print("正在获取 A 股实时行情...")
    market_data = get_realtime_a_share_data(
        use_mootdx=True,
        mootdx_batch_size=80,
        mootdx_sleep_seconds=0.3,
        mootdx_max_batches=None
    )

    print("正在运行涨停扩散选股器...")
    screener = LimitUpSpilloverScreener(LIMITUP_SPILLOVER_CONFIG)

    candidate_pool = screener.screen(
        market_data=market_data,
        context={
            "trade_date": datetime.today().strftime("%Y-%m-%d"),
            "run_time": datetime.now().strftime("%H:%M:%S")
        }
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    today = datetime.today().strftime("%Y%m%d")
    output_file = OUTPUT_DIR / f"limitup_spillover_candidate_pool_{today}.csv"

    candidate_pool.to_csv(output_file, index=False, encoding="utf-8-sig")

    print("候选池生成完成。")
    print(candidate_pool)

    print(f"文件已保存到：{output_file}")


if __name__ == "__main__":
    main()