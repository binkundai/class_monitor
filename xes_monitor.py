import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
import requests

# ================= 1. 核心配置区 =================

TARGET_TEACHER_NAMES = ["张晓婷"]
TARGET_TEACHER_EMPNOS = {"040096"}

PAGE_SIZE = 20       # 学而思后端限制为 1~20 的整数
MAX_PAGES = 40       # 单讲最大翻页保护

# 服务端预过滤：按张晓婷工号(040096) + S班筛选，每讲压缩为 1 页
FILTER_ITEM = {
    "adjustClassTimes": [],
    "adjustTeachers": [
        {
            "teacherEmpNo": "040096",
            "teacherType": 0,
        }
    ],
    "venues": [],
    "classModelLevelId": "",
    "classCapacityLabels": [],
    "classTimes": [],
    "classConditionDiffs": [
        {
            "classModelId": "1460446113373401090",
            "classModelLevelId": [],
        }
    ],
    "transferTeachers": [],
}

# 仅监控寒假(7讲) + 春季(15讲)
COURSES = [
    {
        "course_name": "二年级寒假S",
        "classId": "db0211c77eda466cbbe1e7882f4e35b4",
        "registerId": "258363eb66e44673a7dfad6b3c8dd8fe",
        "classState": 13,
    },
    {
        "course_name": "二年级春季S",
        "classId": "0428bc3dd7474cb59c32b2d83e0b1f3f",
        "registerId": "c2712a64ab6f4f5c96f90f612ebe77f5",
        "classState": 13,
    },
]

LESSON_LIST_URL = "https://mini.speiyou.com/backstage/mini/change/v1/adjust/lesson/list"
TARGET_LIST_URL = "https://mini.speiyou.com/backstage/mini/change/v1/adjust/course/targetList"

AUTH_ERR_KEYWORDS = ("登录", "token", "Token", "失效", "认证", "权限", "鉴权", "过期", "签名")

# 从环境变量 / GitHub Secrets 读取敏感凭证
XES_AUTH = os.environ.get("XES_AUTH", "").strip()
XES_IDENTITY_RAW = os.environ.get("XES_IDENTITY_JSON", "").strip()
TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "").strip()

BASE_HEADERS = {
    "Host": "mini.speiyou.com",
    "Connection": "keep-alive",
    "authorization": XES_AUTH,
    "area": "021",
    "cityCode": "021",
    "local_city": "021",
    "area_code": "021",
    "client_type": "6",
    "app_id": "wxbe6637760b9554c8",
    "selectedGradeId": "7",
    "xweb_xhr": "1",
    "v": "4.2.19",
    "version": "4.2.19",
    "Content-Type": "application/json",
    "algorithm": "HmacSHA1",
    "accept-language": "zh-CN",
    "X-Ca-platform": "mini",
    "Accept": "*/*",
    "Sec-Fetch-Site": "cross-site",
    "Sec-Fetch-Mode": "cors",
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36 "
        "MicroMessenger/7.0.20.1781(0x6700143B) NetType/WIFI "
        "MiniProgramEnv/Mac MacWechat/3.8.7(0x13080712) UnifiedPCMacWechat(0xf2642163) XWEB/26380"
    ),
}

# ================= 2. 通用工具函数 =================

session = requests.Session()


def init_session():
    if not XES_AUTH:
        log("错误：环境变量 XES_AUTH 为空，请在 GitHub Secrets 中配置")
        sys.exit(1)

    headers = dict(BASE_HEADERS)
    if XES_IDENTITY_RAW:
        try:
            identity = json.loads(XES_IDENTITY_RAW)
            headers.update({str(k): str(v) for k, v in identity.items()})
        except Exception as e:
            log(f"错误：XES_IDENTITY_JSON 解析失败: {e}")
            sys.exit(1)
    else:
        log("警告：未配置 XES_IDENTITY_JSON，可能触发鉴权或参数缺失")

    session.headers.update(headers)


def now_beijing() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str):
    print(f"[{now_beijing()}] {msg}", flush=True)


def notify_mac(title: str, body: str):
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


def handle_fatal_error(fatal_err: str):
    alert = f"⚠️ 学而思监控鉴权异常（请更新 XES_AUTH）\n{fatal_err}"
    notify_mac("学而思监控鉴权异常", fatal_err)
    send_telegram(alert)
    sys.exit(1)


# ================= 3. 筛选与扫描逻辑 =================

def is_target_s_class(class_name: str) -> bool:
    """严格匹配 S 班，排除 S预备 等其他班型"""
    name = (class_name or "").strip()
    if not name or "预备" in name:
        return False
    return bool(re.search(r"S(?:$|班|\s|（|\()", name))


def match_target_teacher(teachers: list) -> str:
    matched = []
    for t in teachers or []:
        t_name = str(t.get("teacherName") or "")
        t_emp = str(t.get("teacherEmpNo") or "")
        if t_emp in TARGET_TEACHER_EMPNOS or any(k in t_name for k in TARGET_TEACHER_NAMES):
            matched.append(t_name or t_emp)
    return "/".join(matched)


def fetch_adjustable_lessons(course: dict):
    c_name = course["course_name"]
    payload = {
        "classId": course["classId"],
        "registerId": course["registerId"],
    }
    try:
        resp = session.post(LESSON_LIST_URL, json=payload, timeout=20)
        if resp.status_code in (401, 403):
            return [], f"{c_name}拉取讲次失败: HTTP {resp.status_code} Token可能已失效"
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        log(f"[{c_name}] 拉取讲次列表异常: {e}")
        return [], None

    if data.get("error_code") != 0:
        msg = data.get("error_msg") or data.get("msg") or str(data)
        log(f"[{c_name}] 拉取讲次接口异常: {msg}")
        if any(k in msg for k in AUTH_ERR_KEYWORDS):
            return [], f"{c_name}: {msg}"
        return [], None

    lessons = (data.get("data") or {}).get("lessons") or []
    adjustable = [
        (f"L{ls.get('lessonNum', '?')}", ls["lessonId"], ls.get("lessonName", ""))
        for ls in lessons
        if ls.get("canAdjust") == 1 and ls.get("lessonId")
    ]
    log(f"[{c_name}] 获取到 {len(adjustable)}/{len(lessons)} 讲可调课次")
    return adjustable, None


def check_lesson(task_name: str, course: dict, lesson_id: str):
    hits = []
    seen_items = set()
    pages_fetched = 0
    total_count = 0

    for page in range(1, MAX_PAGES + 1):
        payload = {
            "classId": course["classId"],
            "classState": course["classState"],
            "filterItem": FILTER_ITEM,  # <-- 这里从 {} 改成了 FILTER_ITEM
            "lessonId": lesson_id,
            "registerId": course["registerId"],
            "originalClassState": course["classState"],
            "page": page,
            "pageSize": PAGE_SIZE,
        }
        try:
            resp = session.post(TARGET_LIST_URL, json=payload, timeout=20)
            if resp.status_code in (401, 403):
                return hits, f"{task_name}: HTTP {resp.status_code} Token可能已失效"
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            log(f"[{task_name}] 第 {page} 页请求异常: {e}")
            break

        if data.get("error_code") != 0:
            msg = data.get("error_msg") or data.get("msg") or str(data)
            log(f"[{task_name}] 接口异常: {msg}")
            if any(k in msg for k in AUTH_ERR_KEYWORDS):
                return hits, f"{task_name}: {msg}"
            break

        pages_fetched = page
        res_data = data.get("data") or {}
        total_count = res_data.get("total") or total_count
        actual_page_size = res_data.get("pageSize") or PAGE_SIZE
        target_list = res_data.get("targetList") or []

        if not target_list:
            break

        new_item_count = 0
        for item in target_list:
            item_key = f"{item.get('classId', '')}|{item.get('lessonId', '')}"
            if item_key in seen_items:
                continue
            seen_items.add(item_key)
            new_item_count += 1

            # 1) 过滤老师
            t_str = match_target_teacher(item.get("teachers"))
            if not t_str:
                continue

            # 2) 过滤 S 班（不含 S预备）
            class_name = item.get("className") or ""
            if not is_target_s_class(class_name):
                continue

            time_str = item.get("lessonTimeDisplay") or "时间未知"
            venue = item.get("venue") or "教室未知"
            cat = item.get("categoryName") or ""
            orig_tag = "[本班]" if item.get("isOriginal") == 1 else ""
            hits.append(f"• {t_str}{orig_tag} | {class_name}\n  {time_str} | {venue} ({cat})")

        if page * actual_page_size >= total_count or len(target_list) < actual_page_size:
            break
        if page > 1 and new_item_count == 0:
            break

        time.sleep(random.uniform(0.15, 0.3))

    log(f"[{task_name}] 完成（扫 {pages_fetched} 页，共 {len(seen_items)}/{total_count} 条，命中 {len(hits)} 条）")
    return hits, None


def main():
    init_session()
    all_hit_blocks = []
    total_lessons_scanned = 0

    for course in COURSES:
        c_name = course["course_name"]
        lessons, fatal_err = fetch_adjustable_lessons(course)
        if fatal_err:
            handle_fatal_error(fatal_err)

        for lesson_label, lesson_id, lesson_name in lessons:
            total_lessons_scanned += 1
            task_name = f"{c_name}-{lesson_label}"
            hits, fatal_err = check_lesson(task_name, course, lesson_id)
            if fatal_err:
                handle_fatal_error(fatal_err)

            if hits:
                title = f"【{task_name} {lesson_name}】".strip()
                all_hit_blocks.append(f"{title}\n" + "\n".join(hits))

            time.sleep(random.uniform(0.3, 0.6))

    if all_hit_blocks:
        msg = (
            f"🎉 学而思发现张晓婷(S班)可调名额！\n"
            f"时间：{now_beijing()}\n\n"
            + "\n\n".join(all_hit_blocks)
        )
        log(">>> 本轮汇总命中:\n" + msg)
        notify_mac("学而思发现张晓婷(S班)空位！", all_hit_blocks[0])
        send_telegram(msg)
    else:
        log(f"本轮 {total_lessons_scanned} 讲扫描完毕，暂无张晓婷(S班)可调名额。")


if __name__ == "__main__":
    main()
