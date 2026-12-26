from __future__ import annotations

import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]


class GuideAndModalLayoutTests(unittest.TestCase):
    def test_guide_css_footer_specificity_and_sticky_rules(self) -> None:
        gcss = (ROOT / "app" / "static" / "guide.css").read_text(encoding="utf-8")
        # Direct child selector prevents overriding .gd-dots button sizing
        self.assertIn("#first-guide .gd-footer > button", gcss)
        self.assertNotIn("#first-guide .gd-footer button", gcss)
        self.assertNotIn(".gd-dots i", gcss)
        self.assertIn("#first-guide .gd-footer .gd-dots button", gcss)
        self.assertIn("position:sticky; bottom:0;", gcss)

    def test_styles_css_modal_and_toolbar_clipping_guards(self) -> None:
        scss = (ROOT / "app" / "static" / "styles.css").read_text(encoding="utf-8")
        self.assertIn("max-height:calc(100vh - 32px); overflow-y:auto;", scss)
        self.assertIn(".delete-buttons { display:flex; flex-wrap:wrap;", scss)
        self.assertIn(".lightbox-bar { display: flex; flex-wrap: wrap;", scss)
        self.assertIn(".genome-modal-head > div:first-child,\n.drawer-header > div:first-child", scss)
        self.assertIn("max-width: 1320px;", scss)
        self.assertIn("#view-monitor .container-fluid", scss)
        self.assertIn("#view-results .container-fluid", scss)
        self.assertIn("padding-inline: clamp(14px, 2vw, 28px);", scss)
        self.assertGreaterEqual(scss.count("grid-template-columns: 300px minmax(0, 1fr);"), 2)
        self.assertIn("max-width: 1460px;", scss)

    def test_index_html_checklist_meta_and_version_bump(self) -> None:
        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="express-checklist-meta"', html)
        self.assertIn('/static/guide.css?v=3.1.1.1', html)
        self.assertIn('/static/guide.js?v=3.1.1.1', html)
        self.assertIn('/static/styles.css?v=3.1.1.1', html)
        self.assertIn('/static/i18n.js?v=3.1.1.1', html)
        self.assertIn('/static/app.js?v=3.1.1.1', html)

    def test_results_center_persistent_history_sidebar(self) -> None:
        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        scss = (ROOT / "app" / "static" / "styles.css").read_text(encoding="utf-8")
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        for token in ('id="results-layout"', 'id="results-history-panel"', 'id="btn-rh-collapse"', 'id="btn-rh-expand"', 'id="rh-list"'):
            self.assertIn(token, html)
        self.assertIn(".results-layout {", scss)
        self.assertIn(".results-history-panel {", scss)
        self.assertIn("function renderResultsHistorySidebar()", app_js)
        self.assertIn("function setResultsRailCollapsed(", app_js)

    def test_header_workflow_logical_order(self) -> None:
        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        scss = (ROOT / "app" / "static" / "styles.css").read_text(encoding="utf-8")
        # Primary workflow: 新建分析 -> 专业调参 -> 运行进度 -> 结果中心
        p_home = html.index('data-view="home"')
        p_setup = html.index('data-view="setup"')
        p_mon = html.index('data-view="monitor"')
        p_res = html.index('data-view="results"')
        self.assertTrue(p_home < p_setup < p_mon < p_res)
        # Right actions: 基因组库 -> 历史记录 | 系统状态(含引擎就绪) | EN -> 关于
        p_gen = html.index('id="btn-toggle-genomes"')
        p_hist = html.index('id="btn-toggle-history"')
        p_hw = html.index('id="btn-toggle-hardware"')
        p_eng = html.index('id="health-status"')
        p_lang = html.index('id="btn-lang-toggle"')
        p_legal = html.index('id="btn-toggle-legal"')
        self.assertTrue(p_res < p_gen < p_hist < p_hw < p_eng < p_lang < p_legal)
        # Left-anchored nav + right-pushed actions on a single desktop row
        self.assertIn("justify-content: flex-start;", scss)
        self.assertIn("margin-left: auto;", scss)
        self.assertIn("flex-wrap: nowrap;", scss)

    def test_results_center_auto_opens_latest_completed_job(self) -> None:
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("async function autoOpenLatestCompletedResult()", app_js)
        self.assertIn("autoOpenedCompletedKeys", app_js)
        self.assertIn("prevJobStatusById", app_js)
        switch_fn = app_js.split("function switchView(", 1)[1].split("async function autoOpenLatestCompletedResult()", 1)[0]
        self.assertIn("autoOpenLatestCompletedResult()", switch_fn)
        self.assertIn("keepSelection", switch_fn)

    def test_checklist_decrowded_layout_markers(self) -> None:
        scss = (ROOT / "app" / "static" / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".checklist-meta {", scss)
        self.assertIn(".chk-arrow {", scss)
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        checklist_fn = app_js.split("function renderExpressChecklist()", 1)[1].split("function syncExpressSendButton()", 1)[0]
        self.assertIn("express-checklist-meta", checklist_fn)
        self.assertNotIn("（点击跳转）", checklist_fn)

    def test_refresh_preserves_monitor_and_results_view(self) -> None:
        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        head_html = html.split("</head>", 1)[0]
        self.assertIn("data-boot-view", head_html)
        self.assertIn("data-boot-job", head_html)
        self.assertIn("html[data-boot-view] #view-home { display: none !important; }", head_html)
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        for token in (
            "NAV_STATE_KEY",
            "function persistNavState(",
            "function readInitialNavState()",
            "function restoreInitialJobForView(",
            "skipPersist: true",
            'removeAttribute("data-boot-view")',
            'removeAttribute("data-boot-job")',
        ):
            self.assertIn(token, app_js)
        init_body = app_js.split("async function init()", 1)[1].split("await apiFetch(\"/api/health\")", 1)[0]
        self.assertIn("refreshJobList()", init_body)
