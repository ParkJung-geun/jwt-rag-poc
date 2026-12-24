import numpy as np
import pytest

from app import db
from app.search import search


class AxisEmbedder:
    """질문 벡터를 (1, 0)으로 고정해 청크의 점수를 원하는 값으로 만든다."""

    def embed(self, texts):
        return np.array([[1.0, 0.0]] * len(texts), dtype=np.float32)


def vector(score):
    return np.array([score, (1 - score**2) ** 0.5], dtype=np.float32).tobytes()


def run(db_path, chunks, level=3):
    with db.connect(db_path) as conn:
        conn.executemany(
            "INSERT INTO chunks (document, section, content, min_level, embedding) VALUES ('d',?,'c',?,?)",
            [(f"{score}", min_level, vector(score)) for score, min_level in chunks],
        )
        found = search(conn, AxisEmbedder(), "q", level, min_score=0.3, margin=0.15)
    return [c["score"] for c in found]


def test_chunks_below_the_floor_are_dropped(db_path):
    assert run(db_path, [(0.40, 1), (0.31, 1), (0.29, 1)]) == pytest.approx([0.40, 0.31])


def test_chunks_far_behind_the_best_are_dropped(db_path):
    assert run(db_path, [(0.80, 1), (0.66, 1), (0.60, 1)]) == pytest.approx([0.80, 0.66])


def test_nothing_is_returned_when_every_chunk_is_unrelated(db_path):
    assert run(db_path, [(0.22, 1), (0.10, 1)]) == []


def test_best_score_ignores_chunks_the_user_cannot_read(db_path):
    # 숨겨진 청크의 점수가 기준이 되면, 결과가 줄어드는 것으로 그 존재가 드러난다
    assert run(db_path, [(0.95, 3), (0.60, 1), (0.50, 1)], level=1) == pytest.approx([0.60, 0.50])
