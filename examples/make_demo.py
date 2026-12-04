"""生成示例：虚构的“街角面包坊”（小程序会员 3200 人，会员系统用第三方 SaaS，门口有摄像头）。
用法：python examples/make_demo.py   → 写出 examples/demo-bakery.yaml 并导出 .md/.html
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import pi_audit as pa  # noqa: E402

prof = json.load(open(os.path.join(HERE, "profile-bakery.json"), encoding="utf-8"))
sheet = pa.yaml_load(pa.make_sheet(prof, "街角面包坊（虚构示例）"))
sheet["meta"].update(period="2026-09-01 至 2026-12-31", auditor="王某（店长）", signed_date="2026-12-31",
                     remarks="会员系统合同、隐私政策截图、摄像头提示牌照片放在共享盘“个保审计/2026”。")
EVID = {1: "小程序注册页勾选同意截图", 2: "《会员个人信息处理规则》v2", 3: "注册弹窗截图、门店公告照片",
        5: "与 SaaS 服务商的数据处理协议第4、7条", 10: "门口“视频监控区域”提示牌照片",
        15: "注销账号流程截图", 16: "规则中写明店长电话 + 微信客服", 17: "同上", 18: "《门店管理制度》第九章 个人信息保护",
        19: "SaaS 后台权限设置截图：仅店长可导出", 21: "店长兼任，联系方式见处理规则", 22: "2026-08-20 影响评估表",
        23: "《门店管理制度》第九章第5条 应急处置"}
for a in sheet["audit"]:
    n = a["no"]
    if a["status"] == "不适用":
        continue
    if n == 24:
        a["status"], a["note"] = "不适用", "审计期内未发生个人信息安全事件"
        a["subs"] = {k: "不适用" for k in a["subs"]}
        continue
    if n == 20:
        a["status"] = "不合规"
        a["subs"] = {"一": "否", "二": "否"}
        a["note"] = "店员没有接受过个人信息保护培训。整改：每半年一次 30 分钟培训，签到留档。"
        a["fix_due"] = "2027-01-31"
        continue
    if n == 5:
        a["subs"] = {"一": "是", "二": "是", "三": "否"}
        a["status"] = "不合规"
        a["note"] = "未对 SaaS 服务商做过定期检查。整改：每年要求服务商出具一次安全情况说明并存档。"
        a["fix_due"] = "2027-02-28"
        a["evidence"] = EVID[5]
        continue
    a["status"] = "合规"
    a["subs"] = {k: ("否" if n in pa.NEGATIVE_ITEMS else "是") for k in a["subs"]}
    if n == 3:
        a["subs"]["六"] = "不适用"
    if n == 18:
        for k in ("九", "十"):
            a["subs"][k] = "不适用"
    a["evidence"] = EVID.get(n, "见备注所述共享盘")
sheet["pia_meta"].update(assessor="王某（店长）", signed_date="2026-08-20")
for p in sheet["pia"]:
    if p["situation"] == 3:
        p.update(q1="是", q2="有影响", q3="是",
                 remark="委托 SaaS 存会员手机号和消费记录：影响程度低，风险为服务商泄露；措施：签数据处理协议、关闭导出、最小字段。")
    elif p["situation"] == 5:
        p.update(q1="不适用", q2="不适用", q3="不适用", remark="无")
out = os.path.join(HERE, "demo-bakery.yaml")
with open(out, "w", encoding="utf-8", newline="\n") as f:
    f.write("# 虚构示例，由 examples/make_demo.py 生成\n" + pa.yaml_dump(sheet) + "\n")
sys.exit(pa.main(["render", out]))
