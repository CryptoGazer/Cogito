"""OpenAI-compatible model client. Every model call in Most goes through here."""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from typing import Iterator, Protocol

import httpx
import numpy as np

from most.config import ConfigError, Profile, RoleCfg
from most.models.fake import FakeEmbedder

class ModelError(Exception):
    pass


class Embedder(Protocol):
    model_id: str
    dimensions: int | None

    def embed_docs(self, texts: list[str], titles: list[str], subjects: list[str] | None = None,
                   materials: list[str] | None = None) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...

    def embed_queries(self, texts: list[str]) -> np.ndarray: ...


@dataclass(frozen=True)
class RoleStatus:
    role: str
    model: str
    ok: bool
    detail: str


def _normalize(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    return (m / np.where(n > 0, n, 1.0)).astype(np.float32)


def _index_model_id(role: RoleCfg) -> str:
    """Identity of compatible vectors, including every setting that changes their space. `truncate` joins the
    payload only when set, so the folders of libraries built before it keep their names."""
    fields = {"model": role.model, "dimensions": role.dimensions,
              "doc_prefix": role.doc_prefix, "query_prefix": role.query_prefix}
    if role.truncate is not None:
        fields["truncate"] = role.truncate
    payload = json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]
    return f"{role.model}-d{role.truncate or role.dimensions or 'native'}-{digest}"


_THINK = re.compile(r"^\s*<think>.*?</think>\s*", re.DOTALL)


def _strip_think(content: str) -> str:
    return _THINK.sub("", content, count=1).strip()


class ModelClient:
    def __init__(self, profile: Profile, http_client: httpx.Client | None = None):
        self.profile = profile
        self.http = http_client or httpx.Client()
        embed = profile.roles.get("embed")
        self.model_id = _index_model_id(embed) if embed else ""
        self.dimensions = (embed.truncate or embed.dimensions) if embed else None  # of the vectors we keep

    # ---- plumbing ----
    def _role(self, role: str) -> RoleCfg:
        r = self.profile.roles.get(role)
        if r is None:
            raise ModelError(f"role {role!r} is not configured in profile {self.profile.name!r}")
        return r

    def _key(self, role: str) -> str:
        try:
            return self.profile.key_for(role)
        except ConfigError as e:
            raise ModelError(f"{role}: {e}") from e

    def _post(self, role: str, path: str, body: dict) -> dict:
        r = self._role(role)
        url = self.profile.url_for(role).rstrip("/") + path
        headers = {"Authorization": f"Bearer {self._key(role)}"}
        try:
            resp = self.http.post(url, json=body, headers=headers, timeout=r.timeout_s)
        except httpx.TimeoutException as e:
            raise ModelError(f"{role}: timeout after {r.timeout_s}s at {url}") from e
        except httpx.HTTPError as e:
            raise ModelError(f"{role}: cannot reach {url}: {e}") from e
        if resp.status_code >= 400:
            raise ModelError(f"{role}: HTTP {resp.status_code} from {url}: {resp.text[:200]}")
        try:
            body = resp.json()
        except ValueError as e:
            raise ModelError(f"{role}: invalid JSON from {url}") from e
        if not isinstance(body, dict):
            raise ModelError(f"{role}: invalid response from {url}: expected an object")
        return body

    # ---- embeddings ----
    def _embed(self, inputs: list[str]) -> np.ndarray:
        role = self._role("embed")
        model = role.model
        if not inputs:
            return np.zeros((0, role.truncate or role.dimensions or 0), dtype=np.float32)
        out: list[np.ndarray] = []
        for i in range(0, len(inputs), role.batch_size):
            batch = inputs[i:i + role.batch_size]
            body = self._post("embed", "/embeddings",
                              {"model": model, "input": batch, "encoding_format": "float"})
            data = body.get("data")
            if not isinstance(data, list) or len(data) != len(batch):
                raise ModelError(f"embed: expected {len(batch)} embedding rows, got "
                                 f"{len(data) if isinstance(data, list) else 'invalid data'}")
            try:
                indices = [int(d["index"]) for d in data]
            except (KeyError, TypeError, ValueError) as e:
                raise ModelError("embed: response rows need integer indices") from e
            if sorted(indices) != list(range(len(batch))):
                raise ModelError(f"embed: response indices must be exactly 0..{len(batch) - 1}, got {indices}")
            data = sorted(data, key=lambda d: int(d["index"]))
            try:
                arr = np.asarray([d["embedding"] for d in data], dtype=np.float32)
            except (KeyError, TypeError, ValueError) as e:
                raise ModelError("embed: response contains invalid embedding values") from e
            if arr.ndim != 2 or arr.shape[0] != len(batch) or arr.shape[1] == 0:
                raise ModelError(f"embed: invalid embedding shape {arr.shape}")
            if role.dimensions is not None and arr.shape[1] != role.dimensions:
                raise ModelError(f"embed: expected dimension {role.dimensions}, got {arr.shape[1]}")
            if not np.isfinite(arr).all():
                raise ModelError("embed: response contains NaN or Inf")
            if np.any(np.linalg.norm(arr, axis=1) == 0):
                raise ModelError("embed: response contains a zero vector")
            out.append(arr)
        try:
            matrix = np.concatenate(out)
        except ValueError as e:
            raise ModelError("embed: dimensions differ between response batches") from e
        if role.truncate is not None:  # a Matryoshka model: the start of its vector is a vector too
            matrix = matrix[:, :role.truncate]
        return _normalize(matrix)

    def embed_docs(self, texts: list[str], titles: list[str], subjects: list[str] | None = None,
                   materials: list[str] | None = None) -> np.ndarray:
        n = len(texts)
        subjects = subjects if subjects is not None else [""] * n
        materials = materials if materials is not None else [""] * n
        if len(titles) != n or len(subjects) != n or len(materials) != n:
            raise ModelError("embed: texts, titles, subjects and materials must have the same length")
        pre = self._role("embed").doc_prefix
        try:
            inputs = [pre.format(title=title, subject=subject, material=material) + text
                      for text, title, subject, material in zip(texts, titles, subjects, materials)]
        except (KeyError, ValueError) as e:
            raise ModelError(f"embed: invalid doc_prefix: {e}") from e
        return self._embed(inputs)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_queries([text])[0]

    def embed_queries(self, texts: list[str]) -> np.ndarray:
        pre = self._role("embed").query_prefix
        return self._embed([pre + t for t in texts])

    # ---- chat ----
    def _chat_body(self, role: str, messages: list[dict], kw: dict) -> dict:
        r = self._role(role)
        body: dict = {"model": r.model, "messages": messages}
        if r.max_tokens is not None:
            body["max_tokens"] = r.max_tokens
        template = {}
        if r.thinking is not None:
            template["enable_thinking"] = r.thinking
        if r.reasoning_effort is not None:
            template["reasoning_effort"] = r.reasoning_effort
        if template:
            body["chat_template_kwargs"] = template
        if r.json_output:  # the server's JSON grammar: no LaTeX escapes like \( inside strings
            body["response_format"] = {"type": "json_object"}
        body.update(kw)  # the caller's explicit arguments win over role defaults
        return body

    def chat(self, role: str, messages: list[dict], **kw) -> str:
        """The answer only: reasoning is dropped whether the server separates it or leaves <think> inline."""
        request = self._chat_body(role, messages, kw)
        body = self._post(role, "/chat/completions", request)
        try:
            choice = body["choices"][0]
            content = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError) as e:
            raise ModelError(f"{role}: malformed chat response") from e
        if not isinstance(content, str):
            raise ModelError(f"{role}: malformed chat response: content is not text")
        if choice.get("finish_reason") == "length":
            raise ModelError(f"{role}: output truncated at max_tokens={request.get('max_tokens', '?')}")
        return _strip_think(content)

    def stream_chat(self, role: str, messages: list[dict], **kw) -> Iterator[str]:
        r = self._role(role)
        url = self.profile.url_for(role).rstrip("/") + "/chat/completions"
        body = {**self._chat_body(role, messages, kw), "stream": True}
        headers = {"Authorization": f"Bearer {self._key(role)}"}
        try:
            with self.http.stream("POST", url, json=body, timeout=r.timeout_s, headers=headers) as resp:
                if resp.status_code >= 400:
                    raise ModelError(f"{role}: HTTP {resp.status_code} from {url}")
                for line in resp.iter_lines():
                    if not line.startswith("data:") or line.strip() == "data: [DONE]":
                        continue
                    delta = json.loads(line[5:])["choices"][0].get("delta", {}).get("content")
                    if delta:
                        yield delta
        except httpx.TimeoutException as e:
            raise ModelError(f"{role}: timeout after {r.timeout_s}s") from e

    # ---- health ----
    def probe(self, role: str, timeout: float | None = None) -> tuple[bool, str]:
        """(running, detail): whether the role's server answers with the role's model loaded. A llama-server with one
        model answers any model name with the model it has, so a pass that needs one model (the vibe) asks first,
        and the hub shows the truth instead of the configuration (docs/2-decisions.md, «Честный хаб»)."""
        r = self.profile.roles.get(role)
        if r is None:
            return False, "not in this profile"
        url = self.profile.url_for(role).rstrip("/")
        try:
            key = self._key(role)
        except ModelError as e:
            return False, str(e)
        try:
            resp = self.http.get(url + "/models", timeout=timeout or r.timeout_s,
                                 headers={"Authorization": f"Bearer {key}"})
            resp.raise_for_status()
            ids = sorted(m["id"] for m in resp.json().get("data", []))
        except Exception:  # noqa: BLE001 — unreachable, refused, or not an OpenAI-style server
            return False, f"not answering at {url}"
        if r.model in ids:
            return True, "running"
        return False, f"the server has {', '.join(ids) or 'no model'} loaded, not {r.model}"

    def serves(self, role: str) -> bool:
        return self.probe(role)[0]

    def check(self) -> dict[str, RoleStatus]:
        out: dict[str, RoleStatus] = {}
        listed: dict[str, set[str] | str] = {}
        for role, r in self.profile.roles.items():
            base = self.profile.url_for(role).rstrip("/")
            try:
                key = self._key(role)
            except ModelError as e:
                out[role] = RoleStatus(role, r.model, False, str(e))
                continue
            if base not in listed:
                try:
                    t0 = time.perf_counter()
                    resp = self.http.get(base + "/models", timeout=r.timeout_s,
                                         headers={"Authorization": f"Bearer {key}"})
                    resp.raise_for_status()
                    listed[base] = {m["id"] for m in resp.json().get("data", [])}
                except Exception as e:  # noqa: BLE001 — reported, not raised
                    listed[base] = f"server unreachable: {e}"
            ids = listed[base]
            if isinstance(ids, str):
                out[role] = RoleStatus(role, r.model, False, ids)
            elif r.model in ids:
                if role == "embed":
                    try:
                        t0 = time.perf_counter()
                        vec = self.embed_query("embedding health check")
                        ms = (time.perf_counter() - t0) * 1000
                        out[role] = RoleStatus(role, r.model, True,
                                              f"loaded; dimension={len(vec)}; probe={ms:.0f}ms")
                    except ModelError as e:
                        out[role] = RoleStatus(role, r.model, False, str(e))
                else:
                    out[role] = RoleStatus(role, r.model, True, "loaded")
            else:
                out[role] = RoleStatus(role, r.model, False, f"model {r.model} not on server")
        return out


def make_embedder(profile: Profile) -> Embedder:
    if profile.base_url.startswith("fake://"):
        return FakeEmbedder(profile.roles["embed"].model)
    return ModelClient(profile)
