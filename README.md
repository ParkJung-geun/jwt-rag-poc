# JWT 권한별 RAG PoC

같은 질문을 해도 로그인한 유저의 등급에 따라 조회되는 문서 청크와 Claude의 답변이 달라지는 것을 보여주는 PoC입니다.

- 등급: 일반(1) < 매니저(2) < 임원(3). 높은 등급은 아래 등급의 청크도 봅니다.
- 권한 조건은 검색 SQL에서 적용합니다. 권한 밖 청크는 DB에서 읽히지 않으므로 순위 계산, Claude 프롬프트, 응답 어디에도 들어가지 않습니다.
- 최대 4개를 고르되, 유사도가 0.3 미만이거나 1위보다 0.15 넘게 낮은 청크는 뺍니다(`app/search.py`). 샘플 문서로 맞춘 값이라 무관한 청크가 가끔 남을 수 있습니다.
- JWT에는 유저 ID만 담고 등급은 요청마다 DB에서 읽습니다. 등급을 바꾸면 이미 발급된 토큰에도 바로 반영됩니다.

```mermaid
sequenceDiagram
  actor U as 유저
  participant S as FastAPI
  participant D as SQLite
  participant C as Claude API
  U->>S: 아이디, 비밀번호
  S-->>U: JWT (유저 ID, 만료 30분)
  U->>S: 질문 + JWT
  S->>S: 서명과 만료 검증
  S->>D: 현재 등급 조회
  S->>D: min_level이 유저 등급 이하인 청크 조회
  D-->>S: 허용된 청크만
  S->>S: 로컬 임베딩으로 관련 청크 선택 (최대 4개)
  S->>C: 질문 + 선택된 청크
  C-->>S: 답변
  S-->>U: 답변 + 근거 청크
```

## 실행

Python 3.11에서 확인했습니다. 아래는 Windows PowerShell 기준입니다.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app.ingest                 # 최초 1회 임베딩 모델(약 1GB)을 내려받습니다
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python -m uvicorn app.main:app
```

http://127.0.0.1:8000 에 접속합니다. API 키를 쓰려면 `.env.example`을 `.env`로 복사해 `ANTHROPIC_API_KEY`를 채웁니다. Claude 인증이 없어도 권한별 청크 검색은 동작하고, 답변 자리에 안내 문구가 나옵니다.

| 아이디 | 비밀번호 | 등급 |
|---|---|---|
| `staff` | `demo-staff` | 1 일반 |
| `manager` | `demo-manager` | 2 매니저 |
| `exec` | `demo-exec` | 3 임원 |

세 계정으로 같은 질문을 해 보세요.

- 올해 성과급 기준과 재원을 알려줘
- 내년 조직 개편은 어떻게 돼?
- 신제품 언제 얼마에 나와?

## 문서 추가

`data/*.md`에 넣고 `python -m app.ingest`를 다시 실행합니다. 섹션마다 등급을 적습니다.

```markdown
# 문서 제목

## 모두가 보는 내용 {level=1}
...

## 임원만 보는 내용 {level=3}
...
```

등급이 없거나 불분명하면 공개로 처리하지 않고 적재를 중단합니다. 다시 적재하면 시연 계정의 비밀번호와 등급도 초기화됩니다.

## 테스트

```powershell
python -m pytest
```

가짜 임베딩과 가짜 Claude를 써서 네트워크와 비용 없이 실행됩니다.

## 구조

| 파일 | 역할 |
|---|---|
| `app/auth.py` | 비밀번호 검증, JWT 발급과 검증 |
| `app/ingest.py` | 문서를 등급이 붙은 청크로 나눠 저장 |
| `app/search.py` | 권한 필터와 유사도 검색 |
| `app/answer.py` | 허용된 청크로 Claude 답변 생성 |
| `app/api.py` | API 라우트 |
| `app/main.py` | 실제 설정을 연결한 서버 |

## 한계

- 비밀번호가 공개된 시연 계정이 있으므로 로컬에서만 실행하세요. 로그인 시도 제한과 토큰 폐기 기능은 없습니다.
- 검색된 청크는 Anthropic API로 전송됩니다. 기본 모델 Claude Opus 5.6은 30일 데이터 보관이 필요합니다. 샘플 문서는 모두 가상입니다.
- 허용된 청크를 매번 전부 비교하므로 대량 문서에는 맞지 않습니다. 확장한다면 PostgreSQL + pgvector와 행 수준 보안(RLS)을 권합니다.
