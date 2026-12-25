FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg tzdata && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY muse.py api.py hang.py moi_truong.py ./
ENV PYTHONUTF8=1 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=Asia/Ho_Chi_Minh MUSE_KHO=/kho MUSE_KET_QUA=/ket_qua
ENTRYPOINT ["python", "muse.py"]
CMD ["xem"]
