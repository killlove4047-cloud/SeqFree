"""任意页面后台排队任务完成感知与一键查看结果通知（选项 A）契约测试。"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestBackgroundJobNotify(unittest.TestCase):
    def test_toast_action_styles_present(self):
        css = (ROOT / "app/static/styles.css").read_text(encoding="utf-8")
        self.assertIn(".toast.has-action", css)
        self.assertIn(".toast-action", css)

    def test_app_js_global_polling_and_clickable_completion_notify(self):
        js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
        # 1. toast 支持可选 actionText / onAction / closable / durationMs
        self.assertIn("function toast(msg, kind = \"info\", opts = null)", js)
        self.assertIn("has-action", js)
        self.assertIn("toast-action", js)
        # 2. 专用一键跳转通知函数
        self.assertIn("function notifyJobCompleted(job)", js)
        self.assertIn("查看结果 →", js)
        self.assertIn("selectJob(job.id, false);", js)
        # 3. 保留运行进度页自动跳转逻辑，其他页面使用可点击通知
        self.assertIn("openJobResults(finished.id, true);", js)
        self.assertIn("openJobResults(jobId, true);", js)
        self.assertGreaterEqual(js.count("notifyJobCompleted("), 3)
        # 4. 全局轻量队列轮询：有活跃任务时在监控页 6s、其他页 10s
        self.assertIn("const desiredMs = hasActive ? (inMonitor ? 6000 : 10000) : 0;", js)
        self.assertIn("state.monitorQueueIntervalMs = desiredMs;", js)


if __name__ == "__main__":
    unittest.main()
