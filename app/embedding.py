import numpy as np
from fastembed import TextEmbedding

MODEL = "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"


class LocalEmbedder:
    """로컬에서 실행되는 다국어 임베딩. 최초 1회 모델(약 1GB)을 내려받는다."""

    def __init__(self):
        self._model = TextEmbedding(MODEL)

    def embed(self, texts):
        vectors = np.array(list(self._model.embed(texts)), dtype=np.float32)
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
