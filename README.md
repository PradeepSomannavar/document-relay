# Document Relay

Document Relay is a local browser workspace for sending a document to a model server and reviewing the response. The browser sends the selected file directly to the endpoint you enter. Successful parsed results and filenames are saved in `instance/results.sqlite3` on the app machine and can be reopened or downloaded from **Saved results**. Original uploads are not archived. The app remembers the endpoint in browser storage.

## Start the app

Use Python 3.12 or newer in an activated virtual environment.

```text
python -m pip install -r requirements.txt
python server.py
```

Open `http://127.0.0.1:8765`, enter the full parse URL, choose a file, and select **Parse document**. The endpoint determines which formats it accepts. The UI can forward any file type. A successful response can be downloaded as plain text or JSON.

## Connect a model server

The endpoint accepts a `POST` request with a `multipart/form-data` body and a single field named `file`. It must reply synchronously with JSON or text. For page-by-page display, use this JSON structure. Extra fields are kept in the JSON download.

```json
{"pages": [{"page": 1, "markdown": "Example text", "blocks": []}]}
```

For a separate server, allow the app origin `http://127.0.0.1:8765` in the model server's CORS configuration. An existing model API with a different request format needs an adapter that implements this contract. The browser's Cancel button stops waiting. Work already started on the model server may continue.

## Use the bundled IndicOCR adapter

Accept access to `bodhan-ai/indic-ocr` on Hugging Face, authenticate the CLI, and download the snapshot outside the repository checkout. In the app's virtual environment, install the snapshot's requirements and a matching PyTorch/torchvision build for your GPU as documented in the model's `TROUBLESHOOTING.md`. Then start the app and adapter together.

```text
python server.py --model-dir PATH_TO_INDICOCR_SNAPSHOT
```

Keep the endpoint set to `http://127.0.0.1:8765/parse`. The adapter renders PDFs and reads Pillow-supported raster images, including multi-frame TIFF. It returns reading order, bounding boxes, and Markdown for each page. PDF geometry is estimated from the rendered page by the model. Native Office files and other formats require an endpoint that supports them. The adapter processes one request at a time, limits uploads to 64 MiB, and removes intermediate files after each request. The development server listens on loopback. For a second local app origin, set `RELAY_ALLOWED_ORIGINS` to a comma-separated list of exact origins before starting the adapter.
