"""Configuration: model profiles and engine parameters, read from config.toml.

No model name, address or backend lives in code; everything comes from here.
"""
from __future__ import annotations

import math
import os
import re
import tomllib
from most.resources import resource
from dataclasses import dataclass, field, fields
from pathlib import Path

DEFAULT_PATH = resource("config.toml", "config.toml")  # the checkout's, or the copy in the wheel (#57)


class ConfigError(Exception):
    pass


MIN_PROMPT_BYTES = 2000  # the section prompt's instructions and metadata alone: a smaller budget leaves no text


@dataclass(frozen=True)
class RoleCfg:
    model: str
    base_url: str | None = None
    timeout_s: float = 10.0
    batch_size: int = 32
    dimensions: int | None = None
    truncate: int | None = None        # embed role: keep the first N numbers (EmbeddingGemma 768 -> 256)
    doc_prefix: str = ""
    query_prefix: str = ""
    max_tokens: int | None = None      # chat roles: cap on thinking + answer tokens
    thinking: bool | None = None       # chat roles: chat_template_kwargs.enable_thinking; None = server default
    parallel: int = 1                  # setup role: sections in flight at once; the server needs --parallel N
    json_output: bool = False          # chat roles: response_format json_object (the server's JSON grammar)
    reasoning_effort: str | None = None  # gpt-oss: chat_template_kwargs.reasoning_effort (low | medium | high)
    start: str = ""                    # how to start this role's server: the hub says it when the server is down
    # chat roles: the most bytes of one markup prompt (instructions, metadata and the section's text). The server's
    # slot must hold it and the answer: 3600 fits a 4K slot (the Mac's 27B, 4 slots of 16K); the 4090 reads more.
    prompt_bytes: int = 3600
    # this role's own key ("env:NAME" read when the role is called); None = the profile's. demo-local: the embeddings
    # here, the comment through the 4090 tunnel with its key - a missing variable stops only that role (M8, TC.1)
    api_key: str | None = None


@dataclass(frozen=True)
class Profile:
    name: str
    base_url: str
    api_key: str
    roles: dict[str, RoleCfg] = field(default_factory=dict)
    # May the hub send the library's text (markup, index refresh) to this profile's servers? None: only to a server
    # on this machine. An SSH tunnel looks like this machine, so a profile that tunnels elsewhere says it (#65).
    library_text: bool | None = None

    def key_for(self, role: str) -> str:
        """The key a role's requests carry. Raises ConfigError if the role's key is an unset environment variable."""
        r = self.roles.get(role)
        return _resolve_key(r.api_key) if r and r.api_key else self.api_key

    def url_for(self, role: str) -> str:
        r = self.roles.get(role)
        return (r.base_url if r and r.base_url else None) or self.base_url


@dataclass(frozen=True)
class EngineParams:
    z_min: float = 2.5
    delta: float = 1.5
    lam: float = 0.0
    tau_s: float = 180.0
    strong_term: float = 0.6
    z_min_term: float = 1.5
    short_words: int = 8
    short_bonus: float = 1.0
    # Far chapters are not discriminated: the best match wins, closed chapters are banned (owner, 2026-12-11).
    # Below 1 these give the reader's current/recent chapters priority; off by default.
    w_mid: float = 1.0
    w_min: float = 1.0
    sigma_floor: float = 0.02
    max_query_words: int = 200
    small_library: int = 5
    grid_bonus: float = 0.0  # threshold + grid_bonus · ln(items on the screen) (#26); off until calibrated on grids

    def __post_init__(self) -> None:
        """Refuse values the engine cannot work with (docs/bugs.md #13): a wrong type, NaN or infinity, τ ≤ 0,
        a fractional or negative word count, a weight outside 0..1. Whole numbers are taken for decimals."""
        for f in fields(self):
            v = getattr(self, f.name)
            if f.type in ("int", int):
                if isinstance(v, bool) or not isinstance(v, int):
                    raise ValueError(f"{f.name} must be a whole number, got {v!r}")
            else:
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                    raise ValueError(f"{f.name} must be a finite number, got {v!r}")
                object.__setattr__(self, f.name, float(v))
        for name, ok, rule in (
                ("tau_s", self.tau_s > 0, "> 0"), ("sigma_floor", self.sigma_floor > 0, "> 0"),
                ("lam", self.lam >= 0, ">= 0"), ("delta", self.delta >= 0, ">= 0"),
                ("short_bonus", self.short_bonus >= 0, ">= 0"), ("grid_bonus", self.grid_bonus >= 0, ">= 0"),
                ("strong_term", 0 <= self.strong_term <= 1, "in 0..1"), ("w_mid", 0 <= self.w_mid <= 1, "in 0..1"),
                ("w_min", 0 <= self.w_min <= 1, "in 0..1"),
                ("max_query_words", self.max_query_words >= 1, ">= 1"),
                ("short_words", self.short_words >= 0, ">= 0"), ("small_library", self.small_library >= 0, ">= 0")):
            if not ok:
                raise ValueError(f"{name} must be {rule}, got {getattr(self, name)!r}")


@dataclass(frozen=True)
class LibraryParams:
    """[library] in config.toml. vibe_weight: the share of the vibe in the closeness of two subjects, the rest is
    their topic (library/vibe.py); 0 = topic only, 1 = vibe only. overview_max_words: the markup model may call a
    section an overview (no hook to it, docs/bugs.md #72) only when it has at most this many words - a long chapter is
    never one; 0 turns the mark off."""
    vibe_weight: float = 0.5
    overview_max_words: int = 1000

    def __post_init__(self) -> None:
        w = self.vibe_weight
        if isinstance(w, bool) or not isinstance(w, (int, float)) or not 0 <= w <= 1:
            raise ValueError(f"vibe_weight must be a number in 0..1, got {w!r}")
        n = self.overview_max_words
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise ValueError(f"overview_max_words must be a whole number >= 0, got {n!r}")
        object.__setattr__(self, "vibe_weight", float(w))


RECOMMENDERS = ("v0", "pagerank")


@dataclass(frozen=True)
class Config:
    profile: Profile
    engine: EngineParams
    library: LibraryParams = field(default_factory=LibraryParams)
    recommender: str = "v0"  # v0 (threshold) | pagerank (variant 2); [recommender] variant or MOST_RECOMMENDER


def _resolve_key(raw: str) -> str:
    if raw.startswith("env:"):
        var = raw[4:]
        val = os.environ.get(var)
        if not val:
            raise ConfigError(f"api_key refers to environment variable {var}, which is not set")
        return val
    return raw


def _engine(raw: dict) -> EngineParams:
    known = {f.name for f in fields(EngineParams)}
    unknown = set(raw) - known
    if unknown:
        raise ConfigError(f"unknown [engine] keys: {', '.join(sorted(unknown))}")
    try:
        return EngineParams(**raw)
    except ValueError as e:
        raise ConfigError(f"bad [engine] value: {e}") from e


def _library(raw: dict) -> LibraryParams:
    unknown = set(raw) - {f.name for f in fields(LibraryParams)}
    if unknown:
        raise ConfigError(f"unknown [library] keys: {', '.join(sorted(unknown))}")
    try:
        return LibraryParams(**raw)
    except ValueError as e:
        raise ConfigError(f"bad [library] value: {e}") from e


def _env_engine(raw: str) -> dict:
    """MOST_ENGINE="z_min=3.5, delta=1.0": engine values for one run, over the config, without editing a file."""
    types = {f.name: f.type for f in fields(EngineParams)}
    out: dict = {}
    for item in (x for x in re.split(r"[,\s]+", raw.strip()) if x):
        key, sep, value = item.partition("=")
        if not sep or key not in types:
            raise ConfigError(f"MOST_ENGINE: {item!r} is not name=value with a known engine name")
        try:
            out[key] = int(value) if types[key] in ("int", int) else float(value)
        except ValueError as e:
            raise ConfigError(f"MOST_ENGINE: {key} needs a number of its type, got {value!r}") from e
    return out


def load_config(path: Path | None = None, profile: str | None = None) -> Config:
    path = Path(path or os.environ.get("MOST_CONFIG") or DEFAULT_PATH)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise ConfigError(f"config not found: {path}") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"invalid TOML in {path}: {e}") from e

    name = profile or os.environ.get("MOST_PROFILE") or data.get("profile")
    profiles = data.get("profiles", {})
    if name not in profiles:
        raise ConfigError(f"unknown profile {name!r}; known: {', '.join(profiles)}")
    p = profiles[name]
    try:
        roles = {r: RoleCfg(**v) for r, v in p.get("roles", {}).items()}
    except TypeError as e:
        raise ConfigError(f"bad role in profile {name!r}: {e}") from e
    for role, cfg in roles.items():
        if (cfg.timeout_s <= 0 or cfg.batch_size <= 0 or (cfg.dimensions is not None and cfg.dimensions <= 0)
                or (cfg.max_tokens is not None and cfg.max_tokens <= 0) or cfg.parallel <= 0):
            raise ConfigError(f"role {role!r} in profile {name!r}: timeout_s, batch_size, dimensions, "
                              f"max_tokens and parallel must be positive")
        if cfg.truncate is not None and (cfg.truncate <= 0 or (cfg.dimensions is not None
                                                                and cfg.truncate > cfg.dimensions)):
            raise ConfigError(f"role {role!r} in profile {name!r}: truncate must be positive and at most dimensions")
        if cfg.prompt_bytes < MIN_PROMPT_BYTES:
            raise ConfigError(f"role {role!r} in profile {name!r}: prompt_bytes must be at least {MIN_PROMPT_BYTES} "
                              f"(the instructions and the metadata alone take ~2 KB)")
        if cfg.reasoning_effort not in (None, "low", "medium", "high"):
            raise ConfigError(f"role {role!r} in profile {name!r}: reasoning_effort must be low, medium or high")
    library_text = p.get("library_text")
    if library_text is not None and not isinstance(library_text, bool):
        raise ConfigError(f"profile {name!r}: library_text must be true or false")
    prof = Profile(name=name, base_url=p["base_url"], api_key=_resolve_key(p.get("api_key", "none")), roles=roles,
                   library_text=library_text)
    # Engine values: the shared [engine], then the profile's own (z depends on its embedding model), then MOST_ENGINE.
    engine = {**data.get("engine", {}), **p.get("engine", {}), **_env_engine(os.environ.get("MOST_ENGINE", ""))}
    recommender = os.environ.get("MOST_RECOMMENDER") or data.get("recommender", {}).get("variant", "v0")
    if recommender not in RECOMMENDERS:
        raise ConfigError(f"recommender must be one of {', '.join(RECOMMENDERS)}, got {recommender!r}")
    return Config(profile=prof, engine=_engine(engine), library=_library(data.get("library", {})), recommender=recommender)
