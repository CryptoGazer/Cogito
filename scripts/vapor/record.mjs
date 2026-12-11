// Render N frames of the vapour fields in the lab (field mode) and pipe them to ffmpeg as a lossless master (FFV1).
import { spawn } from "node:child_process";
const [, , N = "900", W = "1280", H = "800", OUT = "master_1280.mkv", LOOP = "0"] = process.argv;   // LOOP: seconds of a closed loop, 0 = straight drift
const FF = process.env.FFMPEG || "ffmpeg";
const ff = spawn(FF, ["-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", `${2 * W}x${H}`,
  "-r", "30", "-i", "-", "-c:v", "ffv1", "-level", "3", OUT], { stdio: ["pipe", "inherit", "inherit"] });
const t = await (await fetch("http://127.0.0.1:9333/json/new?about:blank", { method: "PUT" })).json();
const ws = new WebSocket(t.webSocketDebuggerUrl);
let id = 0; const pending = new Map();
const call = (method, params = {}) => new Promise((res) => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });
ws.onmessage = (e) => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result ?? m.error); pending.delete(m.id); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
ws.onopen = async () => {
  await call("Runtime.enable"); await call("Page.enable");
  await call("Page.navigate", { url: `http://127.0.0.1:8020/lab.html?mode=field&fw=${W}&fh=${H}${LOOP !== "0" ? "&loop=" + LOOP : ""}` });
  await sleep(2500);
  const t0 = Date.now();
  for (let k = 0; k < Number(N); k++) {
    const r = await call("Runtime.evaluate", { expression: `renderFieldFrame(${k})`, returnByValue: true });
    const buf = Buffer.from(r.result.value, "base64");
    if (!ff.stdin.write(buf)) await new Promise((res) => ff.stdin.once("drain", res));
    if (k % 150 === 0) console.log(`frame ${k}/${N}  ${((Date.now() - t0) / 1000).toFixed(0)} s`);
  }
  ff.stdin.end();
  ff.on("close", (code) => { console.log(`done ${N} frames in ${((Date.now() - t0) / 1000).toFixed(0)} s, ffmpeg ${code}`); process.exit(0); });
  await call("Page.close").catch(() => {});
};
