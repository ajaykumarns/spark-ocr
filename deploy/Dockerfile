ARG INDRA_IMAGE=spark-ocr-indra:0.2.0
FROM ${INDRA_IMAGE} AS indra
FROM python:3.12-slim-bookworm@sha256:e697c81897302a4c4333bade000d98038fbb21eb064f8ee1fd42d02ebcd9d337
ENV PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True HF_HUB_DISABLE_XET=1 \
    OCR_MODELS_DIR=/models OCR_CPU_THREADS=4 OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 libgl1 fonts-noto-core \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
RUN apt-get update && apt-get install -y --no-install-recommends pango1.0-tools \
    && rm -rf /var/lib/apt/lists/*
COPY --from=indra /opt/indra /opt/indra
ENV NVIDIA_VISIBLE_DEVICES=all NVIDIA_DRIVER_CAPABILITIES=compute,utility
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir --no-deps . && useradd --uid 10001 --create-home ocr \
    && mkdir /models && chown ocr:ocr /models
USER ocr
ENTRYPOINT ["spark-ocr"]
CMD ["serve"]
