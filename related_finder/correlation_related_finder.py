# related_finder/correlation_related_finder.py

from pathlib import Path

import pandas as pd

from related_finder.base_related_finder import BaseRelatedFinder
from data_layer.correlation_data import (
    load_top_related_table,
    get_related_codes_by_correlation,
)


class CorrelationRelatedFinder(BaseRelatedFinder):
    """
    基于最近60日收益率相关系数的相关股票查找器。

    逻辑：
    1. 从 top_related_60d.csv 中找到参照股相关性最高的前 N 只；
    2. 与当前实时行情 market_data 合并；
    3. 返回这些相关股票的实时行情；
    4. 后续由 screener 按当日涨幅排序并选择未涨停者。
    """

    name = "correlation"

    def __init__(self, config: dict):
        super().__init__(config)

        table_path = config.get(
            "correlation_table_path",
            Path("cache") / "correlation" / "top_related_60d.csv"
        )

        self.table_path = Path(table_path)
        self.top_related_table = load_top_related_table(self.table_path)

    def find(
        self,
        ref_stock: pd.Series,
        market_data: pd.DataFrame,
        context: dict | None = None
    ) -> pd.DataFrame:

        ref_code = str(ref_stock["代码"]).zfill(6)

        top_n = self.config.get("correlation_pool_size", 20)

        related_table = get_related_codes_by_correlation(
            ref_code=ref_code,
            table=self.top_related_table,
            top_n=top_n
        )

        if related_table.empty:
            return pd.DataFrame()

        related_codes = related_table["related_code"].astype(str).str.zfill(6).tolist()

        df = market_data.copy()
        df["代码"] = df["代码"].astype(str).str.zfill(6)

        result = df[df["代码"].isin(related_codes)].copy()

        if result.empty:
            return result

        result = result.merge(
            related_table[["related_code", "correlation", "rank"]],
            left_on="代码",
            right_on="related_code",
            how="left"
        )

        result = result.rename(columns={
            "correlation": "相关系数",
            "rank": "相关性排名",
        })

        result = result.drop(columns=["related_code"], errors="ignore")

        return result