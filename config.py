# config.py

from pathlib import Path

# 项目根目录
BASE_DIR = Path(__file__).resolve().parent

# 输出目录
OUTPUT_DIR = BASE_DIR / "outputs" / "candidate_pool"

# 缓存目录
CACHE_DIR = BASE_DIR / "cache"

# 涨停扩散选股器参数
LIMITUP_SPILLOVER_CONFIG = {
    # =========================
    # 1. 参照股筛选参数
    # =========================

    # 参照股数量：从涨停股中选择波动率最高的前 N 只
    "reference_count": 10,

    # 波动率窗口，单位：交易日
    # 当前用于参照股排序，默认使用最近20个交易日波动率
    "volatility_window": 20,

    # False = 使用 BaoStock 历史行情计算真实波动率
    # True = 开发测试时用当日涨幅代替波动率
    "use_mock_volatility": False,

    # 涨停判断容忍度
    # 例如主板10%涨停，设置0.2表示涨幅 >= 9.8% 即可视为涨停附近
    "limitup_tolerance": 0.2,


    # =========================
    # 2. 相关股查找参数
    # =========================

    # related_finder 可选：
    # "industry"     = 同行业查找
    # "correlation"  = 最近60个交易日收益率相关性查找
    "related_finder": "correlation",

    # 每个参照股最终展示/判断几个候选股
    # 你的原始逻辑是甲一、甲二、甲三，所以这里保留3
    "candidate_count": 3,

    # 相关性表路径
    "correlation_table_path": str(CACHE_DIR / "correlation" / "top_related_60d.csv"),

    # 先从相关性表里取前多少只相关股票作为候选池
    # 然后再按当天涨幅排序，从中选出前 candidate_count 只
    "correlation_pool_size": 20,


    # =========================
    # 3. 股票池过滤参数
    # =========================

    # 是否排除 ST 股票
    "exclude_st": True,

    # 是否排除北交所股票
    "exclude_bj": True,

    # 是否排除新股
    # 第一版可以先 False，后面我们可以按上市天数过滤
    "exclude_new_stock": False,

    # 新股过滤天数
    # 如果 exclude_new_stock=True，则排除上市未满 N 个自然日的股票
    "new_stock_min_days": 60,

    # 是否排除停牌/无效报价股票
    "exclude_suspended": True,

    # 是否排除价格异常股票
    "exclude_invalid_price": True,

    # 是否过滤成交额
    # mootdx 不一定稳定提供成交额，所以默认 False
    "filter_turnover": False,

    # 最低成交额，单位：元
    # 只有 filter_turnover=True 且成交额字段有效时才启用
    "min_turnover": 50_000_000,


    # =========================
    # 4. 输出与调试参数
    # =========================

    # 是否允许同一只股票被多个参照股重复选中
    # 建议 False：同一只股票当天只入池一次
    "allow_duplicate_selected": False,

    # 是否保留 skipped 记录
    # True 适合研究和视频展示，可以看到为什么跳过
    # False 只输出真正入池的股票
    "keep_skipped_records": True,
}