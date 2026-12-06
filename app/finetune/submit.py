"""提交百炼微调任务（默认 dry-run，绝不静默产生费用）。

流程（对齐第 10 章 10.3 节）：
    1. 校验数据：先跑 app.finetune.prepare，确认 train/val 就绪；
    2. 上传文件：POST /api/v1/files 拿到 file_id（微调接口只认 file_id，不认本地路径）；
    3. 提交任务：POST /api/v1/fine-tunes（必须显式 --confirm）；
    4. 监控任务：--status <job_id> 查询 queued/running/succeeded/failed；
    5. 部署与验证：拿到 ft-xxxx 模型 ID 后用 app.finetune.evaluate 对比；
    6. 停止部署：验证完必须停，否则按小时持续计费。

【费用警告】训练按 token 计费；部署为在线服务后按小时持续计费，不调用也在扣费。

用法：
    uv run python -m app.finetune.submit                     # dry-run，只打印计划
    uv run python -m app.finetune.submit --confirm --yes     # 真实提交（会扣费）
    uv run python -m app.finetune.submit --status <job_id>   # 查询任务状态
    uv run python -m app.finetune.submit --deploy <model> --plan <plan>
    uv run python -m app.finetune.submit --undeploy <deployment_id>
"""

import argparse
import json
import sys
from pathlib import Path

import httpx

from app.config import settings

DATA_DIR = Path("finetune_data")
NATIVE_BASE = "https://dashscope.aliyuncs.com/api/v1"
HYPER_PARAMETERS = {
    "n_epochs": 2,          # 小数据集 2~3 轮，轮数过多必过拟合
    "learning_rate": 1e-4,  # LoRA 常用量级
    # 百炼对开源基座要求 batch_size ∈ [8, 1024]（实测小于 8 会 400）
    "batch_size": 8,
}


def _headers() -> dict:
    """鉴权头（Key 只从环境变量/配置读取，不落盘）。"""
    if not settings.dashscope_api_key:
        print("[错误] 未配置 DASHSCOPE_API_KEY")
        sys.exit(1)
    return {"Authorization": f"Bearer {settings.dashscope_api_key}"}


def upload_file(path: Path) -> str:
    """上传训练文件并返回 file_id。

    Args:
        path: 本地 jsonl 路径。

    Returns:
        str: 百炼文件 ID。

    Raises:
        RuntimeError: 上传失败或响应里没有 file_id。
    """
    with path.open("rb") as fh:
        resp = httpx.post(
            f"{NATIVE_BASE}/files",
            headers=_headers(),
            files={"file": (path.name, fh, "application/jsonl")},
            data={"purpose": "fine-tune"},
            timeout=180,
        )
    if resp.status_code != 200:
        raise RuntimeError(f"上传失败 {resp.status_code}: {resp.text[:300]}")
    payload = resp.json()
    uploaded = (payload.get("data") or {}).get("uploaded_files") or []
    if not uploaded:
        detail = json.dumps(payload, ensure_ascii=False)[:300]
        raise RuntimeError(f"上传响应里没有 file_id：{detail}")
    return uploaded[0]["file_id"]


def build_request_body(base_model: str, train_id: str, val_id: str = "") -> dict:
    """组装微调任务请求体。

    Args:
        base_model: 基座模型（如 qwen-turbo-lora）。
        train_id: 训练集 file_id。
        val_id: 验证集 file_id（可空）。

    Returns:
        dict: 请求体。
    """
    body = {
        "model": base_model,
        "training_file_ids": [train_id],
        "hyper_parameters": dict(HYPER_PARAMETERS),
    }
    if val_id:
        body["validating_file_ids"] = [val_id]
    return body


def dry_run(base_model: str) -> None:
    """只打印计划，不发任何网络请求。"""
    print("=" * 60)
    print("[dry-run] 只打印计划，不上传、不提交、不计费")
    print("=" * 60)
    print(f"基座模型：{base_model}")
    print(f"训练集  ：{DATA_DIR / 'train.jsonl'}")
    print(f"验证集  ：{DATA_DIR / 'val.jsonl'}")
    print(f"超参    ：{json.dumps(HYPER_PARAMETERS, ensure_ascii=False)}")
    print("-" * 60)
    print("真实提交流程：")
    print("  1. uv run python -m app.finetune.prepare              # 校验并切分数据")
    print("  2. uv run python -m app.finetune.submit --confirm --yes")
    print("  3. uv run python -m app.finetune.submit --status <job_id>")
    print("  4. uv run python -m app.finetune.evaluate --candidate ft-xxxx")
    print("  5. 验证完到百炼控制台停止部署（否则持续计费）")


def submit(base_model: str, assume_yes: bool = False) -> dict:
    """上传文件并真实提交任务。

    Args:
        base_model: 基座模型。
        assume_yes: 跳过交互式二次确认（CI/脚本用）。

    Returns:
        dict: 接口响应。
    """
    if not assume_yes:
        answer = input(
            f"即将提交真实微调任务（会产生费用），基座模型 {base_model}。\n"
            "确认提交？输入大写 YES 继续："
        )
        if answer != "YES":
            print("[已取消] 未提交任何任务。")
            sys.exit(0)

    train_id = upload_file(DATA_DIR / "train.jsonl")
    print(f"[submit] 训练集已上传：{train_id}")
    val_path = DATA_DIR / "val.jsonl"
    val_id = ""
    if val_path.exists() and val_path.stat().st_size > 0:
        val_id = upload_file(val_path)
        print(f"[submit] 验证集已上传：{val_id}")

    body = build_request_body(base_model, train_id, val_id)
    resp = httpx.post(
        settings.finetune_api_url, headers=_headers(), json=body, timeout=60
    )
    return {"status_code": resp.status_code, "body": resp.json()}


def query_status(job_id: str) -> dict:
    """查询微调任务状态。"""
    resp = httpx.get(
        f"{settings.finetune_api_url}/{job_id}", headers=_headers(), timeout=30
    )
    return {"status_code": resp.status_code, "body": resp.json()}


def create_deployment(model: str, plan: str, capacity: int = 1) -> dict:
    """把微调模型部署为在线服务（按小时计费，验证完必须停）。

    Args:
        model: 微调产物模型名（形如 qwen3-8b-ft-xxxx）。
        plan: 部署套餐。实测该字段必填且接口未提供可选值列表，
            需从百炼控制台部署页确认后填入。
        capacity: 实例数。

    Returns:
        dict: 接口响应。
    """
    resp = httpx.post(
        f"{NATIVE_BASE}/deployments",
        headers=_headers(),
        json={"model": model, "plan": plan, "capacity": capacity},
        timeout=60,
    )
    return {"status_code": resp.status_code, "body": resp.json()}


def delete_deployment(deployment_id: str) -> dict:
    """停止部署（验证完必须调用，否则持续按小时计费）。"""
    resp = httpx.delete(
        f"{NATIVE_BASE}/deployments/{deployment_id}", headers=_headers(), timeout=60
    )
    return {"status_code": resp.status_code, "body": resp.json()}


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="提交/查询百炼微调任务")
    parser.add_argument("--confirm", action="store_true", help="真实提交（会产生费用）")
    parser.add_argument("--yes", action="store_true", help="跳过交互式确认")
    parser.add_argument("--status", default="", help="查询指定任务 ID 的状态")
    parser.add_argument("--base-model", default="", help="覆盖基座模型")
    parser.add_argument("--deploy", default="", help="把微调模型部署为在线服务（需配合 --plan）")
    parser.add_argument("--plan", default="", help="部署套餐（从百炼控制台确认）")
    parser.add_argument("--undeploy", default="", help="停止部署（验证完必须执行）")
    args = parser.parse_args()

    if args.status:
        print(json.dumps(query_status(args.status), ensure_ascii=False, indent=2))
        return
    if args.deploy:
        if not args.plan:
            print("[错误] --deploy 需要同时给 --plan（部署套餐，从百炼控制台确认）")
            sys.exit(1)
        print(json.dumps(create_deployment(args.deploy, args.plan),
                         ensure_ascii=False, indent=2))
        return
    if args.undeploy:
        print(json.dumps(delete_deployment(args.undeploy),
                         ensure_ascii=False, indent=2))
        return

    for name in ("train.jsonl", "val.jsonl"):
        path = DATA_DIR / name
        if not path.exists():
            print(f"[错误] 数据文件不存在：{path}")
            print("请先运行：")
            print("  uv run python -m app.finetune.synth")
            print("  uv run python -m app.finetune.prepare")
            sys.exit(1)

    base_model = args.base_model or settings.finetune_base_model
    if args.confirm:
        result = submit(base_model, assume_yes=args.yes)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        dry_run(base_model)


if __name__ == "__main__":
    main()
