# 인하키오 — 인하대 LMS 과제 · 웹강 도우미

> 인하대학교 LMS(`learn.inha.ac.kr`)에 흩어진 **과제 마감 · 웹강 수강 시간**을 한 화면에 모으고,
> 과목별 **Google 캘린더**에 마감 일정과 알림을 자동으로 넣어 주는 Streamlit 앱 · 2024년 1학기 팀 프로젝트

| | |
|---|---|
| 기간 | 2024.05 – 2024.06 |
| 형태 | 팀 프로젝트 (개발 대부분 담당: LMS 크롤링 · 캘린더 연동 · Streamlit 화면 · 자동 갱신) |
| 기술 | Python · Selenium · BeautifulSoup · Streamlit · Google Calendar API · schedule |

## 왜 만들었나
과목마다 LMS 페이지를 하나씩 열어 과제 마감과 남은 웹강을 확인해야 했다. 과제는 마감 직전에야 알게 되고,
주차별로 웹강을 몇 분 더 들어야 하는지는 직접 계산해야 했다. 이를 **로그인 한 번**으로 끝내는 것이 목표였다.

## 기능
| 메뉴 | 하는 일 |
|---|---|
| 대기화면 | 이번 주차 · **남은 웹강 시간** · 남은 과제(마감순)를 한눈에 |
| 내 강의목록 | 내 과목 추가 · 삭제 · 업데이트, 과목별 과제 목록, 끝낸 과제 **완료 표시**(취소선) |
| 학과별 과목 리스트 · 과목검색 | 학과별 전체 과목 목록(`course_info.txt`)에서 골라 내 강의목록에 추가 |
| 웹강 시간계산 | 과목별 진도 페이지에서 *필요 시간 − 들은 시간*을 계산해 **주차별 · 전체 남은 시간** 합계 |
| 과제 시간 | 과목별 과제 타이머 / 직접 입력 → 그 과목 과제에 보통 얼마나 걸리는지 기록 |
| 캘린더 | 과목마다 Google 캘린더를 만들어 과제 마감을 넣고, 앱 안에 캘린더를 띄움 |

### 자동 갱신과 맞춤 알림
- 하루 4번(00 · 03 · 12 · 19시) 내 과목의 과제를 다시 긁어 캘린더를 새로 고친다 (`schedule`).
- 캘린더 알림은 고정값이 아니라 **내가 그 과목 과제에 실제로 걸린 시간(타이머 평균)** 만큼 앞당겨 울린다.
  직접 설정한 일수 알림과 기본 하루 전 알림도 함께 넣는다.

## 구조
```
app.py            Streamlit 앱 전체 (로그인 → 메뉴)
  ├─ my_job / crawl_assignments_for_course   Selenium 으로 LMS 로그인 → 과목별 과제(mod/assign) 크롤링
  ├─ get_course_html / process_assignments   진도 페이지(report/ubcompletion) → 웹강 필요 · 수강 시간 계산
  ├─ google_calendar_service / add_event_to_calendar   과목별 캘린더 만들기 · 일정 · 알림 넣기
  └─ schedule_jobs                            하루 4번 자동 갱신
course_info.txt   학과별 과목 · LMS 과목 ID 목록
courses.json      앱에 미리 넣어 둔 과목 예시
```

## 실행
```bash
pip install -r requirements.txt
# Google Cloud 콘솔에서 Calendar API 를 켜고 OAuth 클라이언트(데스크톱 앱) JSON 을 받아
# 이 폴더에 client_secret.json 으로 두거나 GOOGLE_CLIENT_SECRETS 환경 변수로 경로 지정
streamlit run app.py
```
- 크롬이 필요하다(webdriver-manager 가 드라이버를 맞춰 받음).
- 아이디 · 비밀번호는 화면에서 입력하며 파일에 저장하지 않는다. OAuth 토큰(`token.pickle`) 등은 `.gitignore` 로 제외.

## 만들면서
- 처음에는 과제 알림 · 웹강 시간 · 공지를 각각 따로 스크립트로 만들었고(과제 → 텍스트 파일 → 캘린더, 주차별 웹강 시간표),
  마지막에 하나의 Streamlit 앱으로 합쳤다. 초기 스크립트는 개인 로그인 정보가 들어 있어 이 저장소에는 넣지 않았다.
- LMS 는 로그인 뒤 자바스크립트로 그려지는 페이지가 많아 `requests` 대신 Selenium 으로 렌더링 후 BeautifulSoup 으로 파싱했다.

## 한계
- LMS 화면 구조가 바뀌면 크롤링 선택자를 고쳐야 한다.
- 자동 갱신은 앱이 켜져 있는 동안만 돈다(로컬 실행 기준).
