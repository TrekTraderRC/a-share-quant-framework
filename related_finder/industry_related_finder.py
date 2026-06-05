# related_finder/industry_related_finder.py

import pandas as pd

from related_finder.base_related_finder import BaseRelatedFinder


class IndustryRelatedFinder(BaseRelatedFinder):
    """
    同行业相关股查找器。
    第一版：
    - 如果 market_data 有“行业”字段，则寻找同行业股票；
    - 如果没有“行业”字段，则临时使用全市场涨幅排名作为 fallback。
    """

    name = "industry"

    def find(
        self,
        ref_stock: pd.Series,
        market_data: pd.DataFrame,
        context: dict | None = None
    ) -> pd.DataFrame:

        context = context or {}

        ref_code = str(ref_stock["代码"]).zfill(6)

        df = market_data.copy()
        df["代码"] = df["代码"].astype(str).str.zfill(6)

        # 排除参照股本身
        df = df[df["代码"] != ref_code]

        # 如果有行业字段，就按行业筛选
        if "行业" in df.columns and "行业" in ref_stock.index:
            ref_industry = ref_stock.get("行业")

            if pd.notna(ref_industry):
                industry_df = df[df["行业"] == ref_industry].copy()

                if not industry_df.empty:
                    return industry_df.sort_values("涨跌幅", ascending=False)

        # fallback：没有行业数据时，先返回全市场涨幅靠前股票
        return df.sort_values("涨跌幅", ascending=False)