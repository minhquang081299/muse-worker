FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg tzdata && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
ENV PYTHONUTF8=1 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=Asia/Ho_Chi_Minh MUSE_WORKER_NGOAI=1 MUSE_KHO=/kho MUSE_KET_QUA=/ket_qua
ENTRYPOINT ["muse-worker"]
CMD ["xem"]
