# Cogito

A local helper that turns a distraction into a way back to study. When you drift into a feed, Cogito finds a post that relates to your own study material, freezes the screen on it and offers one button straight to the right page. It runs on the laptop; on AMD Ryzen AI it uses the NPU.

Built for the LOCAL HACK hackathon (Copernicus Berlin × AMD).

## Library and hub development

Use Python 3.12 with uv and Node.js 24 with npm on Windows or macOS. From the repository root, install the locked dependencies and run the test suites:

```text
uv sync --locked
npm --prefix hub ci
uv run --no-sync pytest
npm --prefix hub test
```

In the first terminal, start the local API from the repository root:

```text
uv run --no-sync most serve
```

In a second terminal, start the hub:

```text
npm --prefix hub run dev
```

Open http://localhost:5173. Vite forwards API requests to http://127.0.0.1:8765.
The checked-in `fake` profile runs this workflow without a model server.
Set `MOST_DATA_DIR` to an absolute path before starting the API if you want a
separate development library. SQLite data and indexes are stored there.

## Running the YouTube demo

With the project dependencies installed, build the reader with `npm --prefix hub run build` before starting the API.
Use the `demo-local` profile (`MOST_PROFILE=demo-local`) with EmbeddingGemma running on port 13318 and
`MOST_DATA_DIR` pointing to the prepared library. Start `uv run --no-sync most serve`.
Open `http://127.0.0.1:8765/` and confirm the books are visible. In Probe, a sample post should show
`policy pagerank`. In Chrome's extensions page, load `extension/chrome` as an unpacked extension
(reload it after an update), then open or refresh the English YouTube home feed. Once scrolling stops,
the extension sends the visible titles together. **Open in Reader** opens the selected page and fragment.

## Documents


| | |
|---|---|
| [docs/1-product.md](docs/1-product.md) | What and why (RU) |
| [docs/2-decisions.md](docs/2-decisions.md) | Owner's decisions, constraints, stages (RU) |
| [docs/3-architecture.md](docs/3-architecture.md) | How it works (RU) |
| [docs/4-dev-plan.md](docs/4-dev-plan.md) | Development plan: milestones and tasks (RU) |
| [docs/architecture-board/](docs/architecture-board/) | Architecture and pipeline diagrams: run `serve.bat`, open http://127.0.0.1:8000 |

