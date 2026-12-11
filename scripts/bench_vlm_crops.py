"""VLM basket on the demo laptop: the same card crops through each model, one after another.

Each model gets every crop alone (time per crop), then the crops four at a time (the server runs --parallel 4:
time per batch of 4). The answers go into an HTML table, crop next to each model's line, for the owner to judge
by eye; times go into the JSON. Python standard library only: runs on a bare Ubuntu with the system python3.

    python3 scripts/bench_vlm_crops.py --server ~/apps/llama/llama-server --models ~/models --crops ~/crops --out ~/vlm-bench

The crops stay on this machine: nothing is sent anywhere but the local llama-server on 127.0.0.1.
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures as cf
import html
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PROMPT = ("This is one card from a video feed: a thumbnail and maybe a title. In one short line, say what the "
          "video is about. Then write ' | ' and copy any words or formulas printed on the thumbnail image itself, "
          "or write 'none'. Say only what is visible; do not guess.")

# name, model file, mmproj file (in --models)
MODELS = [
    ("qwen3-vl-4b", "Qwen3VL-4B-Instruct-Q4_K_M.gguf", "mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf"),
    ("gemma-4-e4b", "gemma-4-E4B-it-Q4_0.gguf", "mmproj-gemma-4-E4B-it-Q8_0.gguf"),
    ("lfm2.5-vl-1.6b", "LFM2.5-VL-1.6B-Q4_K_M.gguf", "mmproj-LFM2.5-VL-1.6b-Q8_0.gguf"),
    ("minicpm-v-4.7-1b", "MiniCPM-V-4_7-1B-Q4_K_M.gguf", "mmproj-model-f16.gguf"),
]
PORT = 13406


def post(path: str, body: dict, timeout: float = 180) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def ready(timeout: float = 300) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2) as r:
                if json.loads(r.read()).get("status") == "ok":
                    return True
        except Exception:
            pass
        time.sleep(1)
    return False


def ask(image: Path) -> dict:
    mime = "image/png" if image.suffix.lower() == ".png" else "image/jpeg"
    url = f"data:{mime};base64," + base64.b64encode(image.read_bytes()).decode()
    t = time.perf_counter()
    try:
        r = post("/v1/chat/completions", {
            "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}},
                                                      {"type": "text", "text": PROMPT}]}],
            "temperature": 0, "max_tokens": 96, "cache_prompt": False})
        text = r["choices"][0]["message"].get("content") or ""
        usage = r.get("usage", {})
        return {"text": text.strip(), "seconds": time.perf_counter() - t,
                "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens")}
    except Exception as e:  # a model that fails on a crop is a result, not a crash
        return {"text": "", "error": str(e), "seconds": time.perf_counter() - t}


def run_model(server: Path, models: Path, name: str, gguf: str, mmproj: str, crops: list[Path], log: Path) -> dict:
    missing = [f for f in (gguf, mmproj) if not (models / f).exists()]
    if missing:
        return {"name": name, "error": "missing " + ", ".join(missing)}
    cmd = [str(server), "-m", str(models / gguf), "--mmproj", str(models / mmproj), "-ngl", "99",
           "--ctx-size", "16384", "--parallel", "4", "--host", "127.0.0.1", "--port", str(PORT), "--jinja"]
    with log.open("w") as lf:
        proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT)
        try:
            t = time.perf_counter()
            if not ready():
                return {"name": name, "error": f"server did not start, see {log}"}
            load = time.perf_counter() - t
            ask(crops[0])  # warm-up, not counted
            single = [ask(c) for c in crops]
            batches = []
            for i in range(0, len(crops), 4):
                group = crops[i:i + 4]
                t = time.perf_counter()
                with cf.ThreadPoolExecutor(4) as ex:
                    list(ex.map(ask, group))
                batches.append({"crops": len(group), "seconds": time.perf_counter() - t})
            return {"name": name, "load_seconds": load, "single": single, "batches": batches}
        finally:
            proc.terminate()
            try:
                proc.wait(20)
            except subprocess.TimeoutExpired:
                proc.kill()


def median(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else float("nan")


def report(results: list[dict], crops: list[Path], out: Path) -> None:
    rows = []
    for i, c in enumerate(crops):
        cells = "".join(
            f"<td>{html.escape(r['single'][i].get('text') or r['single'][i].get('error', ''))}"
            f"<br><small>{r['single'][i]['seconds']:.1f} s</small></td>" if "single" in r else "<td>—</td>"
            for r in results)
        rows.append(f"<tr><td><img src='{c.resolve().as_uri()}'></td>{cells}</tr>")
    head = "".join(f"<th>{html.escape(r['name'])}</th>" for r in results)
    summary = "".join(
        f"<li><b>{html.escape(r['name'])}</b>: " + (html.escape(r["error"]) if "error" in r else
        f"one crop p50 {median([s['seconds'] for s in r['single']]):.1f} s, "
        f"4 at once p50 {median([b['seconds'] for b in r['batches'] if b['crops'] == 4]):.1f} s, "
        f"errors {sum('error' in s for s in r['single'])}/{len(r['single'])}, load {r['load_seconds']:.0f} s") + "</li>"
        for r in results)
    (out / "report.html").write_text(
        "<meta charset='utf-8'><style>body{font:14px sans-serif}td{vertical-align:top;padding:6px;border-top:1px "
        "solid #ccc;max-width:320px}img{max-width:300px}</style>"
        f"<h2>VLM crops</h2><p>{html.escape(PROMPT)}</p><ul>{summary}</ul>"
        f"<table><tr><th>crop</th>{head}</tr>{''.join(rows)}</table>", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", type=Path, required=True, help="llama-server binary")
    ap.add_argument("--models", type=Path, required=True, help="folder with the .gguf files")
    ap.add_argument("--crops", type=Path, required=True, help="folder with card crops (.png/.jpg)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--only", nargs="*", help="model names to run (default: all)")
    args = ap.parse_args()
    crops = sorted(p for p in args.crops.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg"))
    if not crops:
        print("no crops in", args.crops)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    results = []
    for name, gguf, mmproj in MODELS:
        if args.only and name not in args.only:
            continue
        print(f"== {name} ({len(crops)} crops)", flush=True)
        r = run_model(args.server, args.models, name, gguf, mmproj, crops, args.out / f"{name}.log")
        results.append(r)
        print("  ", r.get("error") or
              f"one crop p50 {median([s['seconds'] for s in r['single']]):.1f} s, "
              f"4 at once p50 {median([b['seconds'] for b in r['batches'] if b['crops'] == 4]):.1f} s", flush=True)
        (args.out / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
        report(results, crops, args.out)
    print("report:", args.out / "report.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
