# Spark OCR

Private CPU OCR service for Kannada, Hindi, Tamil, and English printed documents.
The service exposes a Mistral-compatible subset of `POST /v1/ocr`, plus one
Streamable HTTP MCP tool. It uses official PaddleOCR models. No cloud OCR
provider or language-model load/unload operation is involved.

## Request path

Direct API: agent -> Bifrost `/v1/ocr` -> this service -> PaddleOCR.

MCP: agent -> Bifrost MCP gateway -> this service's `extract_document_text` tool
-> Bifrost `/v1/ocr` -> this service's OCR API -> PaddleOCR.

The API and MCP interface share one process. The MCP tool makes the Bifrost call
before the OCR engine takes its processing lock, so the return path does not
hold that lock or form an inference loop.

The `document-ocr` agent skill lives in the separate private shared skills repo.
It includes a standard-library Python helper for local files. It sends file
bytes directly to the API; base64 does not need to enter the model context.

## API

```json
{
  "model": "mistral/paddleocr-kannada",
  "document": {
    "type": "document_url",
    "document_url": "data:application/pdf;base64,..."
  },
  "pages": [0, 1]
}
```

Models: `mistral/paddleocr-kannada`, `mistral/paddleocr-hindi`, `mistral/paddleocr-tamil`,
`mistral/paddleocr-english`. Use `image_url` for images. Public HTTP(S) URLs and base64
PDF/PNG/JPEG/WebP/TIFF inputs are supported. Remote private/LAN URLs are refused;
send those documents as data URLs. Page indices are zero-based. Limits are
20 MiB per document, 20 selected pages, and 16 megapixels per image/render.
Large PDFs require explicit page batches. Existing PDF text is used when present.

The response contains `pages[].index`, `pages[].markdown`, and `usage_info`.
`markdown` contains the extracted text with line breaks; this is not a promise
of table structure, correct multi-column reading order, or layout reconstruction.
The selected recognizer determines the main script. Mixed Indic scripts on one
page and automatic language detection are not implemented. Recognizers may also
read English, but mixed-language quality needs document-specific checks.

Unsupported Mistral features return an error. These include table formatting,
image extraction, and document/bounding-box annotations. This is API format
compatibility for the supported subset, not full Mistral feature parity.

## Models and runtime

One shared `PP-OCRv5_mobile_det` detector serves all languages. Recognition uses
`ka_PP-OCRv3_mobile_rec`, `devanagari_PP-OCRv5_mobile_rec`,
`ta_PP-OCRv5_mobile_rec`, and `en_PP-OCRv5_mobile_rec`.
Exact official Hugging Face revisions are in `src/spark_ocr/models.json`.
The Kannada checkpoint's exact name is intentional: the upstream language-code
table inconsistently labels `ka` as Georgian, while the checkpoint is Kannada.

The ARM64 CPU runtime uses PaddlePaddle 3.2.2 and PaddleOCR 3.3.2. The newer
PaddlePaddle 3.3.1 PyPI release has no Linux ARM64 wheel. Transitive requirements
and hashes are recorded in `requirements.lock`. No CUDA or GPU allocation is used.
Requests execute serially. At most two recognizer runtimes stay cached.

## Bootstrap and run

```sh
export OCR_MODELS_HOST_DIR=/absolute/private/path/to/models
sh scripts/bootstrap.sh
cp deploy/service.env.example deploy/.env
# Set a random SPARK_OCR_TOKEN, OCR_BIFROST_URL, and the model path in deploy/.env.
docker compose --env-file deploy/.env -f deploy/compose.yaml up -d
```

Run Docker commands with your normal deployment privileges (`sudo docker` on
the Sparks). The service binds `127.0.0.1:8097`. Its API and `/mcp/` require the private
service bearer token. Bifrost supplies that token. Agents use the existing
Bifrost gateway access policy and do not need the service token.
Model files are downloaded only by bootstrap. Runtime API requests do not
download models. `/health` checks process health; real OCR validation is required
after deployment. The container has a 2 GiB memory limit and four CPU cores.
If a request exceeds runtime limits, the service can fail; it never stops an LLM
to make room. No document content or URL is written to service access logs.
Bifrost retains its configured request logging policy.

## Bifrost registration

`config/bifrost.example.json` uses the built-in Mistral provider with its base
URL set to the local OCR service. The installed Bifrost v2.3.2 build rejects
custom providers with `base_provider_type: mistral`, so this deployment reserves
the `mistral` provider namespace for local PaddleOCR. No Mistral cloud API is
called. Only OCR and model discovery routes exist on the local service.
Add the private token during deployment. Keep it out of Git.

Register the MCP client with connection type `http`, connection string
`http://127.0.0.1:8097/mcp/`, bearer service header, and only
`extract_document_text` enabled. The MCP tool calls `OCR_BIFROST_URL`.
The gateway's public inference allowlist must include `/v1/ocr`.
Do not replace the existing provider or MCP configuration.

## Validation

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
```

Service tests use a fake inference engine for transport and input checks.
Real verification must process printed Kannada, Hindi, Tamil, and English images
through Bifrost, a scanned PDF, page selection, and the registered MCP tool.
Synthetic font fixtures do not establish accuracy on the user's documents.
The initial Kannada fixture had a 33% normalized character error rate. Hindi
and English were exact on those fixtures; Tamil had one character error.
Kannada output requires source checks and is not validated for exact transcription.
