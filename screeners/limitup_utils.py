# screeners/limitup_utils.py

import pandas as pd


def get_limitup_threshold(code: str, name: str = "") -> float:
    """
    根据股票代码判断涨停幅度。
    第一版简化规则：
    - ST: 5%
    - 创业板 / 科创板: 20%
    - 北交所: 30%
    - 其他主板: 10%
    """

    code = str(code).zfill(6)
    name = str(name)

    if "ST" in name.upper():
        return 5.0

    if code.startswith("300") or code.startswith("301"):
        return 20.0

    if code.startswith("688"):
        return 20.0

    if code.startswith("8") or code.startswith("4"):
        return 30.0

    return 10.0


def is_limitup(row: pd.Series, tolerance: float = 0.2) -> bool:
    """
    判断某只股票是否涨停。
    """

    code = str(row.get("代码", "")).zfill(6)
    name = str(row.get("名称", ""))

    pct_change = pd.to_numeric(row.get("涨跌幅", None), errors="coerce")

    if pd.isna(pct_change):
        return False

    threshold = get_limitup_threshold(code, name)

    return float(pct_change) >= threshold - tolerance