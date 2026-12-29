# AI WIN LOG

AI 시대에서 이기기 위한 기록.

매일 아침 06:50, 새 AI 소식 하나를 골라 깊게 풀어 인스타그램 캐러셀과 릴스로 올립니다.

## 만드는 순서

1. 수집: 회사 공식 블로그, 공식 YouTube, Hugging Face 공식 계정만 봅니다. 개인이 올린 모델은 쓰지 않습니다 (`pipeline/sources.py`)
2. 고르기: 최근 6일 안에 다룬 유형(영상 생성, 로봇 등)은 피합니다. 새 유형이 모두 탈락한 날만 최근 유형도 오래된 순서로 보되, 실제 시연 영상이 있어야 씁니다
3. 쓰기: 원문 본문을 읽고 이전과 달라진 점의 근거 문장이 있을 때만 씁니다. 근거가 없으면 다음 소식으로 넘어갑니다
4. 그리기: 시연 영상에서 볼 만한 구간을 골라 표지, 시연, 전과 후, 동작 방식, 수치, 다른 소식 순으로 만듭니다
5. 게시: 캐러셀, 릴스, 원문 링크 댓글

달라진 점이 분명한 소식이 없는 날은 아무것도 올리지 않습니다.

## 미리보기 (게시하지 않음)

Actions 탭 > AI WIN LOG > Run workflow > preview 칸에 `yes`.
끝나면 실행 화면 아래 Artifacts의 `preview`를 내려받아 카드, 릴스, 캡션을 확인합니다.

## 처음 설정 (약 1시간)

### 1. GitHub 저장소
1. 새 **Public** 저장소 `ai-trend-feed`를 만들고 이 폴더 전체를 올립니다.
2. Settings > Pages > Source를 **GitHub Actions**로 바꿉니다.
3. `config.json`의 `site_url`, `instagram_handle`, `telegram_channel_url`, `brand`를 본인 것으로 바꿉니다.

### 2. LLM API 키
- Claude Max 구독에 포함된 월간 API 크레딧을 Claude Console(platform.claude.com)에서 받은 뒤, 같은 콘솔에서 키 발급 → Secrets `ANTHROPIC_API_KEY`
- OpenAI를 쓰려면: Secrets `OPENAI_API_KEY`, Variables `LLM_PROVIDER=openai`
- 모델을 바꾸려면 Variables `LLM_MODEL`

### 3. 텔레그램 채널 (선택)
1. 텔레그램에서 @BotFather → `/newbot` → 봇 토큰 받기 → Secrets `TELEGRAM_BOT_TOKEN`
2. 공개 채널을 만들고 봇을 **관리자**로 추가
3. Secrets `TELEGRAM_CHAT_ID` = `@채널아이디`

### 4. 인스타그램
1. 인스타 계정을 **프로페셔널(크리에이터 또는 비즈니스)** 계정으로 전환
2. developers.facebook.com에서 앱 생성 → **Instagram API (Instagram 로그인 방식)** 추가
3. 권한 `instagram_business_basic`, `instagram_business_content_publish`로 본인 계정 토큰 생성
4. 단기 토큰을 장기 토큰(60일)으로 교환 → Secrets `IG_ACCESS_TOKEN`
5. 계정 ID → Secrets `IG_USER_ID`
6. 토큰은 60일마다 만료됩니다. 한 달에 한 번 `python -m pipeline refresh-ig`로 갱신해 Secrets를 바꿔 주세요.

### 5. 첫 실행
Actions 탭 > "AI WIN LOG" > **Run workflow**. 처음에는 preview 칸에 `yes`를 넣어 게시 없이 확인합니다. 로그에서 `[수집 실패]`가 뜨는 피드는 `config.json`에서 주소를 고치거나 지우세요. YouTube 채널 ID는 첫 실행 로그로 확인이 필요합니다.

## 운영 메모
- 시크릿이 비어 있으면 해당 채널만 건너뛰고 나머지는 정상 진행됩니다. 텔레그램부터 붙이고 인스타는 나중에 붙여도 됩니다.
- 미디어는 각 사 공식 발표 페이지에 있는 자료만 씁니다. 캐러셀은 영상마다 최대 8초, 릴스는 최대 14초만 잘라 쓰고 출처를 표기합니다. YouTube 영상은 내려받지 않고 사이트에서 링크와 임베드로만 보여줍니다.
- 인스타 앱에서 넣는 배경음악은 API 자동 게시로는 넣을 수 없어 영상 슬라이드는 무음입니다.
- 폰트: Pretendard (SIL OFL 1.1, fonts/NOTICE.txt)
- `config.json`의 `instagram_ai_label`을 `true`로 하면 인스타의 AI 정보 라벨이 붙습니다.
- GitHub 예약 실행은 붐비는 시간대에 10~30분 늦어질 수 있습니다.
수정 포인트: 디자인 `pipeline/render.py`, 문체와 선별 기준 `pipeline/curate.py`, 허용하는 계정 `pipeline/sources.py`, 피드와 해시태그 `config.json`
규칙 확인: `python -m unittest discover tests`
