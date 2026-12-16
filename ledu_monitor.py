import os
import random
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
import requests

# ================= 1. 核心配置区 =================

TARGET_TEACHERS = ["杨传芬"]
CLASS_KEYWORDS = ["S3A"]
TIME_KEYWORDS = []  # 偏好时段过滤，例如 ["S1", "S2", "周五"]，留空表示不限

MAX_PAGES = 10  # 单讲最大翻页数，防止异常死循环

# 秋季班（剩3讲）+ 冬季班（7讲）+ 春季班（17讲），共 27 讲
COURSES = [
    {
        "course_name": "秋季班(S3A)",
        "classId": "e754e4cdb2b5455bb3b7088c99aac5ce",
        "registerId": "cf65b3c832e74e18a7fdf6df0f8cff7e",
        "lessons": [
            #("L15", "1eb77c21668245a891156cd1eff9c279"),  # 12月18/19日
            ("L16", "1b414080a5a1454e845c94857296aa9f"),  # 12月25日
            ("L17", "4ce832502a4144d9b6b93d2aa11daa05"),  # 1月4日
        ],
    },
    {
        "course_name": "冬季班(S3A)",
        "classId": "8f4a8eb75a62468980685b485e1550bc",
        "registerId": "63ff5fc91f0f4967bdadb95f65fc937f",
        "lessons": [
            ("L1", "f1d324be36e24a7aa75f5e336471ee28"),
            ("L2", "81867be28bdf4b8fb0184796928c5eba"),
            ("L3", "1befb04071a84c3cb64e0f9d67d25a60"),
            ("L4", "634d7a78b9424426bd0530c2a9063128"),
            ("L5", "eeaadf296167423fbbe6039c40dc6412"),
            ("L6", "1bc762ca283047fdafcdeef4f8c41257"),
            ("L7", "cd399500e9c0457c8b60e150a74483a5"),
        ],
    },
    {
        "course_name": "春季班(S3A)",
        "classId": "b63bec637f2046ab90cb3d205ff3b44c",
        "registerId": "f8aa19343a3543d88b5e8b225c1d2be2",
        "lessons": [
            ("L1", "acf0944cafbb4daeb6d31df93c06fc06"),
            ("L2", "e8a47df4aa204bae82dd789776f1a312"),
            ("L3", "12755552b91d453580ea440f98d76f45"),
            ("L4", "f8051842cbb94dc7a944098c647e7d13"),
            ("L5", "10469995325c44cc826abe0d80d3567e"),
            ("L6", "82c3b033db324fa8a17a82e2d865b110"),
            ("L7", "0f29718c14834e85b2a00150294f3d9c"),
            ("L8", "60df6e6ac9864200ad0f96e9ee453697"),
            ("L9", "e5cb2f256528447d9b9fb81fab099eac"),
            ("L10", "35e14a3e33fe40e3914c1a3f8d7595ab"),
            ("L11", "de9cbe785ce04beda4880fc4d8be3ee2"),
            ("L12", "c34d5a5320b54934b7cea38b9b153851"),
            ("L13", "e7f936799f374f41bd55e91b1e970f86"),
            ("L14", "445783f571d447e595d671092b645c50"),
            ("L15", "7601a2bd69ff4654a5f5d075fbc23a5d"),
            ("L16", "792e29d4fd17474daed1dff5d4606ca2"),
            ("L17", "e32073bde59b442dbc8527caa17cf5f3"),
        ],
    },
]

URL = "https://app.ledupeiyou.com/backstage/xes/change/v2/adjust/course/targetList"

# 从环境变量 / GitHub Secrets 读取敏感凭证
RAW_AUTH = os.environ.get("LEDU_AUTH", "").strip()
TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "").strip()

AUTH_HEADER = RAW_AUTH if RAW_AUTH.startswith("Bearer ") else f"Bearer {RAW_AUTH}"

HEADERS = {
    "Host": "app.ledupeiyou.com",
    "session_id": "0",
    "enc-flag": "0",
    "uid": "2952735",
    "nationalTabSelectCity": "0311",
    "client_type": "1",
    "ansid": "10B181A1CBB84ACA938F60ED8C24490D",
    "Accept": "*/*",
    "local_city": "021",
    "client-traceid": "8C83C439F5974E8799A5F0BD88F3CA48",
    "Accept-Encoding": "gzip, deflate",
    "User-Agent": "SaasApp-Release/20261030170625 CFNetwork/3896.200.61 Darwin/27.2.0",
    "stu_id": "d4274dcd41e8476ca6524a7b9d3de7a7",
    "distinct_id": "5TAKPAQr8kz+uknI/cly4+W1ThFz4A53h1fI7pWA9H0K3dybcObSp/HRPNfjU9V3",
    "dn": "esyUFr20MX7K/ihInz637Q==",
    "accessid": "a32445edf4dd4d74bb468848b730c349",
    "area": "021",
    "seq_id": "857",
    "source_ua": "Mozilla/5.0 (iPhone; CPU OS 27_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)  Mobile/15E148  talSensor=true talTrackVersion=1.0",
    "algorithm": "HmacSHA1",
    "Accept-Language": "zh-CN",
    "ui": "xjNQfhc4zu3jbygjj7EItSCr+GQLr9U0GVK7ipnKZ0bQSt0VvauDiDkVt3S2ArdV",
    "client_id": "522104",
    "sign": "d61b4969dab985f20c34964effb37e0d01c26304",
    "Authorization": AUTH_HEADER,
    "Content-Type": "application/json",
    "homeSelectCity": "021",
    "gradeId": "2",
    "dv": "5TAKPAQr8kz+uknI/cly4+W1ThFz4A53h1fI7pWA9H0K3dybcObSp/HRPNfjU9V3",
    "tabStrategy": "1",
    "v": "7.77.80",
    "onlyv": "dfbA/bF5FMxuXz+Oo5xqVA==",
    "page_id": "XesAppCCMyCourseController",
    "selectedGradeId": "2",
    "timestamp": "1797172506178",
}

# ================= 2. 工具与核心逻辑 =================

session = requests.Session()
session.headers.update(HEADERS)


def now_beijing() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str):
    print(f"[{now_beijing()}] {msg}", flush=True)


def notify_mac(title: str, body: str):
    """仅在 macOS 本地调试时触发桌面通知，GitHub Actions Linux 环境自动跳过"""
    if sys.platform != "darwin":
        return
    try:
        safe_title = title.replace('"', '\\"')
        safe_body = body.replace('"', '\\"').replace("\n", " ")[:180]
        subprocess.run(
            ["osascript", "-e", f'display notification "{safe_body}" with title "{safe_title}" sound name "Glass"'],
            check=False,
        )
    except Exception:
        pass


def send_telegram(text: str):
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        log("未配置 TG_BOT_TOKEN 或 TG_CHAT_ID，跳过 Telegram 推送")
        return
    api = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    for i in range(0, len(text), 3800):
        chunk = text[i : i + 3800]
        try:
            resp = requests.post(
                api,
                json={"chat_id": TG_CHAT_ID, "text": chunk, "disable_web_page_preview": True},
                timeout=15,
            )
            if resp.status_code != 200:
                log(f"Telegram 推送失败: {resp.status_code} {resp.text}")
            else:
                log("Telegram 推送成功")
        except Exception as e:
            log(f"Telegram 推送异常: {e}")


def build_payload(class_id: str, register_id: str, lesson_id: str, page: int) -> dict:
    return {
        "classId": class_id,
        "registerId": register_id,
        "classState": 11,
        "reqClassState": 11,
        "requestClassState": 11,
        "oldClassState": 11,
        "originClassState": 11,
        "originalClassState": 11,
        "oriClassState": 11,
        "sourceClassState": 11,
        "srcClassState": 11,
        "currClassState": 11,
        "lessonId": lesson_id,
        "oldLessonId": lesson_id,
        "originLessonId": lesson_id,
        "sourceLessonId": lesson_id,
        "curriculumId": lesson_id,
        "oldCurriculumId": lesson_id,
        "originCurriculumId": lesson_id,
        "courseId": lesson_id,
        "page": page,
        "pageNum": page,
        "pageNo": page,
        "pageIndex": page,
        "pageSize": 20,
    }


def extract_class_name(detail: dict) -> str:
    for field in ("className", "title", "classModelLevelName", "levelName"):
        if detail.get(field):
            return str(detail[field])
    for lesson in detail.get("lessonList") or []:
        for field in ("className", "title", "classModelLevelName", "levelName"):
            if lesson.get(field):
                return str(lesson[field])
    return ""


def check_lesson(task_name: str, class_id: str, register_id: str, lesson_id: str):
    hits = []
    seen_teachers = set()
    seen_slots = set()
    pages_fetched = 0

    for page in range(1, MAX_PAGES + 1):
        try:
            resp = session.post(
                URL,
                json=build_payload(class_id, register_id, lesson_id, page),
                timeout=20,
            )
            if resp.status_code in (401, 403):
                return hits, f"{task_name}: HTTP {resp.status_code} Token可能已失效"
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            log(f"[{task_name}] 第 {page} 页请求异常: {e}")
            break

        error_code = data.get("error_code")
        if error_code != 0:
            msg = data.get("error_msg") or data.get("msg") or str(data)
            log(f"[{task_name}] 接口异常 ({error_code}): {msg}")
            if any(k in msg for k in ("登录", "token", "Token", "失效", "认证", "权限", "鉴权", "过期")):
                return hits, f"{task_name}: ({error_code}) {msg}"
            break

        pages_fetched = page
        res_data = data.get("data") or {}

        candidates = []
        if page == 1:
            same = res_data.get("sameTeacherLessonList")
            if isinstance(same, dict) and same.get("teacher"):
                candidates.append(same)
        diff = res_data.get("differentTeacherLessonList") or []
        candidates.extend(diff)

        new_teacher_count = 0
        for item in candidates:
            teacher = item.get("teacher") or {}
            t_key = teacher.get("teacherEmpNo") or teacher.get("teacherName") or ""
            if t_key and t_key not in seen_teachers:
                seen_teachers.add(t_key)
                new_teacher_count += 1

            teacher_name = teacher.get("teacherName", "")
            if teacher_name not in TARGET_TEACHERS:
                continue

            for detail in item.get("details") or []:
                remain = detail.get("remainPersons", 0)
                display_time = detail.get("lessonDisplayTime", "")
                class_name = extract_class_name(detail)

                if remain <= 0:
                    continue
                if CLASS_KEYWORDS and class_name:
                    if not any(k.lower() in class_name.lower() for k in CLASS_KEYWORDS):
                        continue
                if TIME_KEYWORDS and not any(k in display_time for k in TIME_KEYWORDS):
                    continue

                slot_key = f"{teacher_name}|{class_name}|{display_time}"
                if slot_key not in seen_slots:
                    seen_slots.add(slot_key)
                    cls_tag = f"[{class_name}]" if class_name else "[S3A]"
                    hits.append(f"• {teacher_name}{cls_tag} 余{remain} | {display_time}")

        if res_data.get("needMore") != 1:
            break

        if page > 1 and new_teacher_count == 0:
            log(f"[{task_name}] ⚠️ 第 {page} 页返回了重复老师，提前结束翻页")
            break

        time.sleep(random.uniform(0.3, 0.6))

    log(f"[{task_name}] 完成（扫描 {pages_fetched} 页，共 {len(seen_teachers)} 位老师，命中 {len(hits)} 条）")
    return hits, None


def main():
    if not RAW_AUTH:
        log("错误：环境变量 LEDU_AUTH 为空，请在 GitHub Secrets 中配置")
        sys.exit(1)

    all_hit_blocks = []

    for course in COURSES:
        c_name = course["course_name"]
        for lesson_label, lesson_id in course["lessons"]:
            task_name = f"{c_name}-{lesson_label}"
            hits, fatal_err = check_lesson(
                task_name, course["classId"], course["registerId"], lesson_id
            )
            if fatal_err:
                alert = f"⚠️ 乐读监控鉴权异常（请更新 LEDU_AUTH）\n{fatal_err}"
                notify_mac("乐读监控鉴权异常", fatal_err)
                send_telegram(alert)
                sys.exit(1)

            if hits:
                all_hit_blocks.append(f"【{task_name}】\n" + "\n".join(hits))

            time.sleep(random.uniform(0.5, 1.0))

    if all_hit_blocks:
        msg = (
            f"🎉 乐读发现目标老师空位！\n"
            f"时间：{now_beijing()}\n\n"
            + "\n\n".join(all_hit_blocks)
        )
        log(">>> 本轮汇总命中:\n" + msg)
        notify_mac("乐读发现杨传芬空位！", all_hit_blocks[0])
        send_telegram(msg)
    else:
        total = sum(len(c["lessons"]) for c in COURSES)
        log(f"本轮 {total} 讲扫描完毕，暂无杨传芬(S3A)空位。")


if __name__ == "__main__":
    main()
