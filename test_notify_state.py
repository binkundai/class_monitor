"""notify_state 的单元测试：python -m unittest test_notify_state -v"""

import tempfile
import unittest
from pathlib import Path

from notify_state import NotifyState

SCOPE = "xes:账号:course1:lesson1"
HIT = {"key": f"{SCOPE}:classA|lessonA", "scope": SCOPE, "text": "• 老师 | S班"}


class NotifyStateTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "state.json"

    def tearDown(self):
        self.dir.cleanup()

    def run_round(self, hits, completed_scopes):
        """模拟一轮：先按消失规则清理，再过滤并记录推送，最后落盘重读。"""
        state = NotifyState(self.path, log=lambda *_: None)
        state.prune_disappeared({h["key"] for h in hits}, completed_scopes)
        to_notify, suppressed = state.filter_hits(hits)
        if to_notify:
            state.record_notified(to_notify, "2026-12-30 18:00:00")
        state.save()
        return to_notify, suppressed

    def test_stops_after_four_notifications(self):
        for i in range(1, 5):
            to_notify, suppressed = self.run_round([HIT], {SCOPE})
            self.assertEqual(len(to_notify), 1)
            self.assertIn(f"第 {i}/4 次提醒", to_notify[0]["text"])
            self.assertEqual(suppressed, [])
        # 第 5 轮起：空位还在，但不再推送
        for _ in range(3):
            to_notify, suppressed = self.run_round([HIT], {SCOPE})
            self.assertEqual(to_notify, [])
            self.assertEqual(len(suppressed), 1)

    def test_reappears_after_disappearing_notifies_again(self):
        for _ in range(4):
            self.run_round([HIT], {SCOPE})
        # 一轮完整扫描确认消失（被人占用）
        self.run_round([], {SCOPE})
        # 又有人转走、空位重现：重新从第 1 次推起，最多再推 4 次
        for i in range(1, 5):
            to_notify, _ = self.run_round([HIT], {SCOPE})
            self.assertEqual(len(to_notify), 1)
            self.assertIn(f"第 {i}/4 次提醒", to_notify[0]["text"])
        to_notify, suppressed = self.run_round([HIT], {SCOPE})
        self.assertEqual(to_notify, [])
        self.assertEqual(len(suppressed), 1)

    def test_incomplete_scan_does_not_reset(self):
        for _ in range(4):
            self.run_round([HIT], {SCOPE})
        # 扫描失败/不完整的一轮没看到空位，不能认定它消失
        self.run_round([], set())
        to_notify, suppressed = self.run_round([HIT], {SCOPE})
        self.assertEqual(to_notify, [])
        self.assertEqual(len(suppressed), 1)

    def test_other_scope_disappearance_does_not_reset(self):
        for _ in range(4):
            self.run_round([HIT], {SCOPE})
        self.run_round([], {"xes:账号:course1:other-lesson"})
        to_notify, _ = self.run_round([HIT], {SCOPE})
        self.assertEqual(to_notify, [])


if __name__ == "__main__":
    unittest.main()
