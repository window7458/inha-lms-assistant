import json
import os
import pickle
import time
import schedule
import threading
from datetime import datetime, timedelta
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
import streamlit as st
import pandas as pd
import streamlit.components.v1 as components

SCOPES = ['https://www.googleapis.com/auth/calendar']
CLIENT_SECRETS_FILE = os.environ.get('GOOGLE_CLIENT_SECRETS', 'client_secret.json')  # Google Cloud 콘솔에서 받은 OAuth 클라이언트 파일 (저장소에 넣지 않음)
TOKEN_PATH = 'token.pickle'

# Google Calendar 서비스 설정
def google_calendar_service():
    creds = None
    if os.path.exists(TOKEN_PATH):
        os.remove(TOKEN_PATH)  # 기존 토큰 파일 삭제
    if os.path.exists(TOKEN_PATH):
        with open(TOKEN_PATH, 'rb') as token:
            creds = pickle.load(token)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRETS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
            with open(TOKEN_PATH, 'wb') as token:
                pickle.dump(creds, token)

    if creds:
        service = build('calendar', 'v3', credentials=creds)
        return service
    else:
        print("Google Calendar 서비스를 초기화하는데 실패했습니다.")
        return None

# 캘린더 삭제
def delete_all_calendars(service):
    calendar_list = service.calendarList().list().execute()
    for calendar_entry in calendar_list['items']:
        calendar_id = calendar_entry['id']
        if calendar_id != 'primary':
            try:
                service.calendars().delete(calendarId=calendar_id).execute()
                print(f"삭제된 캘린더: {calendar_entry['summary']} (ID: {calendar_id})")
                time.sleep(1)  # 각 삭제 후에 지연 시간을 추가합니다.
            except Exception as e:
                print(f"캘린더 삭제 실패: {calendar_entry['summary']} (ID: {calendar_id}) - {str(e)}")

# 과목별 캘린더 생성
def create_subject_calendar(service, subject_name):
    calendar = {
        'summary': subject_name,
        'timeZone': 'Asia/Seoul'
    }
    try:
        created_calendar = service.calendars().insert(body=calendar).execute()
        time.sleep(1)  # 캘린더 생성 후에 지연 시간을 추가합니다.
        return created_calendar['id']
    except Exception as e:
        print(f"캘린더 생성 실패: {subject_name} - {str(e)}")
        return None

# 캘린더 초기화
def clear_calendar(service, calendar_id):
    now = datetime.now().isoformat() + 'Z'
    events_result = service.events().list(calendarId=calendar_id, timeMin=now, singleEvents=True,
                                          orderBy='startTime').execute()
    events = events_result.get('items', [])

    for event in events:
        service.events().delete(calendarId=calendar_id, eventId=event['id']).execute()
        time.sleep(0.5)  # 각 삭제 후에 지연 시간을 추가합니다.

# 알림 추가
def get_notifications(subject_name):
    notifications = []

    if subject_name in st.session_state['manual_time_data']:
        for manual_time in st.session_state['manual_time_data'][subject_name]:
            days = manual_time.days
            if days > 0:
                notifications.append({
                    'method': 'popup',
                    'minutes': days * 24 * 60
                })

    if subject_name in st.session_state['timer_data']:
        avg_time = sum(st.session_state['timer_data'][subject_name], timedelta()) / len(st.session_state['timer_data'][subject_name])
        total_minutes = avg_time.total_seconds() // 60
        if total_minutes > 0:
            notifications.append({
                'method': 'popup',
                'minutes': int(total_minutes)
            })

    notifications.append({
        'method': 'popup',
        'minutes': 24 * 60
    })

    return notifications

# 캘린더에 이벤트 추가
def add_event_to_calendar(service, calendar_id, assignment_name, due_date, notifications=[]):
    try:
        start_date = datetime.strptime(due_date, "%Y-%m-%d %H:%M") - timedelta(days=1)
    except ValueError:
        print(f"잘못된 날짜 형식: {due_date}")
        return

    end_date = start_date + timedelta(hours=1)

    event = {
        'summary': assignment_name,
        'start': {
            'dateTime': start_date.isoformat(),
            'timeZone': 'Asia/Seoul',
        },
        'end': {
            'dateTime': end_date.isoformat(),
            'timeZone': 'Asia/Seoul',
        },
        'reminders': {
            'useDefault': False,
            'overrides': notifications
        }
    }

    try:
        event = service.events().insert(calendarId=calendar_id, body=event).execute()
        time.sleep(1)  # 이벤트 추가 후에 지연 시간을 추가합니다.
        print(f"일정 추가됨: {event.get('htmlLink')}")
    except Exception as e:
        print(f"이벤트 추가 실패: {assignment_name} - {str(e)}")

# 파일에서 과제 정보 파싱
def parse_assignments_from_file(filename):
    assignments = {}
    with open(filename, 'r', encoding='utf-8') as file:
        current_subject = None
        for line in file:
            parts = line.strip().split('\t')
            if len(parts) >= 3:
                department = parts[0]
                course_name_id = parts[1]
                course_id = parts[2]
                if department not in assignments:
                    assignments[department] = {}
                assignments[department][course_name_id] = course_id
    return assignments

# 과제 크롤링 및 Google Calendar 업데이트
def my_job(subject_ids, username, password):
    print("모든 과목에 대한 데이터 크롤링 및 Google Calendar 업데이트 시작...")

    options = webdriver.ChromeOptions()
    options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)

    login_url = 'https://learn.inha.ac.kr/login/index.php'
    driver.get(login_url)

    try:
        username_input = WebDriverWait(driver, 20).until(EC.presence_of_element_located((By.NAME, 'username')))
        password_input = WebDriverWait(driver, 20).until(EC.presence_of_element_located((By.NAME, 'password')))

        username_input.send_keys(username)
        password_input.send_keys(password)
        password_input.send_keys(Keys.RETURN)

        time.sleep(5)

        all_assignments = {}

        for subject_name, subject_id in subject_ids.items():
            print(f"{subject_name} ({subject_id})에 대한 작업을 수행합니다.")

            assignment_url = f'https://learn.inha.ac.kr/mod/assign/index.php?id={subject_id}'
            driver.get(assignment_url)

            page_source = driver.page_source
            soup = BeautifulSoup(page_source, 'html.parser')

            assignment_table = soup.find("table", {"class": "generaltable"})
            assignments_list = []

            if assignment_table:
                rows = assignment_table.find_all("tr")
                for row in rows:
                    columns = row.find_all("td")
                    if len(columns) >= 5:
                        assignment_name = columns[1].text.strip()
                        assignment_due = columns[2].text.strip()

                        assignments_list.append(
                            {'name': f"{subject_name} - {assignment_name}", 'due_date': assignment_due})

            all_assignments[subject_name] = assignments_list

        st.session_state['all_assignments'] = all_assignments

    except Exception as e:
        print("예외 발생:", e)
    finally:
        driver.quit()

    service = google_calendar_service()

    if service:
        delete_all_calendars(service)

        calendar_ids = {}
        for subject_name in ["전체"] + list(subject_ids.keys()):
            calendar_id = create_subject_calendar(service, subject_name)
            if calendar_id:
                calendar_ids[subject_name] = calendar_id

        assignments = st.session_state['all_assignments']

        for subject_name, assignments_list in assignments.items():
            for assignment in assignments_list:
                if subject_name in calendar_ids:
                    notifications = []
                    if subject_name != "전체":
                        notifications = get_notifications(subject_name)
                    add_event_to_calendar(service, calendar_ids[subject_name], assignment['name'], assignment['due_date'], notifications)
                if "전체" in calendar_ids:
                    add_event_to_calendar(service, calendar_ids["전체"], assignment['name'], assignment['due_date'])

# 세션 상태 초기화
def init_session_state():
    if 'my_courses' not in st.session_state:
        st.session_state['my_courses'] = load_my_courses()
    if 'courses_dict' not in st.session_state:
        st.session_state['courses_dict'] = load_courses()
    if 'calendar_ids' not in st.session_state:
        st.session_state['calendar_ids'] = {}
    if 'completed_assignments' not in st.session_state:
        st.session_state['completed_assignments'] = {}
    if 'logged_in' not in st.session_state:
        st.session_state['logged_in'] = False
    if 'username' not in st.session_state:
        st.session_state['username'] = ''
    if 'password' not in st.session_state:
        st.session_state['password'] = ''
    if 'all_assignments' not in st.session_state:
        st.session_state['all_assignments'] = {}
    if 'total_required_times' not in st.session_state:
        st.session_state['total_required_times'] = {}
    if 'remaining_assignments' not in st.session_state:
        st.session_state['remaining_assignments'] = []
    if 'remaining_video_time' not in st.session_state:
        st.session_state['remaining_video_time'] = 0
    if 'timer_data' not in st.session_state:
        st.session_state['timer_data'] = {}
    if 'manual_time_data' not in st.session_state:
        st.session_state['manual_time_data'] = {}

# 내 강의 목록 저장
def save_my_courses(my_courses):
    with open('my_courses.json', 'w', encoding='utf-8') as f:
        json.dump(my_courses, f, ensure_ascii=False, indent=4)

# 내 강의 목록 불러오기
def load_my_courses():
    try:
        with open('my_courses.json', 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}

# 과목 정보 저장
def save_courses(courses_dict):
    with open('courses.json', 'w', encoding='utf-8') as f:
        json.dump(courses_dict, f, ensure_ascii=False, indent=4)

# 과목 정보 불러오기
def load_courses():
    try:
        with open('courses.json', 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}

# 파일에서 학과 목록 가져오기
def get_departments_from_file(filename):
    assignments = parse_assignments_from_file(filename)
    return sorted(assignments.keys())

# 과목 추가
def add_course(department, course_name, course_id):
    if course_name not in st.session_state['courses_dict'][department]:
        st.session_state['courses_dict'][department][course_name] = course_id
        save_courses(st.session_state['courses_dict'])
        st.experimental_rerun()

# 과목 제거
def remove_course(department, course_name):
    if course_name in st.session_state['courses_dict'][department]:
        del st.session_state['courses_dict'][department][course_name]
        save_courses(st.session_state['courses_dict'])
        st.experimental_rerun()

# 내 강의 목록에 과목 추가
def add_to_my_courses(course_name, course_id):
    if course_name not in st.session_state['my_courses']:
        st.session_state['my_courses'][course_name] = course_id
        save_my_courses(st.session_state['my_courses'])
        st.experimental_rerun()

# 내 강의 목록에서 과목 제거
def remove_from_my_courses(course_name):
    if course_name in st.session_state['my_courses']:
        del st.session_state['my_courses'][course_name]
        save_my_courses(st.session_state['my_courses'])
        st.experimental_rerun()

# 과제 완료 표시
def mark_assignment_completed(course_name, assignment_name):
    if course_name not in st.session_state['completed_assignments']:
        st.session_state['completed_assignments'][course_name] = set()
    st.session_state['completed_assignments'][course_name].add(assignment_name)
    st.experimental_rerun()

# 내 강의 목록 가져오기
def get_my_courses_dict():
    return st.session_state['my_courses']

# 모든 캘린더 가져오기
def get_all_calendars(service):
    calendar_list = service.calendarList().list().execute()
    calendar_dict = {}
    for calendar in calendar_list['items']:
        calendar_summary = calendar['summary']
        if 'task 1' not in calendar_summary.lower() and '대한민국의 휴일' not in calendar_summary:
            calendar_dict[calendar_summary] = calendar['id']
    return calendar_dict

# 캘린더 업데이트
def update_calendar():
    service = google_calendar_service()
    if service:
        calendar_dict = get_all_calendars(service)
        st.session_state['calendar_ids'] = calendar_dict
        st.success("캘린더 업데이트 완료!")

# 과목 검색
def search_courses(assignments, search_query):
    result = {}
    for department, courses in assignments.items():
        for course_name, course_id in courses.items():
            if search_query.lower() in course_name.lower():
                result[course_name] = course_id
    return result

# 과제 크롤링
def crawl_assignments_for_course(course_id):
    assignments = []
    options = webdriver.ChromeOptions()
    options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")

    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)

    login_url = 'https://learn.inha.ac.kr/login/index.php'
    driver.get(login_url)

    try:
        username_input = WebDriverWait(driver, 20).until(EC.presence_of_element_located((By.NAME, 'username')))
        password_input = WebDriverWait(driver, 20).until(EC.presence_of_element_located((By.NAME, 'password')))

        username_input.send_keys(st.session_state['username'])
        password_input.send_keys(st.session_state['password'])
        password_input.send_keys(Keys.RETURN)

        time.sleep(5)

        assignment_url = f'https://learn.inha.ac.kr/mod/assign/index.php?id={course_id}'
        driver.get(assignment_url)

        page_source = driver.page_source
        soup = BeautifulSoup(page_source, 'html.parser')

        assignment_table = soup.find("table", {"class": "generaltable"})
        if assignment_table:
            rows = assignment_table.find_all("tr")
            for row in rows:
                columns = row.find_all("td")
                if len(columns) >= 5:
                    assignment_name = columns[1].text.strip()
                    assignment_due = columns[2].text.strip()
                    assignments.append({'name': assignment_name, 'due_date': assignment_due})
    except Exception as e:
        print("예외 발생:", e)
    finally:
        driver.quit()

    return assignments

# 강의 HTML 가져오기
def get_course_html(username, password, subject_id):
    chrome_options = webdriver.ChromeOptions()
    chrome_options.add_argument("--headless")
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=chrome_options)

    login_url = 'https://learn.inha.ac.kr/login/index.php'
    driver.get(login_url)

    try:
        username_input = WebDriverWait(driver, 20).until(EC.presence_of_element_located((By.NAME, 'username')))
        username_input.send_keys(username)
        password_input = WebDriverWait(driver, 20).until(EC.presence_of_element_located((By.NAME, 'password')))
        password_input.send_keys(password)
        password_input.send_keys(Keys.RETURN)

        time.sleep(5)

        course_url = f'https://learn.inha.ac.kr/report/ubcompletion/user_progress_a.php?id={subject_id}'
        driver.get(course_url)

        page_source = driver.page_source
    finally:
        driver.quit()

    return BeautifulSoup(page_source, 'html.parser')

# 버튼 태그 제거
def remove_button_tags(soup):
    for button in soup.find_all('button'):
        button.decompose()

# 문자열이 정수인지 확인
def is_integer(value):
    try:
        int(value)
        return True
    except ValueError:
        return False

# 시간 문자열을 초로 변환
def convert_time_to_seconds(time_str):
    if not time_str or time_str == '-':
        return 0
    parts = time_str.split(':')
    if len(parts) == 2:
        m, s = map(int, parts)
        return m * 60 + s
    elif len(parts) == 3:
        h, m, s = map(int, parts)
        return h * 3600 + m * 60 + s
    else:
        return int(time_str)

# 초를 mm:ss 형식으로 변환
def convert_seconds_to_mmss(seconds):
    m, s = divmod(seconds, 60)
    return f"{m:02}:{s:02}"

# 필요한 시간 계산
def calculate_required_time(fil_sik, nae_shik):
    fil_sik_seconds = convert_time_to_seconds(fil_sik)
    nae_shik_seconds = convert_time_to_seconds(nae_shik)
    required_seconds = fil_sik_seconds - nae_shik_seconds
    return required_seconds if required_seconds > 0 else 0

# 과제 처리
def process_assignments(assignments_info):
    week_times = {}
    current_week = None
    week_required_time = 0

    for assignment in assignments_info:
        if '주차' in assignment:
            if assignment['주차'] != current_week:
                if current_week is not None:
                    week_times[current_week] = convert_seconds_to_mmss(week_required_time)
                current_week = assignment['주차']
                week_required_time = 0
            week_required_time += convert_time_to_seconds(assignment['필요 시간'])
        else:
            week_required_time += convert_time_to_seconds(assignment['필요 시간'])

    if current_week is not None:
        week_times[current_week] = convert_seconds_to_mmss(week_required_time)

    return week_times

# 마감일에 해당하는 주차 가져오기
def get_week_for_due_date(due_date):
    try:
        due_date = datetime.strptime(due_date, "%Y-%m-%d %H:%M").date()
    except ValueError:
        print(f"잘못된 날짜 형식: {due_date}")
        return None

    week_mapping = {
        1: (datetime(2024, 3, 4).date(), datetime(2024, 3, 10).date()),
        2: (datetime(2024, 3, 11).date(), datetime(2024, 3, 17).date()),
        3: (datetime(2024, 3, 18).date(), datetime(2024, 3, 24).date()),
        4: (datetime(2024, 3, 25).date(), datetime(2024, 3, 31).date()),
        5: (datetime(2024, 4, 1).date(), datetime(2024, 4, 7).date()),
        6: (datetime(2024, 4, 8).date(), datetime(2024, 4, 14).date()),
        7: (datetime(2024, 4, 15).date(), datetime(2024, 4, 21).date()),
        8: (datetime(2024, 4, 22).date(), datetime(2024, 4, 28).date()),
        9: (datetime(2024, 4, 29).date(), datetime(2024, 5, 5).date()),
        10: (datetime(2024, 5, 6).date(), datetime(2024, 5, 12).date()),
        11: (datetime(2024, 5, 13).date(), datetime(2024, 5, 19).date()),
        12: (datetime(2024, 5, 20).date(), datetime(2024, 5, 26).date()),
        13: (datetime(2024, 5, 27).date(), datetime(2024, 6, 2).date()),
        14: (datetime(2024, 6, 3).date(), datetime(2024, 6, 9).date()),
        15: (datetime(2024, 6, 10).date(), datetime(2024, 6, 16).date()),
        16: (datetime(2024, 6, 17).date(), datetime(2024, 6, 23).date())
    }
    for week, (start_date, end_date) in week_mapping.items():
        if start_date <= due_date <= end_date:
            return week
    return None

# 모든 강의 크롤링
def crawl_all_courses(username, password, subject_ids):
    total_required_times = {}

    for subject_name, subject_id in subject_ids.items():
        print(f"\n\n\n\n크롤링 과목: {subject_name} ({subject_id})")
        html_soup = get_course_html(username, password, subject_id)
        remove_button_tags(html_soup)
        assignments_info = []
        for tr in html_soup.find_all('tr'):
            assignment_info = {}
            tds = tr.find_all('td')
            for i, td in enumerate(tds):
                text = td.get_text(strip=True)
                if td.has_attr('class') and 'text-left' in td['class'] and td.find('img'):
                    assignment_info['동영상 이름'] = text
                    fil_sik = tds[i + 1].get_text(strip=True)
                    nae_shik = tds[i + 2].get_text(strip=True)
                    assignment_info['필수 시청 시간'] = fil_sik
                    assignment_info['내가 시청한 시간'] = nae_shik
                    assignment_info['필요 시간'] = convert_seconds_to_mmss(calculate_required_time(fil_sik, nae_shik))
                elif td.has_attr('class') and 'text-center' in td['class'] and td.has_attr('rowspan'):
                    if is_integer(text) and int(text) != 0:
                        assignment_info['주차'] = text
                    else:
                        assignment_info['동영상 시청 여부'] = text
            if assignment_info:
                assignments_info.append(assignment_info)

        week_times = process_assignments(assignments_info)
        details = {'assignments': assignments_info, 'week_times': week_times}
        st.session_state['all_assignments'][subject_name] = details

        for week, time_str in week_times.items():
            time_seconds = convert_time_to_seconds(time_str)
            if week in st.session_state['total_required_times']:
                st.session_state['total_required_times'][week] += time_seconds
            else:
                st.session_state['total_required_times'][week] = time_seconds

# 현재 주차 가져오기
def get_current_week():
    today = datetime.now().date()
    week_mapping = {
        1: (datetime(2024, 3, 4).date(), datetime(2024, 3, 10).date()),
        2: (datetime(2024, 3, 11).date(), datetime(2024, 3, 17).date()),
        3: (datetime(2024, 3, 18).date(), datetime(2024, 3, 24).date()),
        4: (datetime(2024, 3, 25).date(), datetime(2024, 3, 31).date()),
        5: (datetime(2024, 4, 1).date(), datetime(2024, 4, 7).date()),
        6: (datetime(2024, 4, 8).date(), datetime(2024, 4, 14).date()),
        7: (datetime(2024, 4, 15).date(), datetime(2024, 4, 21).date()),
        8: (datetime(2024, 4, 22).date(), datetime(2024, 4, 28).date()),
        9: (datetime(2024, 4, 29).date(), datetime(2024, 5, 5).date()),
        10: (datetime(2024, 5, 6).date(), datetime(2024, 5, 12).date()),
        11: (datetime(2024, 5, 13).date(), datetime(2024, 5, 19).date()),
        12: (datetime(2024, 5, 20).date(), datetime(2024, 5, 26).date()),
        13: (datetime(2024, 5, 27).date(), datetime(2024, 6, 2).date()),
        14: (datetime(2024, 6, 3).date(), datetime(2024, 6, 9).date()),
        15: (datetime(2024, 6, 10).date(), datetime(2024, 6, 16).date()),
        16: (datetime(2024, 6, 17).date(), datetime(2024, 6, 23).date())
    }
    for week, (start_date, end_date) in week_mapping.items():
        if start_date <= today <= end_date:
            return week
    return None

# 정수만 출력하기 위한 함수
def format_timedelta(td):
    total_seconds = int(td.total_seconds())
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}시 {minutes}분 {seconds}초"

# 주기적인 작업을 위한 스케줄러 설정
def schedule_jobs():
    schedule.every().day.at("03:00").do(lambda: my_job(get_my_courses_dict(), st.session_state['username'], st.session_state['password']))
    schedule.every().day.at("12:00").do(lambda: my_job(get_my_courses_dict(), st.session_state['username'], st.session_state['password']))
    schedule.every().day.at("19:00").do(lambda: my_job(get_my_courses_dict(), st.session_state['username'], st.session_state['password']))
    schedule.every().day.at("00:00").do(lambda: my_job(get_my_courses_dict(), st.session_state['username'], st.session_state['password']))

    while True:
        schedule.run_pending()
        time.sleep(1)

def main():
    # 스케줄러 시작
    scheduler_thread = threading.Thread(target=schedule_jobs, daemon=True)
    scheduler_thread.start()

    st.set_page_config(layout="wide")  # 페이지 레이아웃을 wide로 설정
    init_session_state()
    st.markdown(
        """
        <style>
        .reportview-container {
            background: #E0F2F7;
        }
        </style>
        """,
        unsafe_allow_html=True
    )

    if not st.session_state['logged_in']:
        st.title("로그인")
        st.session_state['username'] = st.text_input("아이디", key="username_input")
        st.session_state['password'] = st.text_input("비밀번호", type="password", key="password_input")
        if st.button("로그인"):
            st.session_state['logged_in'] = True
            st.experimental_rerun()
    else:
        st.sidebar.title("메뉴")
        menu_options = ["대기화면", "캘린더", "공지사항", "내 강의목록", "학과별 과목 리스트", "과목검색", "웹강 시간계산", "과제 시간", "나의 일정"]

        selected_menu = st.sidebar.selectbox("메뉴를 선택하세요.", menu_options)

        if selected_menu == "대기화면":
            st.title("대기화면")
            current_week = get_current_week()
            if current_week is not None:
                st.markdown(f"### 현재 주차: {current_week}주차")

                if st.session_state['total_required_times']:
                    remaining_time = convert_seconds_to_mmss(
                        st.session_state['total_required_times'].get(str(current_week), 0))
                else:
                    remaining_time = "00:00"
                st.markdown(f"#### 남은 웹강 시간: {remaining_time}")

                remaining_assignments = []
                for course_name, details in st.session_state['all_assignments'].items():
                    if isinstance(details, dict) and 'assignments' in details:
                        for assignment in details['assignments']:
                            assignment_week = get_week_for_due_date(assignment['due_date'])
                            if assignment_week == current_week:
                                if course_name not in st.session_state['completed_assignments'] or assignment['name'] not in st.session_state['completed_assignments'][course_name]:
                                    remaining_assignments.append(assignment)

                st.markdown("#### 남은 과제:")
                if remaining_assignments:
                    for assignment in remaining_assignments:
                        st.markdown(f"- {assignment['name']} (Due: {assignment['due_date']})")
                else:
                    st.write("남은 과제가 없습니다.")
            else:
                st.write("현재 주차 정보를 가져올 수 없습니다.")

            st.write("---")
            cols = st.columns(2)
            menu_index = 0
            for menu in menu_options:
                if menu_index % 2 == 0:
                    cols = st.columns(2)
                if st.button(menu):
                    st.session_state['selected_menu'] = menu
                    st.experimental_rerun()
                cols[menu_index % 2].write(menu)
                menu_index += 1

        elif selected_menu == "공지사항":
            st.title("공지사항")

        elif selected_menu == "캘린더":
            st.title("캘린더")
            for course_name, calendar_id in st.session_state['calendar_ids'].items():
                with st.expander(f"{course_name} 캘린더"):
                    components.html(
                        f'<iframe src="https://calendar.google.com/calendar/embed?src={calendar_id}&ctz=Asia/Seoul" style="border: 0" width="800" height="600" frameborder="0" scrolling="no"></iframe>',
                        height=600,
                    )

        elif selected_menu == "내 강의목록":
            st.title("내 강의목록")
            col1, col2 = st.columns([9, 1])
            with col1:
                st.header("내 강의목록")
            with col2:
                if st.button("업데이트"):
                    subject_ids = get_my_courses_dict()
                    my_job(subject_ids, st.session_state['username'], st.session_state['password'])
                    update_calendar()
            for course_name, course_id in st.session_state['my_courses'].items():
                col1, col2, col3 = st.columns([8, 1, 1])
                with col1:
                    st.write(f"{course_name}")
                with col2:
                    if st.button("과제 보기", key=f"show_assignments_{course_name}"):
                        st.session_state['current_course'] = course_name
                        st.session_state['current_assignments'] = crawl_assignments_for_course(course_id)
                        st.experimental_rerun()
                with col3:
                    if st.button("삭제", key=f"delete_course_{course_name}"):
                        remove_from_my_courses(course_name)

            if 'current_assignments' in st.session_state and 'current_course' in st.session_state:
                st.header(f"{st.session_state['current_course']} 과제 목록")
                for assignment in st.session_state['current_assignments']:
                    unique_key = f"complete_{st.session_state['current_course']}_{assignment['name']}_{assignment['due_date']}"
                    col1, col2 = st.columns([8, 2])
                    with col1:
                        if (st.session_state['current_course'] in st.session_state['completed_assignments'] and
                            assignment['name'] in st.session_state['completed_assignments'][st.session_state['current_course']]):
                            st.markdown(f"~~{assignment['name']} - {assignment['due_date']}~~")
                        else:
                            st.write(f"{assignment['name']} - {assignment['due_date']}")
                    with col2:
                        if st.button("완료", key=unique_key):
                            mark_assignment_completed(st.session_state['current_course'], assignment['name'])
                            st.success(f"{assignment['name']} 완료")

        elif selected_menu == "학과별 과목 리스트":
            st.title("학과별 과목 리스트")
            departments = get_departments_from_file('course_info.txt')
            department = st.selectbox("학과를 선택하세요.", departments)
            st.header(f"{department}")
            assignments = parse_assignments_from_file('course_info.txt')
            if department in assignments:
                for course_name, course_id in assignments[department].items():
                    if st.button(course_name):
                        add_to_my_courses(course_name, course_id)
                        st.success(f"{course_name}가 내 강의목록에 추가되었습니다.")

        elif selected_menu == "과목검색":
            st.title("과목검색")
            search_query = st.text_input("과목명을 입력하세요:")
            if search_query:
                assignments = parse_assignments_from_file('course_info.txt')
                search_results = search_courses(assignments, search_query)
                st.write("검색 결과:")
                for course_name, course_id in search_results.items():
                    if st.button(course_name):
                        add_to_my_courses(course_name, course_id)
                        st.success(f"{course_name}가 내 강의목록에 추가되었습니다.")

        elif selected_menu == "웹강 시간계산":
            st.title("웹강 시간계산")
            if st.button("시간 계산 시작"):
                subject_ids = get_my_courses_dict()
                crawl_all_courses(st.session_state['username'], st.session_state['password'], subject_ids)

            sorted_total_required_times = dict(
                sorted(st.session_state['total_required_times'].items(), key=lambda item: int(item[0])))
            for subject_name, details in st.session_state['all_assignments'].items():
                with st.expander(subject_name):
                    current_week = None
                    if isinstance(details, dict) and 'assignments' in details:
                        for assignment in details['assignments']:
                            if '주차' in assignment:
                                if assignment['주차'] != current_week:
                                    if current_week is not None:
                                        st.markdown(f"**{current_week}주차의 총 필요시간: {details['week_times'][current_week]}**")
                                        st.markdown("---")
                                    current_week = assignment['주차']
                                st.markdown(f"**{assignment['주차']}주차**")
                            st.table(pd.DataFrame([{
                                '동영상 이름': assignment['동영상 이름'],
                                '필수 시청 시간': assignment['필수 시청 시간'],
                                '내가 시청한 시간': assignment['내가 시청한 시간'],
                                '필요 시간': assignment['필요 시간']
                            }]))
                        if current_week is not None:
                            st.markdown(f"**{current_week}주차의 총 필요시간: {details['week_times'][current_week]}**")

            for week, total_time in sorted_total_required_times.items():
                st.write(f"**{week}주차의 모든 과목의 총 필요시간: {convert_seconds_to_mmss(total_time)}**")

        elif selected_menu == "과제 시간":
            st.title("과제 시간")
            selected_course = st.selectbox("강의를 선택하세요.", st.session_state['my_courses'].keys())
            if selected_course:
                sub_menu = st.selectbox("메뉴를 선택하세요.", ["타이머", "직접 설정"])
                if sub_menu == "타이머":
                    st.header(f"{selected_course} 타이머")
                    if selected_course not in st.session_state['timer_data']:
                        st.session_state['timer_data'][selected_course] = []

                    if "timer_start" not in st.session_state:
                        st.session_state["timer_start"] = None
                    if "paused_time" not in st.session_state:
                        st.session_state["paused_time"] = None

                    if st.button("타이머 시작"):
                        if st.session_state["paused_time"]:
                            st.session_state["timer_start"] += datetime.now() - st.session_state["paused_time"]
                            st.session_state["paused_time"] = None
                        else:
                            st.session_state["timer_start"] = datetime.now()

                    if st.button("일시정지"):
                        if st.session_state["timer_start"]:
                            st.session_state["paused_time"] = datetime.now()

                    if st.button("재개"):
                        if st.session_state["paused_time"]:
                            st.session_state["timer_start"] += datetime.now() - st.session_state["paused_time"]
                            st.session_state["paused_time"] = None

                    if st.button("타이머 중지") and st.session_state["timer_start"]:
                        if st.session_state["paused_time"]:
                            elapsed_time = st.session_state["paused_time"] - st.session_state["timer_start"]
                        else:
                            elapsed_time = datetime.now() - st.session_state["timer_start"]
                        st.session_state['timer_data'][selected_course].append(elapsed_time)
                        st.session_state["timer_start"] = None
                        st.session_state["paused_time"] = None

                    if st.button("저장"):
                        st.write("기록된 시간:")
                        for idx, record in enumerate(st.session_state['timer_data'][selected_course]):
                            formatted_time = format_timedelta(record)
                            st.write(f"{idx + 1}: {formatted_time}")

                        if st.session_state['timer_data'][selected_course]:
                            avg_time = sum(st.session_state['timer_data'][selected_course], timedelta()) / len(st.session_state['timer_data'][selected_course])
                            st.markdown(f"### 평균 {format_timedelta(avg_time)} 만큼 걸립니다.")

                elif sub_menu == "직접 설정":
                    st.header(f"{selected_course} 직접 설정")
                    if selected_course not in st.session_state['manual_time_data']:
                        st.session_state['manual_time_data'][selected_course] = []

                    days = st.number_input("일", min_value=0, value=0, key="days_input")
                    hours = st.number_input("시간", min_value=0, value=0, key="hours_input")
                    minutes = st.number_input("분", min_value=0, value=0, key="minutes_input")

                    if st.button("시간 저장"):
                        total_time = timedelta(days=days, hours=hours, minutes=minutes)
                        st.session_state['manual_time_data'][selected_course].append(total_time)

                    st.write("저장된 시간:")
                    for idx, record in enumerate(st.session_state['manual_time_data'][selected_course]):
                        formatted_time = format_timedelta(record)
                        st.write(f"{idx + 1}: {formatted_time}")

                    if st.session_state['manual_time_data'][selected_course]:
                        avg_time = sum(st.session_state['manual_time_data'][selected_course], timedelta()) / len(st.session_state['manual_time_data'][selected_course])
                        st.markdown(f"### 평균 {format_timedelta(avg_time)} 만큼 걸립니다.")

        elif selected_menu == "나의 일정":
            st.title("나의 일정")
            calendar_id = st.session_state['calendar_ids'].get("나의 일정")
            if not calendar_id:
                service = google_calendar_service()
                if service:
                    calendar_id = create_subject_calendar(service, "나의 일정")
                    st.session_state['calendar_ids']["나의 일정"] = calendar_id

            event_name = st.text_input("일정 이름")
            start_year = st.number_input("시작 년도", min_value=2024, max_value=2100, value=2024)
            start_month = st.number_input("시작 월", min_value=1, max_value=12, value=1)
            start_day = st.number_input("시작 일", min_value=1, max_value=31, value=1)
            start_hour = st.number_input("시작 시간 (시)", min_value=0, max_value=23)
            start_minute = st.number_input("시작 시간 (분)", min_value=0, max_value=59)
            end_hour = st.number_input("종료 시간 (시)", min_value=0, max_value=23)
            end_minute = st.number_input("종료 시간 (분)", min_value=0, max_value=59)

            if st.button("일정 등록"):
                if event_name and calendar_id:
                    start_time = datetime(start_year, start_month, start_day, start_hour, start_minute)
                    end_time = datetime(start_year, start_month, start_day, end_hour, end_minute)
                    add_event_to_calendar(service, calendar_id, event_name, start_time, end_time)
                    st.success("일정이 등록되었습니다.")

            components.html(
                f'<iframe src="https://calendar.google.com/calendar/embed?src={calendar_id}&ctz=Asia/Seoul" style="border: 0" width="800" height="600" frameborder="0" scrolling="no"></iframe>',
                height=600,
            )

if __name__ == "__main__":
    main()
