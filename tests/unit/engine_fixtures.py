"""Small in-memory libraries for engine tests (FakeEmbedder vectors)."""
import functools

import numpy as np

from most.engine.snapshot import LibrarySnapshot
from most.library.background import load_neutral_posts, section_background
from most.library.terms import Dictionary, title_terms
from most.models.fake import FakeEmbedder

LIB = [
    # (material, title, chunks)
    (1, "Modular Arithmetic", ["congruence modulo n residues remainder division integers modular arithmetic"]),
    (1, "RSA Cryptosystem", ["rsa public key private key modulus product of two primes encryption decryption exponent",
                             "the private key must stay secret lose the private key and you cannot decrypt"]),
    (1, "Diffie-Hellman Key Exchange", ["diffie hellman key exchange shared secret discrete logarithm generator"]),
    (2, "Fourier Series", ["fourier series sum of sines and cosines periodic signal harmonics frequency decomposition",
                           "every periodic signal is a sum of cosine waves with different frequencies"]),
    (2, "Trigonometry Basics", ["sine cosine tangent angle triangle unit circle trigonometric identities"]),
    (2, "Sampling Theorem", ["nyquist sampling rate aliasing bandwidth reconstruct signal from samples"]),
]


@functools.lru_cache(maxsize=4)
def _neutral(model_id: str) -> np.ndarray:
    return FakeEmbedder(model_id).embed_queries(load_neutral_posts())


def make_snapshot(lib=LIB, closed=(), embedder=None, sigma_floor=0.02, ids=None) -> LibrarySnapshot:
    e = embedder or FakeEmbedder()
    titles = tuple(t for _, t, _ in lib)
    texts, csec, cids, pages = [], [], [], []
    for i, (_, _, chunks) in enumerate(lib):
        for j, c in enumerate(chunks):
            texts.append(c); csec.append(i); cids.append(100 * (i + 1) + j); pages.append(10 * (i + 1) + j)
    embs = e.embed_docs(texts, [titles[i] for i in csec]) if texts else np.zeros((0, e.dim), np.float32)
    csec = np.asarray(csec, dtype=np.int64)
    neutral = _neutral(e.model_id) if type(e) is FakeEmbedder else e.embed_queries(load_neutral_posts())
    mu, sigma = section_background(embs, csec, neutral, len(lib), sigma_floor)
    order, mats, seen = [], [], {}
    for m, _, _ in lib:
        order.append(seen.get(m, 0)); seen[m] = seen.get(m, 0) + 1; mats.append(m)
    sec_ids = np.asarray(ids, dtype=np.int64) if ids is not None else np.arange(1, len(lib) + 1, dtype=np.int64)
    rows = [(t, int(sec_ids[i])) for i, title in enumerate(titles) for t in title_terms(title)]
    return LibrarySnapshot(
        section_ids=sec_ids, titles=titles, order=np.asarray(order), material_ids=np.asarray(mats),
        closed=np.asarray([t in closed for t in titles], dtype=bool), chunk_embs=embs, chunk_section_idx=csec,
        chunk_ids=np.asarray(cids, dtype=np.int64), chunk_pages=np.asarray(pages, dtype=np.int64),
        mu=mu, sigma=sigma, edges=(), dictionary=Dictionary.build(rows, n_sections=len(lib)))
