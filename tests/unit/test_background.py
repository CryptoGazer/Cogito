import numpy as np

from most.library.background import NEUTRAL_PATH, load_neutral_posts, neutral_matrix, section_background, section_max
from most.models.fake import FakeEmbedder
from most.store.index import VectorIndex


def test_neutral_posts_file_has_300_lines():
    posts = load_neutral_posts()
    assert len(posts) == 300 and all(p.strip() for p in posts)
    assert NEUTRAL_PATH.exists()


def test_section_max_takes_max_over_chunks_of_each_section():
    sims = np.array([[0.1, 0.9, 0.3], [0.5, 0.2, 0.4]], dtype=np.float32)  # 2 posts x 3 chunks
    out = section_max(sims, np.array([0, 0, 1]), n_sections=3)
    assert out.shape == (2, 3)
    assert np.allclose(out[:, 0], [0.9, 0.5])
    assert np.allclose(out[:, 1], [0.3, 0.4])
    assert np.all(np.isneginf(out[:, 2]))  # section without chunks


def test_background_shapes_and_sigma_floor():
    rng = np.random.default_rng(0)
    neutral = rng.normal(size=(30, 8)).astype(np.float32)
    chunks = rng.normal(size=(6, 8)).astype(np.float32)
    mu, sigma = section_background(chunks, np.array([0, 0, 1, 1, 2, 2]), neutral, n_sections=4, sigma_floor=0.02)
    assert mu.shape == sigma.shape == (4,)
    assert np.all(sigma >= 0.02)
    assert mu[3] == 0.0 and sigma[3] == 1.0  # empty section: neutral values, never NaN


def test_section_made_of_everyday_words_has_higher_background():
    e = FakeEmbedder()
    posts = load_neutral_posts()
    neutral = e.embed_docs(posts, [""] * len(posts))
    chunks = e.embed_docs(["my cat loves this pizza and the new album honestly", "euler totient modulus primes congruence"], ["", ""])
    mu, _ = section_background(chunks, np.array([0, 1]), neutral, n_sections=2, sigma_floor=0.02)
    assert mu[0] > mu[1]


def test_neutral_matrix_is_cached_per_model(tmp_path):
    idx = VectorIndex(tmp_path, "fake-embed-256")
    calls = []

    class Counting(FakeEmbedder):
        def embed_queries(self, texts):
            calls.append(len(texts))
            return super().embed_queries(texts)

    m1 = neutral_matrix(Counting(), idx)
    m2 = neutral_matrix(Counting(), idx)
    assert m1.shape == (300, FakeEmbedder.dim)
    assert np.array_equal(m1, m2) and calls == [300]
