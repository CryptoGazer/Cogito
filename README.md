
<div align="center">

# 🧠 Cogito

**Turn a distraction into a way back to study.**

A local, private helper against procrastination: when you drift into a feed, Cogito finds a post that relates to *your own* study material, freezes the screen on it and offers one button straight to the right page.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Node.js](https://img.shields.io/badge/Node.js-24-339933?logo=nodedotjs&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-hub-3178C6?logo=typescript&logoColor=white)
![Vite](https://img.shields.io/badge/Vite-dev%20server-646CFF?logo=vite&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-local%20library-003B57?logo=sqlite&logoColor=white)
![AMD Ryzen AI](https://img.shields.io/badge/AMD-Ryzen%20AI%20NPU-ED1C24?logo=amd&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

*Built for the **LOCAL HACK** hackathon (Copernicus Berlin × AMD).*

</div>

---

## ✨ What it does

| | |
|---|---|
| 📚 **Your library** | Import your books and notes; Cogito splits them into sections and indexes them locally (SQLite + embeddings). |
| 👀 **Watches the feed** | A Chrome extension reads the titles visible in your feed once scrolling stops. |
| 🔗 **Finds the bridge** | A recommender (Personalized PageRank over a similarity graph) picks the post closest to what you are studying. |
| 🧊 **Freezes the moment** | The screen stops on that post, with one button: **Open in Reader**, straight to the right page and fragment. |
| 🔒 **Stays on your laptop** | Everything runs locally; on AMD Ryzen AI it uses the NPU. |

<p align="center">
  <img src="docs/images/library.jpg" alt="Cogito hub: the Library with books, outlines and reading progress" width="100%">
  <br><sub><b>The hub — Library.</b> Drop a PDF, filter by subject or progress, see outlines and where you stopped.</sub>
</p>

## 🏗️ Repository layout

```text
src/most/        Python backend: library, engine, models, live pipeline, local API
hub/             The hub (Vite + TypeScript): library, reader, probe
extension/chrome Chrome extension that reads the visible feed
scripts/         Benchmarks, evaluations and model setup scripts
tests/           Test suites
docs/            Architecture and pipeline diagrams
config.toml      Profiles (fake, demo-local, ...)
```

## 🚀 Quick start

**Requirements:** Python 3.12 with [uv](https://docs.astral.sh/uv/), Node.js 24 with npm, on Windows or macOS.

From the repository root, install the locked dependencies and run the test suites:

```bash
uv sync --locked
npm --prefix hub ci
uv run --no-sync pytest
npm --prefix hub test
```

In the first terminal, start the local API:

```bash
uv run --no-sync most serve
```

In a second terminal, start the hub:

```bash
npm --prefix hub run dev
```

Open **http://localhost:5173**. Vite forwards API requests to http://127.0.0.1:8765.

> [!TIP]
> The checked-in `fake` profile runs this workflow without a model server.
> Set `MOST_DATA_DIR` to an absolute path before starting the API if you want a separate development library. SQLite data and indexes are stored there.

## 🎬 Running the YouTube demo

1. With the project dependencies installed, build the reader: `npm --prefix hub run build`.
2. Use the `demo-local` profile (`MOST_PROFILE=demo-local`) with EmbeddingGemma running on port `13318`, and `MOST_DATA_DIR` pointing to the prepared library.
3. Start the API: `uv run --no-sync most serve`.
4. Open `http://127.0.0.1:8765/` and confirm the books are visible. In **Probe**, a sample post should show `policy pagerank`.
5. In Chrome's extensions page, load `extension/chrome` as an unpacked extension (reload it after an update).
6. Open or refresh the English YouTube home feed. Once scrolling stops, the extension sends the visible titles together.
7. **Open in Reader** opens the selected page and fragment.

<p align="center">
  <img src="docs/images/reader.jpg" alt="Cogito Reader opened on the matching page with the related fragment highlighted" width="100%">
  <br><sub><b>The Reader.</b> One click from the feed lands on the right page, with the related fragment highlighted.</sub>
</p>

## 📐 Documents

| | |
|---|---|
| [docs/architecture-board/](docs/architecture-board/) | Architecture and pipeline diagrams: run `serve.bat` (Windows) or `serve.sh` (macOS/Linux), open http://127.0.0.1:8000 |

## 📄 License

[MIT](LICENSE) © 2026 Cogito contributors

