# ============================================================
# 后端镜像（多阶段构建）
# 构建：docker build -t toy-retail-backend:latest .
# ============================================================

# ---------- 构建阶段：用 uv 装依赖 ----------
FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# uv 的索引源与超时（用于包元数据解析）
ENV UV_DEFAULT_INDEX=https://repo.huaweicloud.com/repository/pypi/simple/ \
    UV_HTTP_TIMEOUT=300

WORKDIR /app

# 先只复制依赖描述文件，利用 Docker 层缓存
COPY pyproject.toml uv.lock ./

# ------------------------------------------------------------
# 把锁文件里的 wheel 下载地址指向国内镜像 —— 必需，否则构建会失败
# ------------------------------------------------------------
# 为什么必须替换：uv.lock 为每个 wheel 记录了【绝对下载地址】
# （files.pythonhosted.org），uv 会优先使用这些绝对地址而不是索引源配置；
# 而该域名在国内实测只有约 2 KB/s，构建必然超时。
# 镜像地址用 ARG 暴露，需要时可用 --build-arg 覆盖。
# 只改构建时的副本 —— 仓库里的 uv.lock 保持官方地址以确保可移植性。
ARG PYPI_MIRROR=https://repo.huaweicloud.com/repository/pypi/
RUN sed -i "s|https://files.pythonhosted.org/packages/|${PYPI_MIRROR}packages/|g" uv.lock

RUN uv sync --frozen --no-install-project --no-dev

# ---------- 运行阶段 ----------
FROM python:3.12-slim

WORKDIR /app

# 从构建阶段拷贝虚拟环境
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH"

# 运行时代码
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
COPY scripts ./scripts
COPY kb ./kb

# 安全基线：以非 root 用户运行
RUN useradd --create-home --shell /bin/bash appuser \
 && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health')"

# 启动前自动迁移 + 种子 + 灌知识库，然后起服务
CMD ["python", "scripts/bootstrap.py"]
