FROM python:3.11-slim

# System libraries OpenCV needs (used by Ultralytics)
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Slow-network friendly: wait longer and retry instead of failing fast
ENV PIP_DEFAULT_TIMEOUT=300 PIP_RETRIES=10

# CPU-only PyTorch, installed first and separately (much smaller than the GPU build).
# The cache mount keeps downloaded files between builds, even failed ones.
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu

COPY requirements/ requirements/
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install \
    -r requirements/base.txt \
    -r requirements/c1.txt \
    -r requirements/c2.txt \
    -r requirements/c3.txt \
    -r requirements/c4.txt
COPY . .

EXPOSE 8000
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]