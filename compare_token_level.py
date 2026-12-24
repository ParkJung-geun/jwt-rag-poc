"""토큰의 등급을 믿으면 생기는 일을 비교한다: python compare_token_level.py

등급 변경은 트랜잭션 안에서만 하고 끝나면 되돌린다. 실제 API에는 이런 방식이 없다.
"""
import sqlite3
import sys

from app import auth, config

SECRET = "compare-script-only-secret-not-used-by-server"
# 두 방식은 WHERE에 넣는 등급만 다르다.
QUERY = "SELECT document, section, min_level FROM chunks WHERE min_level <= ? ORDER BY id"


def compare(db_path):
    """(토큰 등급을 믿은 결과, DB 등급을 읽은 결과). DB는 바꾸지 않는다."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        set_level = "UPDATE users SET level = ? WHERE username = 'manager'"
        conn.execute(set_level, (2,))
        manager = conn.execute("SELECT * FROM users WHERE username = 'manager'").fetchone()
        token = auth.issue_token(manager, SECRET)  # 매니저일 때 로그인
        conn.execute(set_level, (1,))  # 그 뒤 일반으로 강등

        user = auth.user_from_token(conn, token, SECRET)  # 서명도 만료도 정상이라 통과한다
        results = [
            [tuple(r) for r in conn.execute(QUERY, (level,))]
            for level in (user["token_level"], user["level"])
        ]
        return tuple(results)
    finally:
        conn.rollback()
        conn.close()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print("1. manager가 Lv2일 때 로그인해 토큰을 받았다.")
    print("2. 관리자가 manager를 Lv1로 내렸다. 토큰은 아직 만료되지 않았다.")
    print("3. 같은 토큰으로 볼 수 있는 청크를 조회한다.")
    wrong, right = compare(config.DB_PATH)
    for label, rows in (("잘못된 방식: 토큰의 등급(Lv2)을 믿음", wrong),
                        ("이 앱의 방식: DB의 현재 등급(Lv1)을 읽음", right)):
        print(f"\n[{label}] {len(rows)}개")
        for document, section, level in rows:
            print(f"  Lv{level} | {document} - {section}")
