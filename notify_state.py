"""跨运行的推送次数状态。

规则：
- 同一个空位（由调用方给出的稳定 key 标识）最多推送 MAX_NOTIFICATIONS 次，
  之后即使每轮都还在，也不再推送。
- 只有在某一轮完整扫描确认该空位已经消失（被人调课占用）时，才清除它的
  计数；之后它再次出现（又有人转走）会被当作新空位，重新推送最多 4 次。
- 扫描失败 / 不完整时不清除计数，避免接口抖动导致重复推送一轮 4 次。

状态保存在 JSON 文件里：本地运行时文件就在脚本旁边，长期保留；
GitHub Actions 里由 workflow 用 actions/cache 在每轮之间传递。
"""

import json
import os
from pathlib import Path

MAX_NOTIFICATIONS = 4


class NotifyState:
    """hits 的元素是 dict，至少包含 key / scope / text 三个字段。

    key:   空位的稳定标识，同一空位每轮必须一致。
    scope: 空位所属的扫描范围（如某一讲）；只有该范围本轮完整扫描成功，
           且空位未出现，才认定它已消失并重置计数。
    text:  推送文案。
    """

    def __init__(self, path, max_notifications=MAX_NOTIFICATIONS, log=print):
        self.path = Path(path)
        self.max_notifications = max_notifications
        self.log = log
        self.entries = {}  # key -> {"count": int, "scope": str, "label": str, "last_seen": str}
        self._load()

    def _load(self):
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as e:
            self.log(f"推送状态文件读取失败（{e}），本轮按无历史计数处理")
            return
        try:
            data = json.loads(raw)
            entries = data.get("entries") if isinstance(data, dict) else None
            if not isinstance(entries, dict):
                raise ValueError("entries 不是对象")
            for key, entry in entries.items():
                if isinstance(entry, dict) and isinstance(entry.get("count"), int):
                    self.entries[str(key)] = {
                        "count": entry["count"],
                        "scope": str(entry.get("scope", "")),
                        "label": str(entry.get("label", "")),
                        "last_seen": str(entry.get("last_seen", "")),
                    }
        except Exception as e:
            self.log(f"推送状态文件损坏（{e}），本轮按无历史计数处理")

    def count_of(self, key):
        entry = self.entries.get(key)
        return entry["count"] if entry else 0

    def filter_hits(self, hits):
        """返回 (本轮应推送的 hits, 被次数上限抑制的 hits)。

        应推送的 hit 文案会带上「第 n/4 次提醒」，方便确认还剩几次。
        """
        to_notify, suppressed = [], []
        for hit in hits:
            count = self.count_of(hit["key"])
            if count >= self.max_notifications:
                suppressed.append(hit)
            else:
                annotated = dict(hit)
                annotated["text"] = (
                    f"{hit['text']}（第 {count + 1}/{self.max_notifications} 次提醒）"
                )
                to_notify.append(annotated)
        return to_notify, suppressed

    def record_notified(self, hits, now_str):
        """推送成功后调用：给每个被推送的空位计数 +1。"""
        for hit in hits:
            entry = self.entries.get(hit["key"])
            if entry is None:
                entry = {"count": 0, "scope": hit["scope"], "label": "", "last_seen": ""}
                self.entries[hit["key"]] = entry
            entry["count"] += 1
            entry["scope"] = hit["scope"]
            entry["label"] = hit["text"].splitlines()[0][:120]
            entry["last_seen"] = now_str

    def prune_disappeared(self, current_keys, completed_scopes):
        """清除「完整扫描过、但本轮没出现」的空位计数，返回被清除的条目。

        这些空位被认定已被占用；日后再次出现时会重新从第 1 次推送。
        """
        removed = []
        for key, entry in list(self.entries.items()):
            if entry["scope"] in completed_scopes and key not in current_keys:
                removed.append((key, entry))
                del self.entries[key]
        return removed

    def prune_scopes_not_in(self, scope_prefix, valid_scopes):
        """清除某个前缀下、已不在有效范围列表里的条目。

        用于「讲次列表拉取成功，但某讲已不可调课」：该讲的旧空位
        认定已消失，日后重新可调且空位重现时会重新推送。
        """
        removed = []
        for key, entry in list(self.entries.items()):
            if entry["scope"].startswith(scope_prefix) and entry["scope"] not in valid_scopes:
                removed.append((key, entry))
                del self.entries[key]
        return removed

    def prune_unknown_scopes(self, valid_scope_prefixes):
        """清除已不在监控配置内的旧条目（课程/讲次被移除后残留）。"""
        removed = []
        for key, entry in list(self.entries.items()):
            if not any(entry["scope"].startswith(p) for p in valid_scope_prefixes):
                removed.append((key, entry))
                del self.entries[key]
        return removed

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.path.with_name(self.path.name + ".tmp")
            tmp_path.write_text(
                json.dumps({"entries": self.entries}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp_path, self.path)
        except OSError as e:
            self.log(f"推送状态文件保存失败: {e}")
