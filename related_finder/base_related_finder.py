# related_finder/base_related_finder.py

from abc import ABC, abstractmethod
import pandas as pd


class BaseRelatedFinder(ABC):
    """
    相关股票查找器基础接口。
    """

    name = "base_related_finder"

    def __init__(self, config: dict):
        self.config = config

    @abstractmethod
    def find(
        self,
        ref_stock: pd.Series,
        market_data: pd.DataFrame,
        context: dict | None = None
    ) -> pd.DataFrame:
        """
        输入参照股，输出相关候选股票。
        """
        pass