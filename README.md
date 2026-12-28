# Godot PCK Compressor


A desktop app for compressing Godot web builds: shrinks `.pck` and `.wasm` files and automatically patches the engine loader so the game can decompress them in the browser.

> Windows desktop app: a native window with a web UI inside (FastAPI + pywebview). Interface in English and Russian.

## Download

Get the latest archive from [Releases](https://github.com/Babadzaki4an/Godot-PCK-Compressor/releases), unzip it and run `Godot-PCK-Compressor.exe`.

## Features

- **Gzip compression** (levels 0–9) — decompression in the browser via [pako](https://github.com/nodeca/pako).
- **Brotli compression** (levels 0–11) — decompression via the built-in `brotli_inflate.min.js` decoder.
- **ZStandard compression** (levels 1–22) — decompression via the built-in `zstd_inflate.min.js` decoder.
- Separate compression levels for `.wasm` and `.pck`.
- **JS patching**: the build's main JS file is modified so compressed `.wasm`/`.pck` files are decompressed when the game loads.
- A decoder (`pako_inflate.min.js` / `brotli_inflate.min.js` / `zstd_inflate.min.js`) is copied into the build folder and included via a `<script>` tag in the `.html` before the main script.
- **Backups**: `.pck.backup`, `.wasm.backup`, `.js.backup` copies are created before compression (optional).
- **ZIP packaging** with exclusion of unneeded files (`.backup`, `.import`, `.png`, etc.).
- Platform selection (YandexGames, CrazyGames, Poki, PlayGama).
- **Web build preview** inside the app.
- **Engine build**: compiles Godot web export templates from source.
- **Tool installation**: Godot source, Emscripten SDK, SCons and Binaryen can be installed from the settings.
- **`custom.py` generator** — a visual editor for Godot web engine build options (modules, optimization, rendering, etc.) that generates a `custom.py` file.

## Run from source

Requires **Python 3.10+** on Windows.

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

The app window opens a local server on port `4000` (`http://127.0.0.1:4000`). The server listens on `0.0.0.0` and has no authentication, so other devices on your network may be able to reach it.

## Usage

1. **Select the folder** with an exported Godot web build.
2. **Specify the HTML file** of the build (e.g. `index.html`).
3. Click **"Check project"** — the app will verify that `{name}.js`, `{name}.wasm`, `{name}.pck` are present.
4. Choose a **compression algorithm** (Gzip, Brotli or ZStandard) and compression levels for `.wasm` and `.pck`.
5. Keep **backups** enabled and click **"Compress"**.
6. Optionally select a **platform** and/or build a **ZIP** (exclusions are configurable).

After compression the build is ready to upload to hosting — decompression happens in the browser when the game loads.

## What compression actually does

| Step | Gzip | Brotli | ZStandard |
|---|---|---|---|
| `{name}.js` patching | `new Response(pako.inflate(buffer), ...)` | `new Response(brotli.decompress(new Uint8Array(buffer)), ...)` | `new Response(fzstd.decompress(new Uint8Array(buffer)), ...)` |
| Decoder included | `pako_inflate.min.js` (~21 KB) | `brotli_inflate.min.js` (~145 KB) | `zstd_inflate.min.js` (~19 KB, fzstd) |
| `.pck` / `.wasm` compression | `gzip`, levels 0–9 | `brotli`, levels 0–11 | `zstandard`, levels 1–22 |
| Already compressed files | detected by the `\x1f\x8b` signature | detected by trial decompression | detected by the `\x28\xb5\x2f\xfd` signature |

Files already compressed with the same algorithm are left as they are. Files compressed with a different algorithm are rejected. If any step fails, the original build stays unchanged.

## Engine build

Requirements: Godot source (a clone of the official repository), Emscripten SDK **6.0.1+**, SCons **4.4+**. All of them can be installed from the settings.

The **"Engine build"** tab builds release or debug WebAssembly templates. The template archive is placed in the `bin/` folder of the Godot source.

## custom.py generator

The **"Generate custom.py"** tab lets you assemble build options visually.

- Options are grouped into sections: Modules, Optimization, Rendering, Web, Features.
- Set the file name and folder, then click **"Generate custom.py"**:
  ```python
  module_bmp_enabled='no'
  optimize='size'
  ```
- An existing `.py` file can be loaded back into the form and edited.

## License

GPLv3 — see [LICENSE](LICENSE).
