# Spark OCR

Private local OCR service for Kannada, Hindi, Tamil, and English printed documents.
The service exposes a Mistral-compatible subset of `POST /v1/ocr`, plus one
Streamable HTTP MCP tool. Kannada uses Indra 1.1 on GPU. The other languages use official PaddleOCR models. No cloud OCR
provider or language-model load/unload operation is involved.

## Request path

Direct API: agent -> Bifrost `/v1/ocr` -> this service -> the selected OCR engine.

MCP: agent -> Bifrost MCP gateway -> this service's `extract_document_text` tool
-> Bifrost `/v1/ocr` -> this service's OCR API -> the selected OCR engine.

The API and MCP interface share one process. A separate Indra worker stays warm
inside the same container. It uses an isolated Python environment to keep GPU
ONNX Runtime separate from PaddleOCR dependencies. The MCP tool makes the Bifrost call
before the OCR engine takes its processing lock, so the return path does not
hold that lock or form an inference loop.

The `document-ocr` agent skill lives in the separate private shared skills repo.
It includes a standard-library Python helper for local files. It sends file
bytes directly to the API; base64 does not need to enter the model context.

## API

```json
{
  "model": "mistral/indra-kannada",
  "document": {
    "type": "document_url",
    "document_url": "data:application/pdf;base64,..."
  },
  "pages": [0, 1]
}
```

Default models: `mistral/indra-kannada`, `mistral/paddleocr-hindi`, `mistral/paddleocr-tamil`,
`mistral/paddleocr-english`. Use `image_url` for images. Public HTTP(S) URLs and base64
PDF/PNG/JPEG/WebP/TIFF inputs are supported. Remote private/LAN URLs are refused;
send those documents as data URLs. Page indices are zero-based. Limits are
20 MiB per document, 20 selected pages, and 16 megapixels per image/render.
Large PDFs require explicit page batches. Existing PDF text is used when present.

The response contains `pages[].index`, `pages[].markdown`, and `usage_info`.
`markdown` contains the extracted text with line breaks; this is not a promise
of table structure, correct multi-column reading order, or layout reconstruction.
The requested language selects the engine. Mixed Indic scripts on one
page and automatic language detection are not implemented. Recognizers may also
read English, but mixed-language quality needs document-specific checks.

Unsupported Mistral features return an error. These include table formatting,
image extraction, and document/bounding-box annotations. This is API format
compatibility for the supported subset, not full Mistral feature parity.

## Models and runtime

One shared `PP-OCRv5_mobile_det` detector serves the PaddleOCR models. Recognition uses
`ka_PP-OCRv3_mobile_rec`, `devanagari_PP-OCRv5_mobile_rec`,
`ta_PP-OCRv5_mobile_rec`, and `en_PP-OCRv5_mobile_rec`.
Exact official Hugging Face revisions are in `src/spark_ocr/models.json`.
The Kannada checkpoint's exact name is intentional: the upstream language-code
table inconsistently labels `ka` as Georgian, while the checkpoint is Kannada.

The PaddleOCR ARM64 CPU runtime uses PaddlePaddle 3.2.2 and PaddleOCR 3.3.2. The newer
PaddlePaddle 3.3.1 PyPI release has no Linux ARM64 wheel. Transitive requirements
and hashes are recorded in `requirements.lock`. Requests execute serially.
At most two PaddleOCR recognizer runtimes stay cached.

Kannada uses `indra-ocr==1.1.2`, its pinned `v1.1.0` model revision, and official
ARM64 `onnxruntime-gpu==1.31.1` with CUDA 13. All GPU environment versions and
hashes are in `requirements.indra.in` and `requirements.indra.lock`. Install that
complete lock with `--no-deps`: the GPU package intentionally replaces Indra's
CPU `onnxruntime` dependency. `deploy/Dockerfile.indra` builds this environment;
the main image copies it. GPU libraries were verified on driver 580.178.04.
The container needs NVIDIA Container Toolkit and Docker GPU access.

The worker checks CUDA session initialization and disables runtime provider
fallback. Some ONNX shape and control operations still run on CPU. CUDA kernels
execute the model computation. A missing or failed CUDA runtime returns an error;
the service does not silently switch Kannada to CPU or stop an LLM.
The explicit `mistral/paddleocr-kannada` model remains for baseline comparison.
The MCP tool, bare `kannada` API model, and shared skill select GPU Indra.

## Install and manage with Sparky

Update Sparky on the client and Spark01. On a Sparky source checkout:

```sh
git pull --ff-only
uv tool install --force .
uv run make node-helper
scp dist/sparky.pyz tools/install_node_helper.py spark01-admin:/tmp/
ssh spark01-admin python3 /tmp/install_node_helper.py --archive /tmp/sparky.pyz
```

Use your configured administrator SSH alias in the copy command. The installer keeps a backup and
preserves code offsets used by the running controller. This OCR CLI update
does not require restarting the Sparky controller. The existing client file must
set `admin_ssh_host`, an absolute `remote_root`, and the HTTPS Bifrost `gateway`.

Spark01 needs Git read access to this private repository, Docker Engine, the
Compose plugin with GPU support, NVIDIA Container Toolkit, and administrator
`sudo -n docker` access. It also needs the existing Bifrost files and local admin
API. Do not include passwords or tokens in the Git URL.

```sh
sparky ocr install --repo https://github.com/ajaykumarns/spark-ocr.git --ref main
sparky ocr status
sparky ocr stop
sparky ocr start
sparky ocr status --json
```

Install prepares the models, starts the service, and connects Bifrost and MCP.
It creates a private token only for a new installation. Existing credentials and
model-cache paths are preserved. Use `--ref COMMIT` to install a fixed revision.
The resolved commit appears in status. Later `sparky ocr install` uses the saved
repository and ref. Add `--rebuild` to rebuild cached release images.

Sparky stores the private environment at `<remote_root>/ocr/service.env` and the
selected source at the path in `<remote_root>/ocr/sparky-install.json`. It adopts
existing `ocr/source/deploy/.env` settings. Failed activation attempts to restore
the prior service. Install logs stay in private release folders on Spark01.
Previous source checkouts remain on disk for recovery.

Status does not run inference. Start does not download models or build images.
Stop stops only OCR. Model files remain on disk. Bifrost and MCP remain registered;
requests fail while OCR is stopped. Requests cannot start the service.
No language model is loaded, unloaded, or restarted by these commands.
The API health check does not prove OCR accuracy or reserve GPU memory.
The first Kannada request starts the persistent GPU worker.

### Startup checks

`api_ready: true` in Sparky status confirms the HTTP service. It does not confirm
that a new CUDA context can be allocated. The first Kannada request starts that
worker. CUDA can report out-of-memory even when the container is healthy and
below its own memory limit. Ask the human to review current GPU and RAM capacity.
The service keeps the language model loaded and does not change Kannada to CPU.

The Sparky lifecycle checks passed on 30 October 2026. A later GPU check returned
CUDA out-of-memory during context creation. The LLM and controller stayed running.
See `docs/verification-sparky-2026-10-30.json` for the exact validation limits.

## Manual bootstrap and run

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
after deployment. The container has a 3 GiB memory limit and four CPU cores.
If a request exceeds runtime limits, the service can fail; it never stops an LLM
to make room. No document content or URL is written to service access logs.
Bifrost retains its configured request logging policy.

## Bifrost registration

`config/bifrost.example.json` uses the built-in Mistral provider with its base
URL set to the local OCR service. The installed Bifrost v2.3.2 build rejects
custom providers with `base_provider_type: mistral`, so this deployment reserves
the `mistral` provider namespace for local OCR. No Mistral cloud API is
called. Only OCR and model discovery routes exist on the local service.
Add the private token during deployment. Keep it out of Git.

Register the MCP client with connection type `http`, connection string
`http://127.0.0.1:8097/mcp/`, bearer service header, and only
`extract_document_text` enabled. The MCP tool calls `OCR_BIFROST_URL`.
The gateway's public inference allowlist must include `/v1/ocr`.
Do not replace the existing provider or MCP configuration.
`scripts/ensure_bifrost.py` performs fresh registration or verifies the existing
OCR provider and MCP client. It checks the existing service token and refuses to
overwrite a provider used by another service. Sparky runs this script after start.

For Compose outside Sparky, `.env` remains the default service environment. Set
`OCR_SERVICE_ENV_FILE` to an absolute private environment file when needed.
This setting selects the container environment file. Also pass that file with
Compose `--env-file` for model-cache interpolation.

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
Indra returned exact text on the full-page Kannada and mixed Kannada/English
fixtures. The original tight crop still had stray characters (23.8% normalized
character error, versus PaddleOCR's 33.3%). A scanned PDF is checked separately.
These synthetic tests do not establish accuracy on real user documents.

GPU verification: `scripts/verify_kannada.py` checks the API. Use
`OCR_TEST_BASE`, optional `OCR_TEST_DIRECT=1`, and `OCR_TEST_OUTPUT`. The main
image contains fonts and Pango for correctly shaped Indic fixtures.
