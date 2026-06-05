# app.py

from __future__ import annotations

from pathlib import Path
from datetime import datetime
import subprocess
import sys
import glob

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent

WEB_DIR = BASE_DIR / "web"
CANDIDATE_POOL_DIR = BASE_DIR / "outputs" / "candidate_pool"
TRACKING_DIR = BASE_DIR / "outputs" / "tracking"
CORRELATION_DIR = BASE_DIR / "cache" / "correlation"

app = FastAPI(title="A Share Quant Framework Dashboard")

app.mount("/web", StaticFiles(directory=WEB_DIR), name="web")


class RunScreenerRequest(BaseModel):
    foundation_rule: str = "correlation_60d"
    screener: str = "limitup_spillover"
    mode: str = "realtime_1440"


class RunTrackingRequest(BaseModel):
    candidate_pool_file: str


class RunCorrelationRequest(BaseModel):
    window: int = 60
    top_n: int = 20
    max_stocks: int | None = None


class RunTrackingRequest(BaseModel):
    candidate_pool_file: str


class RunHoldingTrackingRequest(BaseModel):
    candidate_pool_file: str


def run_command(command: list[str]) -> dict:
    """
    执行本地 Python 命令，并返回 stdout/stderr。
    强制使用 UTF-8，避免 Windows 下中文输出导致 UnicodeEncodeError。
    """

    import os

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    process = subprocess.run(
        command,
        cwd=BASE_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )

    return {
        "returncode": process.returncode,
        "stdout": process.stdout,
        "stderr": process.stderr,
    }


def latest_file(pattern: str) -> Path | None:
    files = sorted(glob.glob(pattern), reverse=True)

    if not files:
        return None

    return Path(files[0])


def read_csv_as_records(path: Path) -> dict:
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")

    df = pd.read_csv(path, dtype=str).fillna("")

    return {
        "file": path.name,
        "rows": df.to_dict(orient="records"),
        "columns": df.columns.tolist(),
        "row_count": len(df),
    }


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


@app.get("/api/foundation-rules")
def foundation_rules():
    """
    基础规则列表。
    """

    top_related_path = CORRELATION_DIR / "top_related_60d.csv"
    exists = top_related_path.exists()

    return [
        {
            "id": "correlation_60d",
            "name": "60日收益率相关性",
            "description": "基于最近60个交易日每日收益率计算股票之间的Pearson相关系数。",
            "file": str(top_related_path.relative_to(BASE_DIR)),
            "exists": exists,
            "suggested_update_frequency": "每3个月更新一次",
        },
        {
            "id": "industry",
            "name": "同行业",
            "description": "基于股票行业分类寻找相关股票。",
            "exists": False,
            "suggested_update_frequency": "行业分类变化较低，可低频更新",
        },
    ]


@app.get("/api/screeners")
def screeners():
    """
    选股机制列表。
    """

    return [
        {
            "id": "limitup_spillover",
            "name": "涨停板扩散",
            "description": "先找涨停且波动率较高的参照股，再从相关股票中寻找涨幅最高且未涨停的候选股。",
            "supported_foundation_rules": ["correlation_60d", "industry"],
        }
    ]


@app.post("/api/run/correlation")
def run_correlation(req: RunCorrelationRequest):
    """
    手动更新相关性基础表。
    三个月更新一次即可，不需要每天执行。
    """

    command = [
        sys.executable,
        "generate_top_related_stocks.py",
        "--window",
        str(req.window),
        "--top-n",
        str(req.top_n),
    ]

    if req.max_stocks is not None:
        command.extend(["--max-stocks", str(req.max_stocks)])

    result = run_command(command)

    if result["returncode"] != 0:
        raise HTTPException(status_code=500, detail=result)

    top_related_path = CORRELATION_DIR / f"top_related_{req.window}d.csv"

    return {
        "status": "success",
        "message": "相关性基础表生成完成",
        "output_file": str(top_related_path.relative_to(BASE_DIR)),
        "command_result": result,
    }


@app.post("/api/run/screener")
def run_screener(req: RunScreenerRequest):
    """
    执行选股机制。
    当前第一版只支持 limitup_spillover。
    """

    if req.foundation_rule != "correlation_60d":
        raise HTTPException(
            status_code=400,
            detail="当前第一版只支持 foundation_rule=correlation_60d"
        )

    if req.screener != "limitup_spillover":
        raise HTTPException(
            status_code=400,
            detail="当前第一版只支持 screener=limitup_spillover"
        )

    top_related_path = CORRELATION_DIR / "top_related_60d.csv"

    if not top_related_path.exists():
        raise HTTPException(
            status_code=400,
            detail="top_related_60d.csv 不存在，请先生成60日相关性基础表。"
        )

    result = run_command([sys.executable, "main.py"])

    if result["returncode"] != 0:
        raise HTTPException(status_code=500, detail=result)

    latest = latest_file(str(CANDIDATE_POOL_DIR / "limitup_spillover_candidate_pool_*.csv"))

    if latest is None:
        raise HTTPException(status_code=500, detail="选股脚本运行完成，但未找到输出文件。")

    data = read_csv_as_records(latest)

    return {
        "status": "success",
        "message": "选股完成",
        "result_file": latest.name,
        "data": data,
        "command_result": result,
    }


@app.get("/api/candidate-pools")
def list_candidate_pools():
    files = sorted(
        CANDIDATE_POOL_DIR.glob("limitup_spillover_candidate_pool_*.csv"),
        reverse=True
    )

    return [
        {
            "file": f.name,
            "path": str(f.relative_to(BASE_DIR)),
            "modified_time": datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        }
        for f in files
    ]


@app.get("/api/candidate-pools/{filename}")
def get_candidate_pool(filename: str):
    path = CANDIDATE_POOL_DIR / filename
    return read_csv_as_records(path)


@app.post("/api/run/tracking")
def run_tracking(req: RunTrackingRequest):
    """
    对指定 candidate pool 文件执行次日跟踪。
    """

    candidate_path = CANDIDATE_POOL_DIR / req.candidate_pool_file

    if not candidate_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"候选池文件不存在: {candidate_path}"
        )

    result = run_command([
        sys.executable,
        "track_next_day_performance.py",
        "--input",
        str(candidate_path),
    ])

    if result["returncode"] != 0:
        raise HTTPException(status_code=500, detail=result)

    date_part = candidate_path.stem.split("_")[-1]
    tracking_path = TRACKING_DIR / f"next_day_tracking_{date_part}.csv"

    if not tracking_path.exists():
        raise HTTPException(status_code=500, detail="跟踪脚本运行完成，但未找到tracking输出文件。")

    data = read_csv_as_records(tracking_path)

    return {
        "status": "success",
        "message": "跟踪完成",
        "result_file": tracking_path.name,
        "data": data,
        "command_result": result,
    }

@app.post("/api/run/holding-tracking")
def run_holding_tracking(req: RunHoldingTrackingRequest):
    """
    对指定 candidate pool 文件执行持仓追踪。
    """

    candidate_path = CANDIDATE_POOL_DIR / req.candidate_pool_file

    if not candidate_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"候选池文件不存在: {candidate_path}"
        )

    result = run_command([
        sys.executable,
        "track_holding_performance.py",
        "--input",
        str(candidate_path),
    ])

    if result["returncode"] != 0:
        raise HTTPException(status_code=500, detail=result)

    date_part = candidate_path.stem.split("_")[-1]
    holding_path = TRACKING_DIR / f"holding_tracking_{date_part}.csv"

    if not holding_path.exists():
        raise HTTPException(
            status_code=500,
            detail="持仓追踪脚本运行完成，但未找到holding输出文件。"
        )

    data = read_csv_as_records(holding_path)

    return {
        "status": "success",
        "message": "持仓追踪完成",
        "result_file": holding_path.name,
        "data": data,
        "command_result": result,
    }


@app.get("/api/holding-tracking-files")
def list_holding_tracking_files():
    files = sorted(
        TRACKING_DIR.glob("holding_tracking_*.csv"),
        reverse=True
    )

    # 排除 detail 文件
    files = [
        f for f in files
        if not f.name.startswith("holding_tracking_detail_")
    ]

    return [
        {
            "file": f.name,
            "path": str(f.relative_to(BASE_DIR)),
            "modified_time": datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        }
        for f in files
    ]


@app.get("/api/holding-tracking-files/{filename}")
def get_holding_tracking_file(filename: str):
    path = TRACKING_DIR / filename
    return read_csv_as_records(path)

@app.get("/api/tracking-files")
def list_tracking_files():
    files = sorted(
        TRACKING_DIR.glob("next_day_tracking_*.csv"),
        reverse=True
    )

    return [
        {
            "file": f.name,
            "path": str(f.relative_to(BASE_DIR)),
            "modified_time": datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        }
        for f in files
    ]


@app.get("/api/tracking-files/{filename}")
def get_tracking_file(filename: str):
    path = TRACKING_DIR / filename
    return read_csv_as_records(path)