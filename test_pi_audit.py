import datetime as dt
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout

import pi_audit as pa

HERE = os.path.dirname(os.path.abspath(__file__))


def filled_sheet(profile=None, **meta):
    """生成一份全部填好、能通过校验的底稿 dict。"""
    profile = profile or {"people": 500}
    sh = pa.yaml_load(pa.make_sheet(profile, "测试单位", today=dt.date(2026, 12, 5)))
    sh["meta"].update(auditor="张三", signed_date="2026-12-05", period="2026")
    sh["meta"].update(meta)
    for a in sh["audit"]:
        if a["status"] == "不适用":
            continue
        a["status"] = "合规"
        a["subs"] = {k: ("否" if a["no"] in pa.NEGATIVE_ITEMS else "是") for k in (a.get("subs") or {})}
        a["evidence"] = "材料"
    for p in sh["pia"]:
        if not p["q1"]:
            p.update(q1="不适用", q2="不适用", q3="不适用")
    return sh


class AnnexData(unittest.TestCase):
    def test_counts_match_official_pdf(self):
        self.assertEqual(len(pa.AUDIT_ITEMS), 24)
        self.assertEqual([i["no"] for i in pa.AUDIT_ITEMS], list(range(1, 25)))
        self.assertEqual(sum(len(i["subs"]) for i in pa.AUDIT_ITEMS), 99)
        self.assertEqual(len(pa.AUDIT_ITEMS[17]["subs"]), 11)  # 第18项 内部管理制度
        self.assertEqual(pa.AUDIT_ITEMS[5]["subs"], [])        # 第6项 合并分立 没有子项
        self.assertEqual(len(pa.PIA_SITUATIONS), 5)

    def test_no_pdf_artifacts(self):
        s = json.dumps(pa.AUDIT_ITEMS, ensure_ascii=False)
        self.assertFalse(any(0xE000 <= ord(c) <= 0xF8FF for c in s))
        for it in pa.AUDIT_ITEMS:
            self.assertFalse(it["title"].endswith("不适用"))
            self.assertNotIn("\n", it["title"])

    def test_key_texts(self):
        t14 = "".join(s["text"] for s in pa.AUDIT_ITEMS[13]["subs"])
        self.assertIn("100万人以上", t14)
        self.assertIn("10万人以上、不满100万人", t14)
        self.assertIn("单独同意", pa.AUDIT_ITEMS[11]["subs"][0]["text"])


class Yaml(unittest.TestCase):
    def test_generated_sheet_parses(self):
        sh = pa.yaml_load(pa.make_sheet({"people": 10}, "x"))
        self.assertEqual(len(sh["audit"]), 24)
        self.assertEqual(sh["audit"][0]["subs"]["四"], "")
        self.assertEqual(len(sh["pia"]), 5)
        self.assertEqual(sh["meta"]["people"], 10)

    def test_roundtrip(self):
        sh = filled_sheet()
        sh["meta"]["remarks"] = "第一行\n第二行 # 不是注释\n"
        sh["audit"][0]["note"] = 'a "引号" \\ 反斜杠'
        back = pa.yaml_load(pa.yaml_dump(sh))
        self.assertEqual(back["audit"][0]["note"], 'a "引号" \\ 反斜杠')
        self.assertEqual(back["meta"]["remarks"], "第一行\n第二行 # 不是注释")
        self.assertEqual(back["audit"], sh["audit"])

    def test_hand_written_plain_values(self):
        text = "meta:\n  org: 小店 # 注释\n  people: 12\naudit:\n  - no: 1\n    status: 合规\n    subs:\n      一: 是\n    note: |\n      多行\n      说明\n"
        sh = pa.yaml_load(text)
        self.assertEqual(sh["meta"]["org"], "小店")
        self.assertEqual(sh["audit"][0]["subs"]["一"], "是")
        self.assertEqual(sh["audit"][0]["note"], "多行\n说明")

    def test_bad_indent_reports_line(self):
        with self.assertRaises(pa.YamlError) as cm:
            pa.yaml_load("meta:\n  org: a\n     people: 1\n")
        self.assertIn("第 3 行", str(cm.exception))

    def test_tab_rejected(self):
        with self.assertRaises(pa.YamlError):
            pa.yaml_load("meta:\n\torg: a\n")


class Scope(unittest.TestCase):
    def test_small(self):
        v = pa.scope_verdict({"people": 99999})
        self.assertTrue(v["small"])
        self.assertEqual(v["cycle_years"], 5)
        self.assertIn(14, v["na_items"])
        self.assertIn(12, v["na_items"])

    def test_not_small(self):
        v = pa.scope_verdict({"people": 100000})
        self.assertFalse(v["small"])
        self.assertIn("第18号", v["notes"][0])

    def test_minors_annual(self):
        v = pa.scope_verdict({"people": 300, "minors": True, "certified": True})
        self.assertEqual(v["cycle_years"], 1)
        self.assertFalse(v["audit_exempt"])  # 未成年人审计另有规定，认证也不免
        self.assertTrue(any("第三十七条" in n for n in v["notes"]))

    def test_under14_makes_sensitive(self):
        v = pa.scope_verdict({"people": 300, "minors": True, "under14": True})
        self.assertNotIn(12, v["na_items"])
        self.assertNotIn(13, v["na_items"])
        self.assertIn(1, v["pia_needed"])

    def test_platform_and_cert_exempt(self):
        self.assertTrue(pa.scope_verdict({"people": 50, "platform_only": True, "platform_audited": True})["audit_exempt"])
        self.assertFalse(pa.scope_verdict({"people": 50, "platform_only": True})["audit_exempt"])
        self.assertTrue(pa.scope_verdict({"people": 50, "certified": True})["audit_exempt"])

    def test_pia_triggers(self):
        v = pa.scope_verdict({"people": 50, "entrust": True, "auto_decision": True, "crossborder": True, "sensitive": True})
        self.assertEqual(v["pia_needed"], [1, 2, 3, 4])

    def test_interactive(self):
        answers = "2.5万\nn\nn\nn\ny\nn\ny\nn\nn\nn\nn\ny\nn\nn\n"
        p = pa.interactive_profile(io.StringIO(answers), io.StringIO())
        self.assertEqual(p["people"], 25000)
        self.assertFalse(p["platform_audited"])
        self.assertFalse(p["under14"])
        self.assertTrue(p["sensitive"])
        self.assertTrue(p["entrust"])
        self.assertTrue(p["camera"])


class CrossBorder(unittest.TestCase):
    def test_exempt_under_100k(self):
        self.assertEqual(pa.crossborder_verdict(99999, 0)[0], "exempt")

    def test_any_sensitive_needs_contract(self):
        path, notes = pa.crossborder_verdict(10, 1)
        self.assertEqual(path, "contract_or_cert")
        self.assertTrue(any("哪怕只有 1 人" in n for n in notes))

    def test_necessity_exempt(self):
        self.assertEqual(pa.crossborder_verdict(500000, 5000, necessity=1)[0], "exempt")

    def test_thresholds(self):
        self.assertEqual(pa.crossborder_verdict(100000, 0)[0], "contract_or_cert")
        self.assertEqual(pa.crossborder_verdict(1000000, 0)[0], "assessment")
        self.assertEqual(pa.crossborder_verdict(0, 10000)[0], "assessment")
        self.assertEqual(pa.crossborder_verdict(5, 0, ciio=True)[0], "assessment")
        self.assertEqual(pa.crossborder_verdict(5, 0, necessity=1, important=True)[0], "assessment")


class Check(unittest.TestCase):
    def test_filled_passes(self):
        errs, warns = pa.check_sheet(filled_sheet())
        self.assertEqual(errs, [])

    def test_blank_fails(self):
        errs, _ = pa.check_sheet(pa.yaml_load(pa.make_sheet({"people": 5}, "x")))
        self.assertTrue(any("第1项" in e for e in errs))

    def test_noncompliant_needs_note_and_due(self):
        sh = filled_sheet()
        sh["audit"][19]["status"] = "不合规"
        errs, _ = pa.check_sheet(sh)
        self.assertTrue(any("第20项：不合规必须写 note" in e for e in errs))
        self.assertTrue(any("第20项：不合规要写 fix_due" in e for e in errs))

    def test_contradiction(self):
        sh = filled_sheet()
        sh["audit"][0]["subs"]["二"] = "否"
        errs, _ = pa.check_sheet(sh)
        self.assertTrue(any("第1项：结论是“合规”" in e for e in errs))

    def test_negative_item_polarity(self):
        sh = filled_sheet({"people": 50, "public_info": True})
        a11 = sh["audit"][10]
        self.assertEqual(a11["status"], "合规")
        self.assertEqual(pa.check_sheet(sh)[0], [])
        a11["subs"]["一"] = "是"   # 存在违法违规行为
        self.assertTrue(any("第11项" in e for e in pa.check_sheet(sh)[0]))

    def test_pia_required_when_activity_exists(self):
        sh = filled_sheet({"people": 50, "entrust": True})
        # 第5项委托处理适用，影响评估第3类却是空的
        errs, _ = pa.check_sheet(sh)
        self.assertTrue(any("影响评估第3类" in e for e in errs))
        p3 = sh["pia"][2]
        p3.update(q1="是", q2="有影响", q3="是", remark="")
        errs, _ = pa.check_sheet(sh)
        self.assertTrue(any("remark" in e for e in errs))
        p3["remark"] = "说明"
        self.assertEqual(pa.check_sheet(sh)[0], [])

    def test_profile_conflict(self):
        sh = filled_sheet({"people": 50, "camera": True})
        sh["audit"][9]["status"] = "不适用"
        sh["audit"][9]["subs"] = {}
        errs, _ = pa.check_sheet(sh)
        self.assertTrue(any("第10项：画像 camera=是" in e for e in errs))

    def test_not_small_rejected(self):
        sh = filled_sheet(people=150000)
        errs, _ = pa.check_sheet(sh)
        self.assertTrue(any("已达 10 万" in e for e in errs))

    def test_item22_vs_pia(self):
        sh = filled_sheet({"people": 50, "sensitive": True})
        sh["pia"][0].update(q1="是", q2="有影响", q3="是", remark="r")
        sh["audit"][21]["status"] = "不适用"
        sh["audit"][21]["subs"] = {}
        errs, _ = pa.check_sheet(sh)
        self.assertTrue(any("第22项" in e for e in errs))


class Dates(unittest.TestCase):
    def test_add_years_leap(self):
        self.assertEqual(pa.add_years(dt.date(2028, 2, 29), 5), dt.date(2033, 2, 28))

    def test_parse_date_formats(self):
        self.assertEqual(pa.parse_date("2026年9月1日"), dt.date(2026, 9, 1))
        self.assertEqual(pa.parse_date("2026/09/01"), dt.date(2026, 9, 1))
        self.assertIsNone(pa.parse_date("明天"))

    def test_sheet_dates(self):
        d = pa.sheet_dates(filled_sheet())
        self.assertEqual(d["next_due"], dt.date(2031, 12, 5))
        self.assertEqual(d["keep_pia_until"], dt.date(2029, 12, 5))
        d2 = pa.sheet_dates(filled_sheet({"people": 9, "minors": True}))
        self.assertEqual(d2["next_due"], dt.date(2027, 12, 5))


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = pa.main(list(args))
        return code, buf.getvalue()

    def test_init_check_render_due(self):
        prof = os.path.join(HERE, "examples", "profile-bakery.json")
        y = os.path.join(self.tmp, "a.yaml")
        code, out = self.run_cli("init", y, "--profile", prof, "--org", "店")
        self.assertEqual(code, 0)
        self.assertEqual(self.run_cli("init", y)[0], 1)  # 不覆盖
        code, out = self.run_cli("check", y)
        self.assertEqual(code, 1)
        with open(prof, encoding="utf-8") as f:
            sh = filled_sheet(json.load(f))
        sh["pia"][2].update(q1="是", q2="有影响", q3="是", remark="r")
        with open(y, "w", encoding="utf-8") as f:
            f.write(pa.yaml_dump(sh))
        code, out = self.run_cli("check", y)
        self.assertEqual(code, 0, out)
        self.assertIn("2031-12-05", out)
        code, out = self.run_cli("render", y)
        self.assertEqual(code, 0)
        with open(os.path.join(self.tmp, "a.html"), encoding="utf-8") as f:
            h = f.read()
        self.assertIn("☑合规", h)
        self.assertIn("合规审计负责人签字：张三", h)
        self.assertNotIn("<script", h.lower())
        code, out = self.run_cli("due", self.tmp, "--today", "2027-01-01")
        self.assertEqual(code, 0)
        code, out = self.run_cli("due", self.tmp, "--today", "2031-11-01")
        self.assertEqual(code, 1)
        code, out = self.run_cli("due", self.tmp, "--today", "2032-01-01")
        self.assertEqual(code, 2)

    def test_due_empty_dir(self):
        code, out = self.run_cli("due", self.tmp)
        self.assertEqual(code, 2)
        self.assertIn("没有找到", out)

    def test_html_escapes(self):
        sh = filled_sheet()
        sh["meta"]["org"] = "<b>x</b>"
        h = pa.render_html(sh)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", h)

    def test_crossborder_cli(self):
        code, out = self.run_cli("crossborder", "--people", "3000", "--sensitive", "2")
        self.assertIn("标准合同", out)

    def test_items_json(self):
        code, out = self.run_cli("items", "--json")
        self.assertEqual(len(json.loads(out)["audit"]), 24)

    def test_demo_example_passes(self):
        sh = pa.load_sheet(os.path.join(HERE, "examples", "demo-bakery.yaml"))
        errs, _ = pa.check_sheet(sh)
        self.assertEqual(errs, [])


if __name__ == "__main__":
    unittest.main()
