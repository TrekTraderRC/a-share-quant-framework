# data_layer/stock_universe.py

from pathlib import Path
from datetime import datetime

import baostock as bs
import pandas as pd


def convert_baostock_code_to_plain(code: str) -> str:
    """
    将 BaoStock 格式代码转换为普通6位代码。

    示例：
    sh.600519 -> 600519
    sz.000001 -> 000001
    """

    code = str(code)

    if "." in code:
        return code.split(".")[-1]

    return code.zfill(6)


def detect_market_from_code(code: str) -> str:
    """
    根据股票代码判断市场。
    """

    code = str(code).zfill(6)

    if code.startswith("6"):
        return "SH"

    if code.startswith(("0", "2", "3")):
        return "SZ"

    if code.startswith(("4", "8")):
        return "BJ"

    return "UNKNOWN"


def get_a_share_stock_universe_from_baostock(
    include_bj: bool = False,
    only_listed: bool = True
) -> pd.DataFrame:
    """
    使用 BaoStock 获取 A 股股票基础列表。

    输出字段：
    - 代码
    - 名称
    - 市场
    - baostock_code
    - ipoDate
    - outDate
    - type
    - status
    - 行业
    """

    login_result = bs.login()

    if login_result.error_code != "0":
        raise RuntimeError(f"BaoStock 登录失败: {login_result.error_msg}")

    try:
        rs = bs.query_stock_basic()

        if rs.error_code != "0":
            raise RuntimeError(f"BaoStock 查询股票基础信息失败: {rs.error_msg}")

        rows = []

        while rs.next():
            rows.append(rs.get_row_data())

        df = pd.DataFrame(rows, columns=rs.fields)

    finally:
        bs.logout()

    if df.empty:
        return df

    # BaoStock 常见字段：
    # code, code_name, ipoDate, outDate, type, status

    df["代码"] = df["code"].apply(convert_baostock_code_to_plain)
    df["名称"] = df["code_name"]
    df["市场"] = df["代码"].apply(detect_market_from_code)
    df["baostock_code"] = df["code"]

    # type=1 通常表示股票；指数、基金等会是其他类型
    if "type" in df.columns:
        df = df[df["type"] == "1"].copy()

    # status=1 通常表示上市状态
    if only_listed and "status" in df.columns:
        df = df[df["status"] == "1"].copy()

    if not include_bj:
        df = df[df["市场"].isin(["SH", "SZ"])].copy()

    # 第一版行业先留空，后续单独做 industry_data.py
    if "行业" not in df.columns:
        df["行业"] = None

    df["update_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    final_cols = [
        "代码",
        "名称",
        "市场",
        "baostock_code",
        "ipoDate",
        "outDate",
        "type",
        "status",
        "行业",
        "update_time",
    ]

    existing_cols = [col for col in final_cols if col in df.columns]

    result = df[existing_cols].copy()
    result = result.sort_values("代码").reset_index(drop=True)

    return result


def save_stock_universe(
    output_path: str | Path,
    include_bj: bool = False,
    only_listed: bool = True
) -> pd.DataFrame:
    """
    获取并保存 A 股股票池。
    """

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    df = get_a_share_stock_universe_from_baostock(
        include_bj=include_bj,
        only_listed=only_listed
    )

    df.to_csv(output_path, index=False, encoding="utf-8-sig")

    return df


def load_stock_universe(csv_path: str | Path) -> pd.DataFrame:
    """
    从本地 CSV 读取股票池。
    """

    csv_path = Path(csv_path)

    if not csv_path.exists():
        raise FileNotFoundError(f"股票池文件不存在: {csv_path}")

    df = pd.read_csv(csv_path, dtype={"代码": str})

    df["代码"] = df["代码"].astype(str).str.zfill(6)

    return df