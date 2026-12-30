import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import requests

from notify_state import NotifyState

# ================= 1. 核心配置区 =================

PAGE_SIZE = 20       # 学而思后端限制为 1~20 的整数
MAX_PAGES = 40       # 单讲最大翻页保护

LESSON_LIST_URL = "https://mini.speiyou.com/backstage/mini/change/v1/adjust/lesson/list"
TARGET_LIST_URL = "https://mini.speiyou.com/backstage/mini/change/v1/adjust/course/targetList"

AUTH_ERR_KEYWORDS = ("登录", "token", "Token", "失效", "认证", "权限", "鉴权", "过期", "签名")

TG_BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "").strip()

# 推送次数状态文件：同一空位最多推 4 次，消失后重现才重新计数（见 notify_state.py）
NOTIFY_STATE_FILE = os.environ.get("XES_NOTIFY_STATE_FILE", "").strip() or str(
    Path(__file__).resolve().with_name(".xes_notify_state.json")
)

BASE_HEADERS = {
    "Host": "mini.speiyou.com",
    "Connection": "keep-alive",
    "area": "021",
    "cityCode": "021",
    "local_city": "021",
    "area_code": "021",
    "client_type": "6",
    "app_id": "wxbe6637760b9554c8",
    "selectedGradeId": "7",  # 默认值，各账号可在 IDENTITY_JSON 中覆盖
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

# 多账号监控配置
ACCOUNTS = [
    {
        "account_name": "嘟嘟",
        "auth_env": "XES_AUTH",
        "identity_env": "XES_IDENTITY_JSON",
        "target_teacher_names": ["张晓婷"],
        "target_teacher_empnos": {"040096"},
        "courses": [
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
        ],
    },
    {
        "account_name": "啵啵",
        "auth_env": "XES_BOBO_AUTH",
        "identity_env": "XES_BOBO_IDENTITY_JSON",
        "target_teacher_names": ["吴寿旺", "王连爽", "王涵枭"],
        "target_teacher_empnos": {"348410", "042872", "055047"},
        "courses": [
            {
                "course_name": "三年级寒假S",
                "classId": "dbe0e2bcfae14911b2d9e2d9e44ea68a",
                "registerId": "78f60dd13523478d8ca02091f91089a3",
                "classState": 13,
            },
            {
                "course_name": "三年级春季S",
                "classId": "7b6ba97d76ce4dea8cfd2403f7d8e3ce",
                "registerId": "b8e3611a9c774d98af0cf382408c9462",
                "classState": 13,
            },
        ],
    },
]

# ================= 2. 通用工具函数 =================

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
    """返回 True=全部发送成功，False=发送失败，None=未配置 Telegram。"""
    if not TG_BOT_TOKEN or not TG_CHAT_ID:
        log("未配置 TG_BOT_TOKEN 或 TG_CHAT_ID，跳过 Telegram 推送")
        return None
    api = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
    ok = True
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
                ok = False
            else:
                log("Telegram 推送成功")
        except Exception as e:
            log(f"Telegram 推送异常: {e}")
            ok = False
    return ok


def build_session(account: dict):
    acc_name = account["account_name"]
    auth_env = account["auth_env"]
    id_env = account["identity_env"]

    auth_val = os.environ.get(auth_env, "").strip()
    if not auth_val:
        return None, f"环境变量 {auth_env} 为空，请在 GitHub Secrets 中配置"

    headers = dict(BASE_HEADERS)
    headers["authorization"] = auth_val

    id_raw = os.environ.get(id_env, "").strip()
    if id_raw:
        try:
            identity = json.loads(id_raw)
            headers.update({str(k): str(v) for k, v in identity.items()})
        except Exception as e:
            return None, f"环境变量 {id_env} JSON 解析失败: {e}"
    else:
        log(f"[{acc_name}] 警告：未配置 {id_env}，可能触发鉴权或参数缺失")

    sess = requests.Session()
    sess.headers.update(headers)
    return sess, None


def build_filter_item(empnos: set) -> dict:
    """按目标老师工号做服务端预过滤，班型留空交由本地正则精准把关"""
    return {
        "adjustClassTimes": [],
        "adjustTeachers": [
            {"teacherEmpNo": emp, "teacherType": 0}
            for emp in sorted(empnos)
        ],
        "venues": [],
        "classModelLevelId": "",
        "classCapacityLabels": [],
        "classTimes": [],
        "classConditionDiffs": [],
        "transferTeachers": [],
    }


# ================= 3. 筛选与扫描逻辑 =================

def is_target_s_class(class_name: str) -> bool:
    """严格匹配 S 班（含 3S 等），排除 S预备 / A+ 等其他班型"""
    name = (class_name or "").strip()
    if not name or "预备" in name:
        return False
    return bool(re.search(r"S(?:$|班|\s|（|\()", name))


def match_target_teacher(teachers: list, target_names: list, target_empnos: set) -> str:
    matched = []
    for t in teachers or []:
        t_name = str(t.get("teacherName") or "")
        t_emp = str(t.get("teacherEmpNo") or "")
        if t_emp in target_empnos or any(k in t_name for k in target_names):
            matched.append(t_name or t_emp)
    return "/".join(matched)


def fetch_adjustable_lessons(sess: requests.Session, acc_name: str, course: dict):
    """返回 (lessons, fatal_err, ok)。ok=False 表示本轮没拿到讲次列表，
    不能据此认定旧空位已消失。"""
    c_name = f"{acc_name}-{course['course_name']}"
    payload = {
        "classId": course["classId"],
        "registerId": course["registerId"],
    }
    try:
        resp = sess.post(LESSON_LIST_URL, json=payload, timeout=20)
        if resp.status_code in (401, 403):
            return [], f"{c_name}拉取讲次失败: HTTP {resp.status_code} Token可能已失效", False
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        log(f"[{c_name}] 拉取讲次列表异常: {e}")
        return [], None, False

    if data.get("error_code") != 0:
        msg = data.get("error_msg") or data.get("msg") or str(data)
        log(f"[{c_name}] 拉取讲次接口异常: {msg}")
        if any(k in msg for k in AUTH_ERR_KEYWORDS):
            return [], f"{c_name}: {msg}", False
        return [], None, False

    lessons = (data.get("data") or {}).get("lessons") or []
    adjustable = [
        (f"L{ls.get('lessonNum', '?')}", ls["lessonId"], ls.get("lessonName", ""))
        for ls in lessons
        if ls.get("canAdjust") == 1 and ls.get("lessonId")
    ]
    log(f"[{c_name}] 获取到 {len(adjustable)}/{len(lessons)} 讲可调课次")
    return adjustable, None, True


def check_lesson(
    sess: requests.Session,
    task_name: str,
    scope: str,
    course: dict,
    lesson_id: str,
    filter_item: dict,
    target_names: list,
    target_empnos: set,
):
    """返回 (hits, fatal_err, completed)。

    completed=True 表示本轮完整扫完了这一讲，未出现的旧空位可认定已消失。
    """
    hits = []
    seen_items = set()
    pages_fetched = 0
    total_count = 0
    completed = False

    for page in range(1, MAX_PAGES + 1):
        payload = {
            "classId": course["classId"],
            "classState": course["classState"],
            "filterItem": filter_item,
            "lessonId": lesson_id,
            "registerId": course["registerId"],
            "originalClassState": course["classState"],
            "page": page,
            "pageSize": PAGE_SIZE,
        }
        try:
            resp = sess.post(TARGET_LIST_URL, json=payload, timeout=20)
            if resp.status_code in (401, 403):
                return hits, f"{task_name}: HTTP {resp.status_code} Token可能已失效", False
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            log(f"[{task_name}] 第 {page} 页请求异常: {e}")
            break

        if data.get("error_code") != 0:
            msg = data.get("error_msg") or data.get("msg") or str(data)
            log(f"[{task_name}] 接口异常: {msg}")
            if any(k in msg for k in AUTH_ERR_KEYWORDS):
                return hits, f"{task_name}: {msg}", False
            break

        pages_fetched = page
        res_data = data.get("data") or {}
        total_count = res_data.get("total") or total_count
        actual_page_size = res_data.get("pageSize") or PAGE_SIZE
        target_list = res_data.get("targetList") or []

        if not target_list:
            completed = True
            break

        new_item_count = 0
        for item in target_list:
            item_key = f"{item.get('classId', '')}|{item.get('lessonId', '')}"
            if item_key in seen_items:
                continue
            seen_items.add(item_key)
            new_item_count += 1

            # 1) 过滤老师
            t_str = match_target_teacher(item.get("teachers"), target_names, target_empnos)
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
            hits.append(
                {
                    "key": f"{scope}:{item_key}",
                    "scope": scope,
                    "text": f"• {t_str}{orig_tag} | {class_name}\n  {time_str} | {venue} ({cat})",
                }
            )

        if page * actual_page_size >= total_count or len(target_list) < actual_page_size:
            completed = True
            break
        if page > 1 and new_item_count == 0:
            break

        time.sleep(random.uniform(0.15, 0.3))

    log(f"[{task_name}] 完成（扫 {pages_fetched} 页，共 {len(seen_items)}/{total_count} 条，命中 {len(hits)} 条）")
    return hits, None, completed


def run_account(account: dict, state: NotifyState) -> bool:
    """扫描单个账号，返回是否存在致命鉴权错误"""
    acc_name = account["account_name"]
    target_names = account["target_teacher_names"]
    target_empnos = account["target_teacher_empnos"]
    teachers_label = "/".join(target_names)

    sess, init_err = build_session(account)
    if init_err:
        log(f"[{acc_name}] 初始化失败: {init_err}")
        send_telegram(f"⚠️ 学而思监控配置异常【{acc_name}】\n{init_err}")
        return True

    filter_item = build_filter_item(target_empnos)
    groups = []  # (标题, hits)
    completed_scopes = set()
    current_keys = set()
    lessons_scanned = 0

    for course in account["courses"]:
        course_prefix = f"xes:{acc_name}:{course['classId']}:"
        lessons, fatal_err, fetch_ok = fetch_adjustable_lessons(sess, acc_name, course)
        if fatal_err:
            alert = f"⚠️ 学而思监控鉴权异常【{acc_name}】（请更新 {account['auth_env']}）\n{fatal_err}"
            notify_mac(f"学而思鉴权异常-{acc_name}", fatal_err)
            send_telegram(alert)
            return True
        if fetch_ok:
            # 已不可调课的讲次，其旧空位认定已消失，重置计数
            valid_scopes = {f"{course_prefix}{lesson_id}" for _l, lesson_id, _n in lessons}
            for _key, entry in state.prune_scopes_not_in(course_prefix, valid_scopes):
                log(f"讲次已不可调，重置推送计数: {entry['label'] or _key}")

        for lesson_label, lesson_id, lesson_name in lessons:
            lessons_scanned += 1
            task_name = f"{acc_name}-{course['course_name']}-{lesson_label}"
            scope = f"{course_prefix}{lesson_id}"
            hits, fatal_err, completed = check_lesson(
                sess,
                task_name,
                scope,
                course,
                lesson_id,
                filter_item,
                target_names,
                target_empnos,
            )
            if fatal_err:
                alert = f"⚠️ 学而思监控鉴权异常【{acc_name}】（请更新 {account['auth_env']}）\n{fatal_err}"
                notify_mac(f"学而思鉴权异常-{acc_name}", fatal_err)
                send_telegram(alert)
                return True

            if completed:
                completed_scopes.add(scope)
            current_keys.update(h["key"] for h in hits)
            if hits:
                title = f"【{course['course_name']}-{lesson_label} {lesson_name}】".strip()
                groups.append((title, hits))

            time.sleep(random.uniform(0.3, 0.6))

    # 完整扫描过却没出现的旧空位 = 已被占用，清除计数；
    # 日后再次出现（有人转走）会重新从第 1 次开始推送。
    for _key, entry in state.prune_disappeared(current_keys, completed_scopes):
        log(f"空位已消失（已被占用），重置推送计数: {entry['label'] or _key}")

    # 同一空位最多推 4 次，超限的本轮不再出现在推送里
    hit_blocks = []
    notified_hits = []
    suppressed_cnt = 0
    for title, hits in groups:
        to_notify, suppressed = state.filter_hits(hits)
        suppressed_cnt += len(suppressed)
        if to_notify:
            notified_hits.extend(to_notify)
            hit_blocks.append(title + "\n" + "\n".join(h["text"] for h in to_notify))
    if suppressed_cnt:
        log(
            f"【{acc_name}】有 {suppressed_cnt} 个空位已推送满 "
            f"{state.max_notifications} 次，本轮不再推送"
        )

    if hit_blocks:
        msg = (
            f"🎉 学而思【{acc_name}】发现 {teachers_label}(S班) 可调名额！\n"
            f"时间：{now_beijing()}\n\n"
            + "\n\n".join(hit_blocks)
        )
        log(f">>> 【{acc_name}】本轮汇总命中:\n" + msg)
        notify_mac(f"学而思【{acc_name}】发现S班空位！", hit_blocks[0])
        sent = send_telegram(msg)
        # Telegram 未配置时以 Mac 本地通知为准；发送失败则不计数，下轮重试
        if sent or (sent is None and sys.platform == "darwin"):
            state.record_notified(notified_hits, now_beijing())
        else:
            log(f"【{acc_name}】本轮推送未成功，不计入推送次数，下轮将重试")
    elif not current_keys:
        log(f"【{acc_name}】本轮 {lessons_scanned} 讲扫描完毕，暂无 {teachers_label}(S班) 可调名额。")

    # 每个账号扫完立即落盘，避免另一个账号鉴权失败时丢失本账号计数
    state.save()
    return False


def main():
    state = NotifyState(NOTIFY_STATE_FILE, log=log)
    # 清掉已从配置中移除的账号/课程残留计数
    valid_prefixes = [
        f"xes:{account['account_name']}:{course['classId']}:"
        for account in ACCOUNTS
        for course in account["courses"]
    ]
    state.prune_unknown_scopes(valid_prefixes)

    has_fatal = False
    for account in ACCOUNTS:
        if run_account(account, state):
            has_fatal = True
    if has_fatal:
        sys.exit(1)


if __name__ == "__main__":
    main()
