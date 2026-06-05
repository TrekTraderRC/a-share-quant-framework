# generate_stock_universe.py

from pathlib import Path

from data_layer.stock_universe import save_stock_universe


def main():
    output_path = Path("cache") / "market" / "stock_universe.csv"

    print("正在从 BaoStock 获取全部 A 股股票代码列表...")

    df = save_stock_universe(
        output_path=output_path,
        include_bj=False,      # 第一版先只做沪深，不含北交所
        only_listed=True       # 只保留当前上市股票
    )

    print("股票池生成完成。")
    print(f"股票数量：{len(df)}")
    print(df.head())
    print(df.tail())
    print(f"文件已保存到：{output_path}")


if __name__ == "__main__":
    main()