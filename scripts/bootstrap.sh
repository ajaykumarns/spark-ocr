#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
: "${OCR_MODELS_HOST_DIR:?Set OCR_MODELS_HOST_DIR to an absolute model-cache directory}"
mkdir -p "$OCR_MODELS_HOST_DIR"
docker build -f deploy/Dockerfile.indra -t spark-ocr-indra:0.2.0 .
docker build -f deploy/Dockerfile -t spark-ocr:0.2.0 .
# Model downloads are an explicit bootstrap operation. API requests cannot
# fetch weights or start/stop any language-model server.
docker run --rm --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e HF_HUB_DISABLE_XET=1 \
  -v "$OCR_MODELS_HOST_DIR:/models" spark-ocr:0.2.0 bootstrap
