import numpy as np

TOP_K = 4
# 관련 없는 청크를 빼는 기준. 로컬 임베딩 모델과 샘플 문서로 정한 값이라
# 모델이나 문서를 바꾸면 다시 맞춰야 한다.
MIN_SCORE = 0.3   # 이보다 낮으면 질문과 무관하다고 본다
MARGIN = 0.15     # 1위보다 이만큼 넘게 낮으면 뺀다


def search(conn, embedder, question, user_level, min_score=MIN_SCORE, margin=MARGIN):
    """유저 등급으로 볼 수 있는 청크 중에서만 질문과 가까운 순으로 고른다.

    권한 조건은 이 SQL에서 적용한다. 권한 밖 청크는 DB에서 읽히지도 않으므로
    유사도 순위, Claude 프롬프트, 응답 어디에도 나타날 수 없다.
    """
    rows = conn.execute(
        "SELECT document, section, content, min_level, embedding FROM chunks WHERE min_level <= ?",
        (user_level,),
    ).fetchall()
    if not rows:
        return []
    vectors = np.stack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
    scores = vectors @ embedder.embed([question])[0]  # 단위 벡터라 내적이 코사인 유사도다
    top = np.argsort(-scores)[:TOP_K]
    # 1위 점수는 허용된 청크에서만 나온다. 숨겨진 청크는 결과에 영향을 주지 않는다.
    cutoff = max(min_score, scores[top[0]] - margin)
    return [
        {
            "document": rows[i]["document"],
            "section": rows[i]["section"],
            "content": rows[i]["content"],
            "min_level": rows[i]["min_level"],
            "score": round(float(scores[i]), 3),
        }
        for i in top
        if scores[i] >= cutoff
    ]
