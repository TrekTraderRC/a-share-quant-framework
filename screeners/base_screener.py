# screeners/base_screener.py

from abc import ABC, abstractmethod
import pandas as pd


class BaseScreener(ABC):
    """
    所有选股器的基础接口。
    每一个 screener 都应该输入市场数据，输出标准候选池。
    """

    name = "base_screener"

    def __init__(self, config: dict):
        self.config = config

    @abstractmethod
    def screen(self, market_data: pd.DataFrame, context: dict | None = None) -> pd.DataFrame:
        """
        输入市场数据，输出候选股票池。
        """
        pass