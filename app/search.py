import re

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
        "SELECT id, document, section, content, min_level, embedding FROM chunks WHERE min_level <= ?",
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
            "id": rows[i]["id"],
            "document": rows[i]["document"],
            "section": rows[i]["section"],
            "content": rows[i]["content"],
            "min_level": rows[i]["min_level"],
            "score": round(float(scores[i]), 3),
        }
        for i in top
        if scores[i] >= cutoff
    ]


def read_chunks(conn, chunk_ids, user_level):
    """ID로 원문을 읽는다. 검색과 같은 권한 조건을 걸고, 요청한 순서를 지킨다."""
    if not chunk_ids:
        return []
    marks = ",".join("?" * len(chunk_ids))
    rows = conn.execute(
        f"SELECT id, document, section, content, min_level FROM chunks "
        f"WHERE min_level <= ? AND id IN ({marks})",
        (user_level, *chunk_ids),
    ).fetchall()
    found = {r["id"]: dict(r) for r in rows}
    return [found[i] for i in chunk_ids if i in found]


def split_terms(question):
    """'휴가는 며칠' -> {'휴가', '가는', '며칠'}. 조사가 붙어도 찾도록 두 글자씩 자른다."""
    return {
        word[i : i + 2]
        for word in re.findall(r"\w+", question.lower())
        for i in range(len(word) - 1)
    }


def search_by_keyword(conn, question, user_level):
    """키가 없을 때 쓰는 검색. 겹치는 조각이 30% 이상인 청크를 많이 겹치는 순으로 고른다."""
    terms = split_terms(question)
    rows = conn.execute(
        "SELECT id, document, section, content, min_level FROM chunks "
        "WHERE min_level <= ? ORDER BY id",  # 권한 조건은 벡터 검색과 같다
        (user_level,),
    ).fetchall()
    scored = []
    for row in rows:
        text = f"{row['document']} {row['section']} {row['content']}".lower()
        score = sum(term in text for term in terms)
        if score >= max(1, len(terms) * 0.3):
            scored.append((score, dict(row)))
    scored.sort(key=lambda pair: -pair[0])  # 점수가 같으면 id 순서 유지
    return [row for _, row in scored[:TOP_K]]
