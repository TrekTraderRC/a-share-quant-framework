# data_layer/correlation_data.py

from pathlib import Path

import pandas as pd


DEFAULT_CORRELATION_PATH = Path("cache") / "correlation" / "top_related_60d.csv"


def load_top_related_table(
    path: str | Path = DEFAULT_CORRELATION_PATH
) -> pd.DataFrame:
    """
    读取相关性 Top N 表。
    """

    path = Path(path)

    if not path.exists():
        raise FileNotFoundError(
            f"相关性表不存在: {path}. 请先运行 python generate_top_related_stocks.py"
        )

    df = pd.read_csv(
        path,
        dtype={
            "ref_code": str,
            "related_code": str,
        }
    )

    df["ref_code"] = df["ref_code"].astype(str).str.zfill(6)
    df["related_code"] = df["related_code"].astype(str).str.zfill(6)

    if "rank" in df.columns:
        df["rank"] = pd.to_numeric(df["rank"], errors="coerce")

    if "correlation" in df.columns:
        df["correlation"] = pd.to_numeric(df["correlation"], errors="coerce")

    return df


def get_related_codes_by_correlation(
    ref_code: str,
    table: pd.DataFrame,
    top_n: int = 20
) -> pd.DataFrame:
    """
    根据 ref_code 从相关性表中取前 top_n 个相关股票。
    """

    ref_code = str(ref_code).zfill(6)

    result = table[table["ref_code"] == ref_code].copy()

    if result.empty:
        return result

    result = result.sort_values("rank").head(top_n)

    return result