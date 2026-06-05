# screeners/limitup_spillover_screener.py

from datetime import datetime

import pandas as pd

from screeners.base_screener import BaseScreener
from screeners.limitup_utils import is_limitup
from data_layer.historical_data import calculate_recent_volatility
from universe.filters import filter_a_share_universe

from related_finder.industry_related_finder import IndustryRelatedFinder
from related_finder.correlation_related_finder import CorrelationRelatedFinder


class LimitUpSpilloverScreener(BaseScreener):
    """
    涨停扩散选股器。

    核心逻辑：
    1. 从当前市场行情中找出涨停股票；
    2. 对涨停股票计算近期历史波动率；
    3. 选出波动率最高的前 N 只作为参照股；
    4. 对每只参照股寻找相关候选股；
       - 可以使用同行业方式 industry；
       - 也可以使用最近60日收益率相关性方式 correlation；
    5. 每组候选股按当日涨幅排序；
    6. 每组选择涨幅最高且未涨停的一只股票入池；
    7. 如果前三只候选股都涨停，则跳过该组；
    8. 本模块只输出候选池，不执行交易。
    """

    name = "limitup_spillover"

    def __init__(self, config: dict):
        super().__init__(config)

        related_finder_name = self.config.get("related_finder", "industry")

        if related_finder_name == "correlation":
            self.related_finder = CorrelationRelatedFinder(config)
        elif related_finder_name == "industry":
            self.related_finder = IndustryRelatedFinder(config)
        else:
            raise ValueError(f"未知 related_finder 类型: {related_finder_name}")

    def screen(
        self,
        market_data: pd.DataFrame,
        context: dict | None = None
    ) -> pd.DataFrame:
        """
        输入实时行情数据，输出候选池。
        """

        context = context or {}

        trade_date = context.get(
            "trade_date",
            datetime.today().strftime("%Y-%m-%d")
        )

        run_time = context.get(
            "run_time",
            datetime.now().strftime("%H:%M:%S")
        )

        # 1. 股票池过滤
        universe = filter_a_share_universe(
            market_data,
            exclude_st=self.config.get("exclude_st", True),
            exclude_bj=self.config.get("exclude_bj", True),
            exclude_new_stock=self.config.get("exclude_new_stock", False),
            new_stock_min_days=self.config.get("new_stock_min_days", 60),
            exclude_suspended=self.config.get("exclude_suspended", True),
            exclude_invalid_price=self.config.get("exclude_invalid_price", True),
            filter_turnover=self.config.get("filter_turnover", False),
            min_turnover=self.config.get("min_turnover", 50_000_000),
        )

        # 2. 找出涨停股
        limitup_df = self._find_limitup_stocks(universe)

        if limitup_df.empty:
            return self._empty_result()

        # 3. 从涨停股中选出波动率最高的前 N 只作为参照股
        reference_df = self._select_reference_stocks(limitup_df)

        if reference_df.empty:
            return self._empty_result()

        records = []
        selected_codes = set()

        keep_skipped_records = self.config.get("keep_skipped_records", True)
        allow_duplicate_selected = self.config.get("allow_duplicate_selected", False)

        # 4. 逐个处理参照股
        for _, ref_stock in reference_df.iterrows():
            record = self._process_one_reference_stock(
                ref_stock=ref_stock,
                market_data=universe,
                trade_date=trade_date,
                run_time=run_time,
                context=context,
                selected_codes=selected_codes,
                allow_duplicate_selected=allow_duplicate_selected,
            )

            if record is None:
                continue

            if record.get("status") == "selected":
                selected_code = record.get("selected_code")

                if selected_code is not None:
                    selected_codes.add(str(selected_code).zfill(6))

                records.append(record)

            elif record.get("status") == "skipped":
                if keep_skipped_records:
                    records.append(record)

        if not records:
            return self._empty_result()

        return pd.DataFrame(records)

    def _find_limitup_stocks(self, market_data: pd.DataFrame) -> pd.DataFrame:
        """
        找出当前涨停股票。
        """

        tolerance = self.config.get("limitup_tolerance", 0.2)

        df = market_data.copy()
        df["is_limitup"] = df.apply(
            lambda row: is_limitup(row, tolerance),
            axis=1
        )

        return df[df["is_limitup"]].copy()

    def _select_reference_stocks(self, limitup_df: pd.DataFrame) -> pd.DataFrame:
        """
        从涨停股中选出波动率最高的前 N 只作为参照股。

        逻辑：
        1. 如果 use_mock_volatility=True，则直接用当日涨跌幅绝对值作为临时波动率；
        2. 如果 use_mock_volatility=False，则使用 BaoStock 历史行情计算真实波动率；
        3. 如果 BaoStock 数据不足或失败，则 fallback 到当日涨跌幅绝对值。
        """

        window = self.config.get("volatility_window", 20)
        reference_count = self.config.get("reference_count", 10)
        use_mock_volatility = self.config.get("use_mock_volatility", False)

        df = limitup_df.copy()

        volatility_values = []

        for _, row in df.iterrows():
            code = str(row["代码"]).zfill(6)

            if use_mock_volatility:
                vol = abs(float(row.get("涨跌幅", 0))) / 100
            else:
                vol = calculate_recent_volatility(
                    code=code,
                    window=window,
                    lookback_days=160
                )

                if vol is None:
                    # fallback：如果 BaoStock 获取失败或数据不足，用当日涨跌幅作为临时代理
                    vol = abs(float(row.get("涨跌幅", 0))) / 100

            volatility_values.append(vol)

        df["volatility"] = volatility_values
        df = df.dropna(subset=["volatility"])

        if df.empty:
            return df

        df = df.sort_values("volatility", ascending=False)

        return df.head(reference_count).copy()

    def _process_one_reference_stock(
        self,
        ref_stock: pd.Series,
        market_data: pd.DataFrame,
        trade_date: str,
        run_time: str,
        context: dict,
        selected_codes: set[str] | None = None,
        allow_duplicate_selected: bool = False,
    ) -> dict | None:
        """
        处理单只参照股。
        """

        candidate_count = self.config.get("candidate_count", 3)
        selected_codes = selected_codes or set()

        related_df = self.related_finder.find(
            ref_stock=ref_stock,
            market_data=market_data,
            context=context
        )

        if related_df is None or related_df.empty:
            return self._format_skipped_record(
                trade_date=trade_date,
                run_time=run_time,
                ref_stock=ref_stock,
                reason="未找到相关候选股"
            )

        related_df = related_df.copy()

        if "代码" in related_df.columns:
            related_df["代码"] = related_df["代码"].astype(str).str.zfill(6)

        # 排除参照股自身
        ref_code = str(ref_stock["代码"]).zfill(6)
        related_df = related_df[related_df["代码"] != ref_code].copy()

        # 如果不允许重复入池，则把已经入池过的股票从候选中排除
        if not allow_duplicate_selected and selected_codes:
            related_df = related_df[
                ~related_df["代码"].astype(str).str.zfill(6).isin(selected_codes)
            ].copy()

        if related_df.empty:
            return self._format_skipped_record(
                trade_date=trade_date,
                run_time=run_time,
                ref_stock=ref_stock,
                reason="相关候选股已为空，可能已被其他参照股选中或仅包含参照股自身"
            )

        # 确保涨跌幅为数值
        related_df["涨跌幅"] = pd.to_numeric(
            related_df["涨跌幅"],
            errors="coerce"
        )

        related_df = related_df.dropna(subset=["涨跌幅"])

        if related_df.empty:
            return self._format_skipped_record(
                trade_date=trade_date,
                run_time=run_time,
                ref_stock=ref_stock,
                reason="相关候选股缺少有效涨跌幅数据"
            )

        # 先按当日涨幅排序，再取前三只候选股
        top_candidates = related_df.sort_values(
            "涨跌幅",
            ascending=False
        ).head(candidate_count).copy()

        if top_candidates.empty:
            return self._format_skipped_record(
                trade_date=trade_date,
                run_time=run_time,
                ref_stock=ref_stock,
                reason="未找到有效前三候选股"
            )

        selected_stock = None
        selected_rank = None

        # 从前三候选里选择涨幅最高且未涨停的一只
        for rank, (_, candidate) in enumerate(top_candidates.iterrows(), start=1):
            if not is_limitup(
                candidate,
                self.config.get("limitup_tolerance", 0.2)
            ):
                selected_stock = candidate
                selected_rank = rank
                break

        if selected_stock is None:
            return self._format_skipped_record(
                trade_date=trade_date,
                run_time=run_time,
                ref_stock=ref_stock,
                candidates=top_candidates,
                reason="前三只候选股全部涨停，跳过该组"
            )

        return self._format_selected_record(
            trade_date=trade_date,
            run_time=run_time,
            ref_stock=ref_stock,
            candidates=top_candidates,
            selected_stock=selected_stock,
            selected_rank=selected_rank
        )

    def _format_selected_record(
        self,
        trade_date: str,
        run_time: str,
        ref_stock: pd.Series,
        candidates: pd.DataFrame,
        selected_stock: pd.Series,
        selected_rank: int
    ) -> dict:
        """
        格式化入池记录。
        """

        record = self._base_record(
            trade_date=trade_date,
            run_time=run_time,
            ref_stock=ref_stock,
            candidates=candidates
        )

        record.update({
            "status": "selected",
            "selected_code": str(selected_stock["代码"]).zfill(6),
            "selected_name": selected_stock.get("名称"),
            "selected_pct_change": selected_stock.get("涨跌幅"),
            "selected_price": selected_stock.get("最新价"),
            "selected_rank_in_group": selected_rank,
            "selected_correlation": selected_stock.get("相关系数", None),
            "selected_corr_rank": selected_stock.get("相关性排名", None),
            "score": selected_stock.get("涨跌幅"),
            "reason": f"候选{selected_rank}涨幅最高且未涨停，进入候选池"
        })

        return record

    def _format_skipped_record(
        self,
        trade_date: str,
        run_time: str,
        ref_stock: pd.Series,
        candidates: pd.DataFrame | None = None,
        reason: str = ""
    ) -> dict:
        """
        格式化跳过记录。
        """

        if candidates is None:
            candidates = pd.DataFrame()

        record = self._base_record(
            trade_date=trade_date,
            run_time=run_time,
            ref_stock=ref_stock,
            candidates=candidates
        )

        record.update({
            "status": "skipped",
            "selected_code": None,
            "selected_name": None,
            "selected_pct_change": None,
            "selected_price": None,
            "selected_rank_in_group": None,
            "selected_correlation": None,
            "selected_corr_rank": None,
            "score": None,
            "reason": reason
        })

        return record

    def _base_record(
        self,
        trade_date: str,
        run_time: str,
        ref_stock: pd.Series,
        candidates: pd.DataFrame
    ) -> dict:
        """
        所有输出记录的基础字段。
        """

        candidate_rows = (
            candidates.to_dict("records")
            if candidates is not None and not candidates.empty
            else []
        )

        def get_candidate_value(index: int, field: str):
            if len(candidate_rows) > index:
                return candidate_rows[index].get(field)
            return None

        def format_pct(value):
            if value is None or pd.isna(value):
                return "N/A"
            try:
                return f"{float(value):.2f}%"
            except Exception:
                return str(value)

        def format_corr(value):
            if value is None or pd.isna(value):
                return "N/A"
            try:
                return f"{float(value):.4f}"
            except Exception:
                return str(value)

        def format_candidate_display(index: int):
            code = self._format_code(get_candidate_value(index, "代码"))
            name = get_candidate_value(index, "名称")
            pct_change = get_candidate_value(index, "涨跌幅")
            corr = get_candidate_value(index, "相关系数")
            corr_rank = get_candidate_value(index, "相关性排名")

            if code is None and name is None:
                return None

            return (
                f"{code} {name} | "
                f"涨幅 {format_pct(pct_change)} | "
                f"相关 {format_corr(corr)} | "
                f"排名 {corr_rank if corr_rank is not None else 'N/A'}"
            )

        return {
            "trade_date": trade_date,
            "run_time": run_time,
            "screener_name": self.name,

            "reference_code": str(ref_stock["代码"]).zfill(6),
            "reference_name": ref_stock.get("名称"),
            "reference_pct_change": ref_stock.get("涨跌幅"),
            "reference_price": ref_stock.get("最新价"),
            "reference_volatility": ref_stock.get("volatility"),
            "reference_industry": ref_stock.get("行业", None),

            # 新增：便于直接阅读的候选股展示列
            "candidate_1_display": format_candidate_display(0),
            "candidate_2_display": format_candidate_display(1),
            "candidate_3_display": format_candidate_display(2),

            # 原有详细字段：候选1
            "candidate_1_code": self._format_code(get_candidate_value(0, "代码")),
            "candidate_1_name": get_candidate_value(0, "名称"),
            "candidate_1_pct_change": get_candidate_value(0, "涨跌幅"),
            "candidate_1_correlation": get_candidate_value(0, "相关系数"),
            "candidate_1_corr_rank": get_candidate_value(0, "相关性排名"),

            # 原有详细字段：候选2
            "candidate_2_code": self._format_code(get_candidate_value(1, "代码")),
            "candidate_2_name": get_candidate_value(1, "名称"),
            "candidate_2_pct_change": get_candidate_value(1, "涨跌幅"),
            "candidate_2_correlation": get_candidate_value(1, "相关系数"),
            "candidate_2_corr_rank": get_candidate_value(1, "相关性排名"),

            # 原有详细字段：候选3
            "candidate_3_code": self._format_code(get_candidate_value(2, "代码")),
            "candidate_3_name": get_candidate_value(2, "名称"),
            "candidate_3_pct_change": get_candidate_value(2, "涨跌幅"),
            "candidate_3_correlation": get_candidate_value(2, "相关系数"),
            "candidate_3_corr_rank": get_candidate_value(2, "相关性排名"),
        }

    @staticmethod
    def _format_code(code_value):
        """
        格式化股票代码，保留6位前导0。
        """

        if code_value is None:
            return None

        try:
            return str(code_value).zfill(6)
        except Exception:
            return code_value

    def _empty_result(self) -> pd.DataFrame:
        """
        返回空结果表。
        """

        return pd.DataFrame(columns=[
            "trade_date",
            "run_time",
            "screener_name",

            "reference_code",
            "reference_name",
            "reference_pct_change",
            "reference_price",
            "reference_volatility",
            "reference_industry",

            "candidate_1_display",
            "candidate_2_display",
            "candidate_3_display",

            "candidate_1_code",
            "candidate_1_name",
            "candidate_1_pct_change",
            "candidate_1_correlation",
            "candidate_1_corr_rank",

            "candidate_2_code",
            "candidate_2_name",
            "candidate_2_pct_change",
            "candidate_2_correlation",
            "candidate_2_corr_rank",

            "candidate_3_code",
            "candidate_3_name",
            "candidate_3_pct_change",
            "candidate_3_correlation",
            "candidate_3_corr_rank",

            "status",
            "selected_code",
            "selected_name",
            "selected_pct_change",
            "selected_price",
            "selected_rank_in_group",
            "selected_correlation",
            "selected_corr_rank",
            "score",
            "reason",
        ])