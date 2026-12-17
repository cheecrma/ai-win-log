# AI WIN LOG

AI 시대에서 이기기 위한 기록.

평일 아침 06:50, 저녁 17:50에 새로 나온 AI 기능을 자동으로 모아 인스타그램 캐러셀로 올립니다.

- **1장 날짜 표지**: "12.17 / 2026년 12월 17일 목요일 오전" + 오늘 다룬 항목 목록
- **2장부터 기능별 카드**: 위에는 공식 데모 클립(5~8초, 영상 슬라이드) 또는 공식 이미지, 공식 페이지 캡처를 브라우저 창 프레임에 넣고 출처 표기. 아래에는 번호, 한 줄 제목, 대화체 설명
- **피드 사이트**(GitHub Pages): 원문 링크와 YouTube 영상 모음. 인스타 프로필 링크로 사용
- 텔레그램은 선택 사항입니다. 키를 넣지 않으면 건너뜁니다

```
GitHub Actions (평일 2회)
  build      공식 블로그, 공식 YouTube RSS 수집 → LLM 선별, 작성 → 카드 이미지 → docs/ 갱신
  deploy     GitHub Pages 배포 (인스타가 이미지를 가져갈 공개 URL)
  distribute 텔레그램 → 인스타 게시 (data/state.json으로 중복 게시 방지)
```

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
Actions 탭 > "AI 트렌드 피드" > **Run workflow**. 로그에서 `[수집 실패]`가 뜨는 피드는 `config.json`에서 주소를 고치거나 지우세요. YouTube 채널 ID는 첫 실행 로그로 확인이 필요합니다.

## 운영 메모
- 시크릿이 비어 있으면 해당 채널만 건너뛰고 나머지는 정상 진행됩니다. 텔레그램부터 붙이고 인스타는 나중에 붙여도 됩니다.
- 미디어는 각 사 공식 발표 페이지에 있는 자료만 씁니다. 영상은 5~8초만 잘라 쓰고, 출처를 슬라이드에 표기합니다. YouTube 영상은 내려받지 않고 사이트에서 링크와 임베드로만 보여줍니다.
- 인스타 앱에서 넣는 배경음악은 API 자동 게시로는 넣을 수 없어 영상 슬라이드는 무음입니다.
- 폰트: Pretendard (SIL OFL 1.1, fonts/NOTICE.txt)
- `config.json`의 `instagram_ai_label`을 `true`로 하면 인스타의 AI 정보 라벨이 붙습니다.
- 새 기능 발표가 없는 회차는 아무것도 올리지 않습니다.
- GitHub 예약 실행은 붐비는 시간대에 10~30분 늦어질 수 있습니다.
- 수정 포인트: 슬라이드 디자인과 색 `pipeline/render.py` 상단, 문체와 선별 기준 `pipeline/curate.py`의 SYSTEM, 피드 소스 `config.json`
