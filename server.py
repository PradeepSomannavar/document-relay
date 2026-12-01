import argparse
import importlib
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

import pymupdf as fitz
from flask import Flask, jsonify, request, send_from_directory
from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError

ROOT = Path(__file__).resolve().parent
app = Flask(__name__, static_folder=None)
app.config['MAX_CONTENT_LENGTH'] = 64 * 1024 * 1024
app.config['TRUSTED_HOSTS'] = ['localhost', '127.0.0.1']
model_lock = Lock()
parser = None
model_path = None
device = 'cuda'


@app.get('/')
def index():
    return send_from_directory(ROOT / 'web', 'index.html')


@app.get('/assets/<path:name>')
def assets(name):
    return send_from_directory(ROOT / 'web', name)


@app.after_request
def cors(response):
    if request.path == '/history' or request.path.startswith('/history/'):
        response.headers['Cache-Control'] = 'no-store'
    origin = request.headers.get('Origin')
    allowed = os.environ.get('RELAY_ALLOWED_ORIGINS', '').split(',')
    if request.path in ('/parse', '/health') and origin and origin in allowed:
        response.headers['Access-Control-Allow-Origin'] = origin
        response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
        response.headers['Vary'] = 'Origin'
    return response


@app.get('/health')
def health():
    return jsonify(adapter_configured=model_path is not None)


@contextmanager
def history_db():
    directory = Path(app.instance_path)
    directory.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(directory / 'results.sqlite3')
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            connection.execute('''CREATE TABLE IF NOT EXISTS results (
                id INTEGER PRIMARY KEY, filename TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                payload TEXT NOT NULL)''')
            yield connection
    finally:
        connection.close()


@app.get('/history')
def list_history():
    before = request.args.get('before', type=int)
    with history_db() as db:
        rows = db.execute('''SELECT id, filename, created_at FROM results
            WHERE (? IS NULL OR id < ?) ORDER BY id DESC LIMIT 21''', (before, before)).fetchall()
    return jsonify(results=[dict(row) for row in rows[:20]],
                   next_before=rows[19]['id'] if len(rows) > 20 else None)


@app.post('/history')
def save_history():
    origin = request.headers.get('Origin')
    if origin and origin != request.host_url.rstrip('/'):
        return jsonify(error='Results can only be saved from the local app.'), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get('filename'), str) or not body['filename'] or 'result' not in body:
        return jsonify(error='Provide a filename and a parsed result.'), 400
    with history_db() as db:
        cursor = db.execute('INSERT INTO results (filename, payload) VALUES (?, ?)',
                            (body['filename'], json.dumps(body['result'], ensure_ascii=False)))
    return jsonify(id=cursor.lastrowid), 201


@app.get('/history/<int:result_id>')
def open_history(result_id):
    with history_db() as db:
        row = db.execute('SELECT filename, payload FROM results WHERE id = ?', (result_id,)).fetchone()
    if row is None:
        return jsonify(error='Saved result not found.'), 404
    return jsonify(filename=row['filename'], result=json.loads(row['payload']))


def render_pages(source, directory):
    path = directory / 'page.png'
    with source.open('rb') as stream:
        is_pdf = b'%PDF-' in stream.read(1024)
    if is_pdf:
        with fitz.open(source) as document:
            if document.needs_pass:
                raise ValueError('Unlock the PDF before uploading it.')
            for page in document:
                scale = min(3, 2300 / max(page.rect.width, page.rect.height))
                page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).save(path)
                yield path
        return
    with Image.open(source) as image:
        for frame in ImageSequence.Iterator(image):
            page = ImageOps.exif_transpose(frame).convert('RGB')
            page.thumbnail((2300, 2300))
            page.save(path)
            yield path


def get_parser():
    global parser
    if parser is None:
        sys.path.insert(0, str(model_path))
        module = importlib.import_module('indic_ocr')
        candidate = module.IndicOCR.from_pretrained(model_path, device=device, max_new_tokens=768)
        candidate.recognizer.backend.batch_size = 1
        parser = candidate
    return parser


@app.errorhandler(413)
def too_large(error):
    return jsonify(error='The request exceeds the 64 MiB limit.'), 413


@app.post('/parse')
def parse():
    if request.headers.get('Origin') and request.headers['Origin'] not in (
        request.host_url.rstrip('/'), *os.environ.get('RELAY_ALLOWED_ORIGINS', '').split(',')
    ):
        return jsonify(error='The app origin is not allowed by this adapter.'), 403
    if model_path is None:
        return jsonify(error='Configure an external endpoint or start this server with --model-dir.'), 503
    uploaded = request.files.get('file')
    if not uploaded or not uploaded.filename:
        return jsonify(error='Upload one file in the multipart field named file.'), 400
    try:
        with tempfile.TemporaryDirectory(prefix='document-relay-') as temporary:
            directory = Path(temporary)
            source = directory / 'upload'
            uploaded.save(source)
            pages = []
            with model_lock:
                for number, path in enumerate(render_pages(source, directory), 1):
                    result = get_parser().parse(str(path))
                    result['page'] = number
                    result.pop('image', None)
                    for block in result['blocks']:
                        block['text'] = block['text'].replace('\u2581', ' ')
                    result['markdown'] = result['markdown'].replace('\u2581', ' ')
                    pages.append(result)
            return jsonify(filename=uploaded.filename, pages=pages)
    except (UnidentifiedImageError, Image.DecompressionBombError, fitz.FileDataError):
        return jsonify(error='The IndicOCR adapter accepts readable PDFs and raster images.'), 415
    except ValueError as error:
        return jsonify(error=str(error)), 422
    except Exception:
        app.logger.exception('Document parsing failed')
        return jsonify(error='Parsing failed. Check the model server log for details.'), 500


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--port', type=int, default=8765)
    cli.add_argument('--model-dir', type=Path)
    cli.add_argument('--device', default='cuda')
    options = cli.parse_args()
    if options.model_dir:
        model_path = options.model_dir.resolve()
        if not (model_path / 'indic_ocr.py').is_file():
            cli.error('--model-dir must point to a downloaded IndicOCR snapshot')
    device = options.device
    app.run(host='127.0.0.1', port=options.port, threaded=True)
