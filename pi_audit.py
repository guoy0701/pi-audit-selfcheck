#!/usr/bin/env python3
"""pi-audit-selfcheck：小型个人信息处理者个保合规审计自查表 + 影响评估表的填表、校验、出底稿、到期提醒。

依据：国家互联网信息办公室、公安部令第25号《小型个人信息处理者个人信息保护简化措施规定》
（2026-07-22 公布，2026-09-01 施行）及其附件1《合规审计自查表》（24 项）、附件2《影响评估表》（5 类情形）。
原文：https://www.cac.gov.cn/2026-07/24/c_1786638889704872.htm

只用 Python 3.9+ 标准库。不是法律意见。

用法：
  python pi_audit.py scope               交互式回答十几个问题，判断能不能走简便方式、哪些项不适用
  python pi_audit.py init audit.yaml     生成填表底稿（可带 --profile profile.json 预填“不适用”）
  python pi_audit.py check audit.yaml    校验：漏填、不合规没写整改、子项和结论矛盾、该做影响评估没做
  python pi_audit.py render audit.yaml   导出 Markdown / 可打印 HTML 底稿（含整改清单、下次到期日）
  python pi_audit.py due ledger/         扫描已签字底稿，算下次审计到期日、各表保存到哪天
  python pi_audit.py crossborder ...     按第十条算向境外提供个人信息要不要评估/标准合同
  python pi_audit.py items               打印附件1全部条目（原文）
"""
import argparse
import datetime as _dt
import html
import json
import os
import re
import sys

__version__ = "0.1.0"

SOURCE_URL = "https://www.cac.gov.cn/2026-07/24/c_1786638889704872.htm"
ANNEX_URL = "https://www.cac.gov.cn/rootimages/uploadimg/1786638890746984/1786638890746984.pdf"
SMALL_LIMIT = 100000          # 第二条：处理不满10万人个人信息
AUDIT_CYCLE_YEARS = 5         # 第十三条：至少每五年一次
AUDIT_KEEP_YEARS = 5          # 第十三条：保存自查表至少五年
PIA_KEEP_YEARS = 3            # 第十四条：保存影响评估表至少三年
MINOR_CYCLE_YEARS = 1         # 《未成年人网络保护条例》第三十七条：每年审计并报告

STATUS = ("合规", "不合规", "不适用")
SUB_ANS = ("是", "否", "不适用")
PIA_Q1 = ("是", "否", "不适用")
PIA_Q2 = ("有影响", "不适用")
PIA_Q3 = ("是", "否", "不适用")

# 附件1 原文（从官方 PDF 提取，24 项 99 个子项）
AUDIT_ITEMS = json.loads(r'''[{"no":1,"title":"对个人信息处理活动的合法性基础进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"基于个人同意处理个人信息的，是否取得个人同意，该同意是否由个人在充分知情的前提下自愿、明确作出；"},{"id":"二","text":"基于个人同意处理个人信息的，个人信息的处理目的、处理方式、处理的个人信息种类发生变更的，是否重新取得个人同意；"},{"id":"三","text":"基于个人同意处理个人信息的，是否依照法律、行政法规取得个人单独同意或者书面同意；"},{"id":"四","text":"处理个人信息未取得个人同意的，是否属于法律、行政法规规定不需要取得个人同意的情形。"}]},
{"no":2,"title":"对个人信息处理规则进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"是否真实、准确、完整地告知个人信息处理者的名称或者姓名和联系方式；"},{"id":"二","text":"是否以清单等便于查看的形式列明所收集的个人信息及其处理方式和种类；"},{"id":"三","text":"是否与处理目的直接相关，采取对个人权益影响最小的方式；"},{"id":"四","text":"是否明确个人信息保存期限或者保存期限的确定方法、到期后的处理方式，以及确定保存期限为实现处理目的所必要的最短时间；"},{"id":"五","text":"是否明确个人查阅、复制、转移、更正、补充、删除、限制处理个人信息以及注销账号、撤回同意的途径和方法。"}]},
{"no":3,"title":"对履行告知个人信息处理规则义务进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"个人信息处理者在处理个人信息前，是否以显著方式、清晰易懂的语言真实、准确、完整地向个人告知个人信息处理规则；"},{"id":"二","text":"告知文本的大小、字体和颜色是否便于个人完整阅读告知事项；"},{"id":"三","text":"线下告知是否通过标注、说明等多种方式向个人履行告知义务；"},{"id":"四","text":"在线告知是否提供文本信息或者通过适当方式向个人履行告知义务；"},{"id":"五","text":"个人信息处理规则发生变更的，是否将变更内容及时告知个人；"},{"id":"六","text":"处理个人信息不需要告知的，是否属于法律、行政法规规定应当保密或者不需要告知的情形。"}]},
{"no":4,"title":"对与其他个人信息处理者共同处理个人信息进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"是否约定各自的权利义务；"},{"id":"二","text":"个人信息权益保护机制；"},{"id":"三","text":"个人信息安全事件报告机制；"},{"id":"四","text":"其他法律、行政法规规定需要约定的权利和义务。"}]},
{"no":5,"title":"对委托处理个人信息进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"个人信息处理者在委托处理个人信息前，是否开展个人信息保护影响评估；"},{"id":"二","text":"个人信息处理者与受托人签订的合同，是否与受托人约定了委托处理的目的、期限、方式、个人信息的种类、保护措施以及双方的权利义务等；"},{"id":"三","text":"个人信息处理者是否采取定期检查等方式，对受托人的个人信息处理活动进行监督。"}]},
{"no":6,"title":"存在因合并、重组、分立、解散、被宣告破产等原因需要转移个人信息情形的，应当重点审查是否向个人告知接收方的名称或者姓名和联系方式。","subs":[]},
{"no":7,"title":"对向其他个人信息处理者提供所处理的个人信息进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"基于个人同意处理个人信息的，是否取得个人的单独同意；"},{"id":"二","text":"是否向个人告知接收方的名称或者姓名、联系方式、处理目的、处理方式和个人信息的种类，法律、行政法规规定应当保密或者不需要告知的除外；"},{"id":"三","text":"是否事前进行个人信息保护影响评估。"}]},
{"no":8,"title":"对利用自动化决策处理个人信息进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"自动化决策的透明度，以及自动化决策的结果是否公平、公正；"},{"id":"二","text":"是否事前告知个人自动化决策处理个人信息的种类及可能带来的影响；"},{"id":"三","text":"是否事前进行个人信息保护影响评估；"},{"id":"四","text":"是否向用户提供保障机制，以便个人通过便捷方式拒绝通过自动化决策方式作出对个人权益有重大影响的决定，并要求个人信息处理者就通过自动化决策方式作出对用户个人权益有重大影响的决定予以说明；"},{"id":"五","text":"向个人进行信息推送、商业营销的，是否同时提供不针对个人特征的选项，或者提供便捷的拒绝自动化决策服务的方式；"},{"id":"六","text":"是否采取了有效措施，防止自动化决策根据消费者的偏好、交易习惯等对个人在交易条件上实行不合理的差别待遇；"},{"id":"七","text":"其他可能影响自动化决策的透明度和结果公平、公正的事项。"}]},
{"no":9,"title":"对基于个人同意公开个人信息进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"个人信息处理者公开其处理的个人信息前是否取得个人单独同意，该授权是否真实、有效，是否存在违背个人意愿将个人信息予以公开的情况；"},{"id":"二","text":"个人信息处理者公开个人信息前，是否进行个人信息保护影响评估。"}]},
{"no":10,"title":"在公共场所安装图像收集、个人身份识别设备的，应当重点对安装图像收集、个人信息身份识别设备的合法性及所收集个人信息的用途进行审查。审查内容包括但不限于：","subs":[{"id":"一","text":"是否为维护公共安全所必需，是否为商业目的处理所收集的个人信息；"},{"id":"二","text":"是否设置了显著的提示标识；"},{"id":"三","text":"个人信息处理者所收集的个人图像、身份识别信息用于维护公共安全以外用途的，是否取得个人单独同意。"}]},
{"no":11,"title":"对处理已公开的个人信息进行合规审计的，应当重点审查是否存在下列违法违规行为：","subs":[{"id":"一","text":"向已公开个人信息中的电子邮箱、手机号等发送与其公开目的无关的商业信息；"},{"id":"二","text":"利用已公开的个人信息从事网络暴力、传播网络谣言和虚假信息等活动；"},{"id":"三","text":"处理个人明确拒绝处理的已公开个人信息；"},{"id":"四","text":"对个人权益有重大影响，未取得个人同意；"},{"id":"五","text":"收集、留存或处理已公开个人信息的规模、时间或使用目的超出合理范围。"}]},
{"no":12,"title":"对处理敏感个人信息进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"基于个人同意处理个人信息的，处理生物识别、宗教信仰、特定身份、医疗健康、金融账户、行踪轨迹等敏感个人信息，是否事前取得个人的单独同意；"},{"id":"二","text":"基于个人同意处理个人信息的，处理不满十四周岁未成年人的个人信息，是否事前取得未成年人的父母或者其他监护人的同意；"},{"id":"三","text":"处理敏感个人信息的目的、方式、范围是否合法、正当、必要；"},{"id":"四","text":"是否在事前进行个人信息保护影响评估；"},{"id":"五","text":"是否向个人告知处理敏感个人信息的必要性以及对个人权益的影响，法律、行政法规规定应当保密或者不需要告知的除外；"},{"id":"六","text":"法律、行政法规规定应当取得书面同意的，是否取得书面同意；"},{"id":"七","text":"是否遵守法律、行政法规对处理敏感个人信息的限制性规定。"}]},
{"no":13,"title":"对处理不满十四周岁未成年人个人信息进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"是否制定专门的个人信息处理规则；"},{"id":"二","text":"是否向未成年人及其监护人告知未成年人个人信息的处理目的、处理方式、处理必要性，以及处理个人信息的种类、所采取的保护措施等，法律、行政法规规定不需要告知的除外；"},{"id":"三","text":"基于个人同意处理个人信息，是否存在强制要求未成年人或者其监护人同意处理非必要个人信息的行为。"}]},
{"no":14,"title":"对向境外提供个人信息进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"关键信息基础设施运营者向境外提供个人信息是否经过国家网信部门组织的安全评估，法律、行政法规、国家网信部门另有规定的，从其规定；"},{"id":"二","text":"关键信息基础设施运营者以外的数据处理者自当年1月1日起累计向境外提供100万人以上个人信息（不含敏感个人信息）或者1万人以上敏感个人信息是否经过国家网信部门组织的安全评估，法律、行政法规、国家网信部门另有规定的，从其规定；"},{"id":"三","text":"关键信息基础设施运营者以外的数据处理者自当年1月1日起累计向境外提供10万人以上、不满100万人个人信息（不含敏感个人信息）或者不满1万人敏感个人信息的，是否按照国家网信部门的规定，经个人信息保护认证或者按照国家网信部门制定的标准合同与境外接收方签订合同并向所在地省级网信部门备案，或者符合法律、行政法规、国家网信部门规定的其他条件；"},{"id":"四","text":"存在向外国司法或者执法机构提供存储于中华人民共和国境内个人信息情形的，是否经过中华人民共和国主管机关批准；"},{"id":"五","text":"是否向被列入限制或者禁止个人信息提供清单的组织和个人提供个人信息。"}]},
{"no":15,"title":"对个人信息删除权保障情况进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"个人信息处理目的是否已实现、无法实现或者为实现处理目的不再必要；"},{"id":"二","text":"个人信息处理者是否停止提供产品或者服务，或者个人是否已注销账号；"},{"id":"三","text":"保存期限是否已届满；"},{"id":"四","text":"个人是否撤回同意；"},{"id":"五","text":"个人信息处理者是否违反法律、行政法规或者违反约定处理个人信息；"},{"id":"六","text":"应当删除个人信息，但法律、行政法规规定的保存期限未届满，或者删除个人信息从技术上难以实现的，个人信息处理者是否停止除存储和采取必要的安全措施之外的处理。"}]},
{"no":16,"title":"对保障个人在个人信息处理活动中的权利情况进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"是否建立便捷的个人行使权利的申请受理机制和处理机制；"},{"id":"二","text":"是否及时响应个人行使权利的申请，是否及时、完整、准确告知处理意见或者执行结果；"},{"id":"三","text":"拒绝个人行使权利请求的，是否向个人说明理由。"}]},
{"no":17,"title":"对响应个人行使权利申请进行合规审计的，应当重点对下列内容进行评价：","subs":[{"id":"一","text":"个人信息处理者是否提供便捷的方式和途径，接受、处理个人关于个人信息处理规则解释说明的要求；"},{"id":"二","text":"接到个人的要求后，个人信息处理者是否在合理的时间内，使用通俗易懂的语言对其个人信息处理规则作出解释说明。"}]},
{"no":18,"title":"对内部管理制度和操作规程进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"个人信息保护工作的方针、目标、原则是否符合法律、行政法规规定；"},{"id":"二","text":"个人信息保护组织架构、人员配备、行为规范、管理责任是否与应当履行的个人信息保护责任相适应；"},{"id":"三","text":"是否根据个人信息的种类、来源、敏感程度、用途等，对个人信息进行分类；"},{"id":"四","text":"是否建立个人信息安全事件应急响应机制；"},{"id":"五","text":"是否建立个人信息保护影响评估制度、合规审计制度；"},{"id":"六","text":"是否建立畅通的个人信息保护投诉举报受理流程；"},{"id":"七","text":"是否合理制定个人信息处理操作权限；"},{"id":"八","text":"是否制定实施个人信息保护安全教育和培训计划；"},{"id":"九","text":"是否建立个人信息保护负责人及相关人员履职评价制度；"},{"id":"十","text":"是否建立个人信息违法处理责任制度；"},{"id":"十一","text":"法律、行政法规规定的其他事项。"}]},
{"no":19,"title":"对采取的技术措施的有效性进行评价的，评价内容包括但不限于：","subs":[{"id":"一","text":"是否采取相应安全技术措施实现个人信息的保密性、完整性、可用性；"},{"id":"二","text":"是否采取加密、去标识化等安全技术措施，确保在不借助额外信息的情况下，消除或者降低个人信息的可识别性；"},{"id":"三","text":"采取的安全技术措施能否合理确定有关人员查阅、复制、传输个人信息等的操作权限，减少个人信息在处理过程中未经授权的访问和滥用风险。"}]},
{"no":20,"title":"对教育培训计划的制定和实施情况进行合规审计时，应当重点对下列事项进行评价：","subs":[{"id":"一","text":"是否按计划对管理人员、技术人员、操作人员、全员开展相应的安全教育和培训，是否对相应人员的个人信息保护意识和技能进行考核；"},{"id":"二","text":"培训内容、方式、对象、频率等能否满足个人信息保护需要。"}]},
{"no":21,"title":"对指定的个人信息保护负责人履职情况进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"个人信息保护负责人是否具有相关的工作经历和专业知识，熟悉个人信息保护相关法律、行政法规；"},{"id":"二","text":"个人信息保护负责人是否具有明确清晰的职责，是否被赋予充分的权限协调个人信息处理者内部相关部门与人员；"},{"id":"三","text":"个人信息保护负责人在个人信息处理重大事项决策前是否有权提出相关意见和建议；"},{"id":"四","text":"个人信息保护负责人是否有权对个人信息处理者内部个人信息处理的不合规操作进行制止和采取必要的纠正措施；"},{"id":"五","text":"个人信息处理者是否公开个人信息保护负责人的联系方式，并将个人信息保护负责人的姓名、联系方式等报送保护部门。"}]},
{"no":22,"title":"对开展个人信息保护影响评估情况进行合规审计时，应当重点对影响评估开展情况和评估内容进行审查：","subs":[{"id":"一","text":"是否依照法律、行政法规的规定，在进行对个人权益具有重大影响的个人信息处理活动前进行个人信息保护影响评估；"},{"id":"二","text":"是否对个人信息的处理目的、处理方式等进行合法、正当、必要评估；"},{"id":"三","text":"是否对个人权益的影响及安全风险进行评估；"},{"id":"四","text":"是否对所采取的保护措施的合法性、有效性，以及与风险程度的适应性进行评估。"}]},
{"no":23,"title":"对个人信息安全事件应急预案进行合规审计的，应当对应急预案的全面性、有效性、可执行性作出评价，包括但不限于下列内容：","subs":[{"id":"一","text":"是否结合业务实际，对面临的个人信息安全风险作出系统评估和预测；"},{"id":"二","text":"总体要求、基本策略，组织机构、人员，技术、物资保障，指挥处置程序，应急和支持措施等是否足以应对预测的风险；"},{"id":"三","text":"是否对相关人员进行应急预案培训，定期对应急预案进行演练。"}]},
{"no":24,"title":"对个人信息安全事件应急响应处置情况进行合规审计的，应当重点审查下列事项：","subs":[{"id":"一","text":"是否按照应急预案、操作规程及时查明个人信息安全事件的影响、范围和可能造成的危害，分析、确定事件发生的原因，提出防止危害扩大的措施方案；"},{"id":"二","text":"是否建立通报渠道，在安全事件发生后按照相关规定及时通知保护部门和个人；"},{"id":"三","text":"是否采取相应措施将个人信息安全事件可能造成的损失和可能产生的危害风险降低到最小。"}]}]''')

# 第11项问的是“是否存在违法违规行为”，子项答“否”才是合规
NEGATIVE_ITEMS = {11}

# 附件2 五类情形 × 三问（原文）
PIA_SITUATIONS = [
    {"no": 1, "name": "处理敏感个人信息"},
    {"no": 2, "name": "利用个人信息进行自动化决策"},
    {"no": 3, "name": "委托处理个人信息、向其他个人信息处理者提供个人信息、公开个人信息"},
    {"no": 4, "name": "向境外提供个人信息"},
    {"no": 5, "name": "其他对个人权益有重大影响的个人信息处理活动"},
]
PIA_QUESTIONS = [
    ("q1", "个人信息的处理目的、处理方式等是否合法、正当、必要", PIA_Q1),
    ("q2", "对个人权益的影响及安全风险", PIA_Q2),
    ("q3", "所采取的保护措施是否合法、有效并与风险程度相适应", PIA_Q3),
]

# 画像问题：key, 问题, 类型, 关联的审计项（答“否”时预填不适用）
PROFILE_QUESTIONS = [
    ("people", "过去一年处理过个人信息的自然人大约多少人（会员、顾客、员工、访客都算，去重）", "int", []),
    ("platform_only", "是否只在网络平台上经营（淘宝店、抖店、美团、小程序等），不把个人信息带出平台给别人，且平台已发布处理规则并和你约定权利义务（第八条三个条件都满足）", "bool", []),
    ("platform_audited", "（上题答是才问）平台是否已开展合规审计和影响评估，覆盖你在平台上的处理活动", "bool", []),
    ("certified", "是否持有有效期内的个人信息保护认证证书（第十七条）", "bool", []),
    ("minors", "是否处理未满18周岁未成年人的个人信息", "bool", []),
    ("under14", "是否处理不满14周岁未成年人的个人信息", "bool", [13]),
    ("sensitive", "是否处理敏感个人信息（人脸/指纹等生物识别、病历健康、银行卡金融账户、行踪轨迹、宗教信仰、特定身份、不满14岁）", "bool", []),
    ("joint", "是否和其他单位共同决定处理目的和方式（联合活动、联名会员等）", "bool", [4]),
    ("entrust", "是否委托别人替你处理个人信息（外包客服、代运营、云端 SaaS 会员系统、短信代发等）", "bool", [5]),
    ("transfer", "审计期间是否发生合并、分立、解散、破产等需要转移个人信息的情况", "bool", [6]),
    ("provide", "是否把个人信息提供给其他单位自己用（不是委托你干活的那种，例如把客户名单给合作方营销）", "bool", [7]),
    ("auto_decision", "是否用程序自动分析个人特征做决定或推送（个性化推荐、自动定价、自动审核评分）", "bool", [8]),
    ("publish", "是否公开个人信息（光荣榜、中奖名单、晒单展示带姓名手机号等）", "bool", [9]),
    ("camera", "是否在公共场所（店门口、对外开放区域）装摄像头或人脸识别设备", "bool", [10]),
    ("public_info", "是否收集处理别人已公开的个人信息（抓取公开名录、网上公开联系方式等）", "bool", [11]),
    ("crossborder", "是否向境外提供个人信息（境外服务器、境外 SaaS、境外合作方、海外仓/跨境物流）", "bool", [14]),
]


# ---------------------------------------------------------------------------
# 极简 YAML 子集读写（只覆盖本工具生成的格式：映射、映射列表、标量、注释、| 多行）
# ---------------------------------------------------------------------------

class YamlError(ValueError):
    pass


def _strip_comment(s):
    out, q, esc = [], None, False
    for i, ch in enumerate(s):
        if q:
            out.append(ch)
            if q == '"' and ch == "\\" and not esc:
                esc = True
                continue
            if ch == q and not esc:
                q = None
            esc = False
            continue
        if ch in "\"'" and (i == 0 or s[i - 1] in " :-"):
            q = ch
            out.append(ch)
            continue
        if ch == "#" and (i == 0 or s[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _scalar(s, lineno):
    s = s.strip()
    if s == "" or s in ("~", "null"):
        return None
    if s[0] == '"':
        try:
            return json.loads(s)
        except ValueError:
            raise YamlError("第 %d 行：双引号字符串没闭合或转义不对：%s" % (lineno, s))
    if s[0] == "'":
        if not s.endswith("'") or len(s) < 2:
            raise YamlError("第 %d 行：单引号字符串没闭合：%s" % (lineno, s))
        return s[1:-1].replace("''", "'")
    if s in ("true", "True", "yes", "是的"):
        return True
    if s in ("false", "False", "no"):
        return False
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if s == "[]":
        return []
    if s == "{}":
        return {}
    return s


def yaml_load(text):
    raw = text.splitlines()
    lines = []  # (indent, content, lineno, rawline)
    for n, line in enumerate(raw, 1):
        if "\t" in line[: len(line) - len(line.lstrip())]:
            raise YamlError("第 %d 行：缩进里有 Tab，请用空格" % n)
        c = _strip_comment(line)
        if c.strip() == "":
            lines.append((None, "", n, line))
            continue
        lines.append((len(c) - len(c.lstrip()), c.strip(), n, line))
    pos = [0]

    def skip_blank():
        while pos[0] < len(lines) and lines[pos[0]][0] is None:
            pos[0] += 1

    def block_scalar(parent_indent):
        buf, ind = [], None
        while pos[0] < len(lines):
            i, c, n, rawl = lines[pos[0]]
            if rawl.strip() == "":
                buf.append("")
                pos[0] += 1
                continue
            cur = len(rawl) - len(rawl.lstrip())
            if cur <= parent_indent:
                break
            if ind is None:
                ind = cur
            buf.append(rawl[ind:])
            pos[0] += 1
        while buf and buf[-1] == "":
            buf.pop()
        return "\n".join(buf)

    def parse_value_after_key(rest, indent, n):
        if rest in ("|", "|-", ">"):
            return block_scalar(indent)
        if rest == "":
            skip_blank()
            if pos[0] < len(lines) and lines[pos[0]][0] > indent:
                return parse_block(lines[pos[0]][0])
            if pos[0] < len(lines) and lines[pos[0]][0] == indent and lines[pos[0]][1].startswith("- "):
                return parse_block(indent)
            return None
        return _scalar(rest, n)

    def split_key(c, n):
        m = re.match(r'^("(?:[^"\\]|\\.)*"|[^:"\']+?)\s*:(?:\s+(.*)|$)', c)
        if not m:
            raise YamlError("第 %d 行：看不懂这一行（应为 键: 值）：%s" % (n, c))
        k = m.group(1)
        if k.startswith('"'):
            k = json.loads(k)
        return k.strip(), (m.group(2) or "").strip()

    def parse_mapping(indent, first=None):
        d = {}
        if first is not None:
            k, rest, n = first
            d[k] = parse_value_after_key(rest, indent, n)
        while True:
            skip_blank()
            if pos[0] >= len(lines):
                break
            i, c, n, _ = lines[pos[0]]
            if i < indent:
                break
            if i > indent:
                raise YamlError("第 %d 行：缩进不对" % n)
            if c.startswith("- ") or c == "-":
                break
            pos[0] += 1
            k, rest = split_key(c, n)
            d[k] = parse_value_after_key(rest, indent, n)
        return d

    def parse_list(indent):
        out = []
        while True:
            skip_blank()
            if pos[0] >= len(lines):
                break
            i, c, n, _ = lines[pos[0]]
            if i != indent or not (c.startswith("- ") or c == "-"):
                if i > indent:
                    raise YamlError("第 %d 行：缩进不对" % n)
                break
            pos[0] += 1
            body = c[1:].strip()
            if body == "":
                skip_blank()
                out.append(parse_block(lines[pos[0]][0]) if pos[0] < len(lines) and lines[pos[0]][0] > indent else None)
                continue
            item_indent = indent + (len(c) - len(c[1:].lstrip()))
            if re.match(r'^("(?:[^"\\]|\\.)*"|[^:"\'\[{]+?)\s*:(\s|$)', body):
                k, rest = split_key(body, n)
                out.append(parse_mapping(item_indent, (k, rest, n)))
            else:
                out.append(_scalar(body, n))
        return out

    def parse_block(indent):
        skip_blank()
        if pos[0] >= len(lines):
            return None
        c = lines[pos[0]][1]
        if c.startswith("- ") or c == "-":
            return parse_list(indent)
        return parse_mapping(indent)

    skip_blank()
    if pos[0] >= len(lines):
        return {}
    res = parse_block(lines[pos[0]][0])
    skip_blank()
    if pos[0] < len(lines):
        raise YamlError("第 %d 行：多出来的内容（缩进是否不一致？）" % lines[pos[0]][2])
    return res


def q(v):
    """输出成 YAML 标量（JSON 字符串是合法的 YAML 双引号字符串）。"""
    if v is None:
        return '""'
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    return json.dumps(str(v), ensure_ascii=False)


def yaml_dump(obj, indent=0):
    """把 dict/list/标量 写成本工具能读回的 YAML（不带注释）。"""
    sp = " " * indent
    L = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = k if re.fullmatch(r"[\w一-鿿]+", str(k)) else json.dumps(str(k), ensure_ascii=False)
            if isinstance(v, (dict, list)) and v:
                L.append("%s%s:" % (sp, key))
                L.append(yaml_dump(v, indent + 2))
            elif isinstance(v, str) and "\n" in v:
                L.append("%s%s: |" % (sp, key))
                L.extend(sp + "  " + ln if ln else "" for ln in v.split("\n"))
            else:
                L.append("%s%s: %s" % (sp, key, "[]" if v == [] else "{}" if v == {} else q(v)))
    elif isinstance(obj, list):
        for v in obj:
            if isinstance(v, dict) and v:
                sub = yaml_dump(v, indent + 2).split("\n")
                L.append("%s- %s" % (sp, sub[0].lstrip()))
                L.extend(sub[1:])
            else:
                L.append("%s- %s" % (sp, q(v)))
    else:
        L.append(sp + q(obj))
    return "\n".join(L)


def load_sheet(path):
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    if path.lower().endswith(".json"):
        return json.loads(text)
    return yaml_load(text)


# ---------------------------------------------------------------------------
# 日期
# ---------------------------------------------------------------------------

def parse_date(s):
    if isinstance(s, _dt.date):
        return s
    if not s:
        return None
    m = re.fullmatch(r"\s*(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?\s*", str(s))
    if not m:
        return None
    try:
        return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def add_years(d, n):
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 2月29日
        return d.replace(year=d.year + n, day=28)


# ---------------------------------------------------------------------------
# 适用范围判断
# ---------------------------------------------------------------------------

def scope_verdict(p):
    """根据画像给出结论。返回 dict：small、cycle_years、notes、na_items、pia_needed。"""
    notes = []
    people = int(p.get("people") or 0)
    small = people < SMALL_LIMIT
    res = {"small": small, "cycle_years": AUDIT_CYCLE_YEARS, "audit_exempt": False,
           "notes": notes, "na_items": [], "pia_needed": []}
    if not small:
        notes.append("处理 %d 人，已达到 10 万人，不属于第二条所称小型个人信息处理者，不能用第25号令的简便方式；"
                     "合规审计按《个人信息保护合规审计管理办法》（网信办令第18号）办理%s。"
                     % (people, "，超过1000万人的至少每两年一次" if people > 10000000 else ""))
    else:
        notes.append("处理 %d 人，不满 10 万人，属于小型个人信息处理者（第二条），可用附件自查表的简便方式，"
                     "至少每五年一次、自查表保存至少五年（第十三条）；影响评估表保存至少三年（第十四条）。" % people)
    if small and p.get("platform_only"):
        if p.get("platform_audited"):
            res["audit_exempt"] = True
            notes.append("只依托网络平台经营且满足第八条三个条件，平台已做的合规审计、影响评估覆盖你的活动的，"
                         "可以不再重复开展（第八条第二款）。建议保留平台规则截图和你的遵守声明作为证明。")
        else:
            notes.append("满足第八条条件可以不再制定处理规则、履行告知义务；但平台是否已做审计和影响评估没确认，"
                         "确认前仍按自查表做。超出平台规则范围处理的，要自己另行制定规则并审计（第八条第三款）。")
    if small and p.get("certified"):
        res["audit_exempt"] = True
        notes.append("持有效期内的个人信息保护认证，认证有效期内可以免予开展合规审计（第十七条第二款）；影响评估不免。")
    if p.get("minors") or p.get("under14"):
        res["cycle_years"] = MINOR_CYCLE_YEARS
        res["audit_exempt"] = False
        notes.append("处理未成年人个人信息：第十三条第二款规定法律、行政法规另有规定的从其规定——"
                     "《未成年人网络保护条例》第三十七条要求每年对处理未成年人个人信息的情况开展合规审计，并将审计情况及时报告网信等部门。"
                     "所以这部分是每年一次，不是五年。")
    if p.get("under14"):
        notes.append("处理不满14周岁未成年人个人信息，要制定专门的个人信息处理规则（第四条第三款），"
                     "且不满14周岁的个人信息属于敏感个人信息。")
    for key, _qtext, typ, items in PROFILE_QUESTIONS:
        if typ == "bool" and items and not p.get(key):
            res["na_items"].extend(items)
    sensitive = p.get("sensitive") or p.get("under14")
    if not sensitive:
        res["na_items"].append(12)
    if sensitive:
        res["pia_needed"].append(1)
    if p.get("auto_decision"):
        res["pia_needed"].append(2)
    if p.get("entrust") or p.get("provide") or p.get("publish"):
        res["pia_needed"].append(3)
    if p.get("crossborder"):
        res["pia_needed"].append(4)
    if not res["pia_needed"]:
        notes.append("按画像没有触发个保法第五十五条的影响评估情形，附件2可全部填“不适用”（第5类“其他重大影响”请自行判断）。")
    if p.get("crossborder"):
        notes.append("有向境外提供个人信息：用 `crossborder` 子命令按第十条算要不要评估、标准合同。")
    if p.get("sensitive") and small:
        notes.append("处理敏感个人信息要在处理规则里写明必要性和对个人权益的影响，并取得单独同意（第七条）；"
                     "不能用第六条“只公开规则即告知”的简便方式。")
    res["na_items"] = sorted(set(res["na_items"]))
    return res


def crossborder_verdict(nonsensitive=0, sensitive=0, ciio=False, necessity=None, important=False):
    """按第25号令第十条 + 附件1第14项判断向境外提供个人信息的路径。

    nonsensitive/sensitive：自当年1月1日起累计向境外提供的人数；necessity：第十条（一）～（四）的情形编号或 None。
    返回 (路径, 说明列表)。路径：exempt / contract_or_cert / assessment
    """
    notes = []
    if important:
        notes.append("涉及重要数据：第十条第二款明确免予情形不包括重要数据，按数据出境安全评估办理。")
        return "assessment", notes
    if ciio:
        notes.append("关键信息基础设施运营者向境外提供个人信息，应经国家网信部门组织的安全评估（附件1第14项（一））。")
        return "assessment", notes
    if necessity:
        names = {1: "订立、履行个人作为一方当事人的合同（跨境购物、寄递、汇款、支付、开户、机票酒店、签证、考试等）",
                 2: "依法实施跨境人力资源管理", 3: "紧急情况下保护自然人生命健康和财产安全",
                 4: "履行法定职责或者法定义务"}
        notes.append("属于第十条第一款第（%s）项“%s”，确需提供的，免予申报安全评估、订立标准合同、认证。"
                     % ("一二三四"[int(necessity) - 1], names.get(int(necessity), "")))
        notes.append("仍要履行告知、取得单独同意等义务（第十条第三款）。")
        return "exempt", notes
    if sensitive == 0 and nonsensitive < 100000:
        notes.append("当年累计向境外提供不满10万人个人信息且不含敏感个人信息，免予申报安全评估、订立标准合同、认证（第十条第一款第（五）项）。")
        notes.append("仍要履行告知、取得单独同意等义务（第十条第三款）。")
        return "exempt", notes
    if sensitive >= 10000 or nonsensitive >= 1000000:
        notes.append("当年累计向境外提供100万人以上个人信息或1万人以上敏感个人信息，应经国家网信部门组织的安全评估（附件1第14项（二））；"
                     "小型处理者可由所在地省级网信部门形成评估结论建议报国家网信部门核准（第十条第四款）。")
        return "assessment", notes
    notes.append("当年累计向境外提供 %d 人个人信息（不含敏感）、%d 人敏感个人信息：应通过个人信息保护认证，"
                 "或与境外接收方订立标准合同并向所在地省级网信部门备案（附件1第14项（三））。" % (nonsensitive, sensitive))
    if sensitive:
        notes.append("注意：哪怕只有 1 人敏感个人信息，也不适用第十条第（五）项的“不满10万人”免予情形。")
    return "contract_or_cert", notes


# ---------------------------------------------------------------------------
# 生成底稿
# ---------------------------------------------------------------------------

def _wrap_comment(text, prefix, width=46):
    out, cur = [], ""
    for ch in text:
        cur += ch
        if len(cur) >= width:
            out.append(prefix + cur)
            cur = ""
    if cur:
        out.append(prefix + cur)
    return out


def make_sheet(profile=None, org="", today=None):
    profile = profile or {}
    today = today or _dt.date.today()
    v = scope_verdict(profile) if profile else None
    na = set(v["na_items"]) if v else set()
    L = []
    L.append("# pi-audit-selfcheck 工作底稿 v%s" % __version__)
    L.append("# 依据：网信办、公安部令第25号附件1《小型个人信息处理者个人信息保护合规审计自查表》、附件2《影响评估表》")
    L.append("# 原文：%s" % SOURCE_URL)
    L.append("# 填法：status 填 合规 / 不合规 / 不适用；subs 每个子项填 是 / 否 / 不适用（可只填 status）；")
    L.append("#       不合规必须写 note（不合规及整改情况说明）和 fix_due（整改期限）；evidence 写证明材料放在哪。")
    L.append("# 填完运行：python pi_audit.py check 本文件；然后 render 导出底稿，打印签字，原件和本文件一起保存至少五年。")
    L.append("")
    L.append("meta:")
    L.append("  org: %s              # 个人信息处理者名称或者姓名" % q(org))
    L.append("  people: %s           # 处理个人信息的人数（不满10万才是小型处理者）" % q(profile.get("people", 0)))
    L.append("  period: %s           # 本次审计覆盖期间，如 2026-09-01 至 2026-12-31" % q(""))
    L.append("  auditor: %s          # 合规审计负责人" % q(""))
    L.append("  signed_date: %s      # 签字日期 YYYY-MM-DD；填了才算完成，到期提醒从这天算" % q(""))
    L.append("  remarks: %s          # 备注：其他需说明的情况及证明材料（可另附页）" % q(""))
    L.append("  created: %s" % q(today.isoformat()))
    L.append("profile:")
    for key, qtext, typ, _items in PROFILE_QUESTIONS:
        val = profile.get(key, 0 if typ == "int" else False)
        L.append("  %s: %s" % (key, q(val)))
    L.append("")
    L.append("audit:")
    for it in AUDIT_ITEMS:
        L.append("  - no: %d" % it["no"])
        L.extend(_wrap_comment(it["title"], "    # "))
        for s in it["subs"]:
            L.extend(_wrap_comment("（%s）%s" % (s["id"], s["text"]), "    #   "))
        if it["no"] in NEGATIVE_ITEMS:
            L.append("    # 注意：本项子项问的是“是否存在违法违规行为”，答“否”才是合规。")
        pre = it["no"] in na
        L.append("    status: %s" % q("不适用" if pre else ""))
        if it["subs"]:
            L.append("    subs:")
            for s in it["subs"]:
                L.append("      %s: %s" % (s["id"], q("不适用" if pre else "")))
        L.append("    note: %s" % q("按画像预填：本单位无此类处理活动（如有请改）" if pre else ""))
        L.append("    fix_due: \"\"")
        L.append("    evidence: \"\"")
    L.append("")
    L.append("pia_meta:")
    L.append("  assessor: \"\"        # 影响评估负责人")
    L.append("  signed_date: \"\"     # 签字日期 YYYY-MM-DD；影响评估表保存至少三年")
    L.append("pia:")
    need = set(v["pia_needed"]) if v else None
    for s in PIA_SITUATIONS:
        L.append("  - situation: %d     # %s" % (s["no"], s["name"]))
        pre_na = need is not None and s["no"] not in need and s["no"] != 5
        for key, text, opts in PIA_QUESTIONS:
            L.append("    %s: %s       # %s（%s）" % (key, q("不适用" if pre_na else ""), text, " / ".join(opts)))
        L.append("    remark: %s       # 如有影响，说明影响程度、安全风险和采取的保护措施"
                 % q("按画像预填：无此类处理活动" if pre_na else ""))
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------

def _norm(v):
    return "" if v is None else str(v).strip()


def check_sheet(sheet):
    """返回 (errors, warnings)。"""
    errs, warns = [], []
    if not isinstance(sheet, dict):
        return ["底稿顶层应是映射"], []
    meta = sheet.get("meta") or {}
    prof = sheet.get("profile") or {}
    audit = sheet.get("audit") or []
    by_no = {}
    for a in audit:
        if isinstance(a, dict) and "no" in a:
            try:
                by_no[int(a["no"])] = a
            except (TypeError, ValueError):
                errs.append("audit 里有一项 no 不是数字：%r" % a.get("no"))
    if not _norm(meta.get("org")):
        errs.append("meta.org 没填（处理者名称或者姓名）")
    people = meta.get("people") or prof.get("people") or 0
    try:
        people = int(people)
    except (TypeError, ValueError):
        errs.append("meta.people 应是整数")
        people = 0
    if people >= SMALL_LIMIT:
        errs.append("处理人数 %d 已达 10 万，不属于小型处理者，不能用本自查表的简便方式（第二条）" % people)
    if people <= 0:
        warns.append("meta.people 没填或为 0；人数决定能不能用简便方式，建议写上估算值和口径")
    for it in AUDIT_ITEMS:
        n = it["no"]
        a = by_no.get(n)
        if a is None:
            errs.append("第%d项：底稿里缺这一项" % n)
            continue
        st = _norm(a.get("status"))
        if st not in STATUS:
            errs.append("第%d项：status 应为 合规/不合规/不适用，现在是“%s”" % (n, st))
            continue
        subs = a.get("subs") or {}
        if not isinstance(subs, dict):
            errs.append("第%d项：subs 应是映射" % n)
            subs = {}
        bad_ans = "是" if n in NEGATIVE_ITEMS else "否"
        sub_vals = {}
        for s in it["subs"]:
            sv = _norm(subs.get(s["id"]))
            if sv and sv not in SUB_ANS:
                errs.append("第%d项（%s）：应填 是/否/不适用，现在是“%s”" % (n, s["id"], sv))
            sub_vals[s["id"]] = sv
        for k in subs:
            if k not in sub_vals:
                warns.append("第%d项：subs 里有原文没有的子项“%s”" % (n, k))
        filled = [x for x in sub_vals.values() if x]
        bad = [k for k, x in sub_vals.items() if x == bad_ans]
        note = _norm(a.get("note"))
        if st == "合规":
            if bad:
                errs.append("第%d项：结论是“合规”，但子项（%s）答“%s”，前后矛盾" % (n, "、".join(bad), bad_ans))
            if it["subs"] and filled and len(filled) < len(it["subs"]):
                warns.append("第%d项：子项只填了 %d/%d 个" % (n, len(filled), len(it["subs"])))
            if not _norm(a.get("evidence")):
                warns.append("第%d项：合规但没写证明材料（evidence），抽查时拿不出东西" % n)
        elif st == "不合规":
            if not note:
                errs.append("第%d项：不合规必须写 note（不合规及整改情况说明）" % n)
            if not parse_date(a.get("fix_due")):
                errs.append("第%d项：不合规要写 fix_due 整改期限（YYYY-MM-DD）" % n)
            if it["subs"] and filled and not bad:
                warns.append("第%d项：结论是“不合规”，但没有任何子项答“%s”，请标出是哪一条" % (n, bad_ans))
        else:  # 不适用
            if not note:
                warns.append("第%d项：不适用建议在 note 写一句原因" % n)
            yes_like = [k for k, x in sub_vals.items() if x in ("是", "否")]
            if yes_like:
                warns.append("第%d项：结论“不适用”，但子项（%s）填了是/否" % (n, "、".join(yes_like)))
    # 画像与审计项一致性
    for key, _qt, typ, items in PROFILE_QUESTIONS:
        if typ != "bool" or not items:
            continue
        for n in items:
            a = by_no.get(n) or {}
            if prof.get(key) and _norm(a.get("status")) == "不适用":
                errs.append("第%d项：画像 %s=是，但这项填了“不适用”" % (n, key))
    if (prof.get("minors") or prof.get("under14")):
        warns.append("处理未成年人个人信息：《未成年人网络保护条例》第三十七条要求每年审计并报告网信等部门，到期按 1 年算")
    # 影响评估一致性：审计项适用 → 对应情形应做影响评估
    pia = {int(x.get("situation")): x for x in (sheet.get("pia") or []) if isinstance(x, dict) and x.get("situation") is not None}
    trig = {1: [12], 2: [8], 3: [5, 7, 9], 4: [14]}
    for sno, items in trig.items():
        used = [n for n in items if _norm((by_no.get(n) or {}).get("status")) in ("合规", "不合规")]
        p = pia.get(sno)
        if p is None:
            errs.append("影响评估表缺第%d类情形" % sno)
            continue
        q1, q2, q3 = (_norm(p.get(k)) for k in ("q1", "q2", "q3"))
        for k, val, opts in (("q1", q1, PIA_Q1), ("q2", q2, PIA_Q2), ("q3", q3, PIA_Q3)):
            if val not in opts:
                errs.append("影响评估第%d类：%s 应为 %s，现在是“%s”" % (sno, k, "/".join(opts), val))
        if used and "不适用" in (q1, q3):
            errs.append("影响评估第%d类（%s）：审计第%s项适用，说明有这类处理活动，影响评估不能填“不适用”（个保法第五十五条）"
                        % (sno, PIA_SITUATIONS[sno - 1]["name"], "、".join(map(str, used))))
        if q2 == "有影响" and not _norm(p.get("remark")):
            errs.append("影响评估第%d类：有影响时要在 remark 说明影响程度、安全风险和保护措施" % sno)
        if q1 == "否" or q3 == "否":
            warns.append("影响评估第%d类：答了“否”（不合法正当必要或措施不足），对应处理活动应先整改再开展" % sno)
    p5 = pia.get(5)
    if p5 is None:
        errs.append("影响评估表缺第5类情形")
    else:
        for k, opts in (("q1", PIA_Q1), ("q2", PIA_Q2), ("q3", PIA_Q3)):
            if _norm(p5.get(k)) not in opts:
                errs.append("影响评估第5类：%s 应为 %s" % (k, "/".join(opts)))
    a22 = _norm((by_no.get(22) or {}).get("status"))
    any_pia = any(_norm((pia.get(s) or {}).get("q1")) in ("是", "否") for s in range(1, 6))
    if any_pia and a22 == "不适用":
        errs.append("第22项（影响评估开展情况）：影响评估表里有适用的情形，这项不能填“不适用”")
    # 签字
    sd = meta.get("signed_date")
    if not _norm(meta.get("auditor")):
        warns.append("meta.auditor 没填（合规审计负责人）")
    if not _norm(sd):
        warns.append("meta.signed_date 没填：还没签字，到期提醒不会把它算作已完成")
    elif not parse_date(sd):
        errs.append("meta.signed_date 日期格式不对，应为 YYYY-MM-DD")
    pm = sheet.get("pia_meta") or {}
    if _norm(pm.get("signed_date")) and not parse_date(pm.get("signed_date")):
        errs.append("pia_meta.signed_date 日期格式不对")
    return errs, warns


# ---------------------------------------------------------------------------
# 到期计算
# ---------------------------------------------------------------------------

def sheet_dates(sheet):
    meta = sheet.get("meta") or {}
    prof = sheet.get("profile") or {}
    signed = parse_date(meta.get("signed_date"))
    pia_signed = parse_date((sheet.get("pia_meta") or {}).get("signed_date")) or signed
    cycle = MINOR_CYCLE_YEARS if (prof.get("minors") or prof.get("under14")) else AUDIT_CYCLE_YEARS
    out = {"signed": signed, "cycle_years": cycle, "next_due": None, "keep_audit_until": None,
           "keep_pia_until": None, "pia_signed": pia_signed}
    if signed:
        out["next_due"] = add_years(signed, cycle)
        out["keep_audit_until"] = add_years(signed, AUDIT_KEEP_YEARS)
    if pia_signed:
        out["keep_pia_until"] = add_years(pia_signed, PIA_KEEP_YEARS)
    return out


def due_report(paths, today=None, warn_days=90):
    """扫描底稿，返回 (退出码, 文本行)。0=正常 1=快到期 2=已过期或从没做过。"""
    today = today or _dt.date.today()
    files = []
    for p in paths:
        if os.path.isdir(p):
            for fn in sorted(os.listdir(p)):
                if fn.lower().endswith((".yaml", ".yml", ".json")):
                    files.append(os.path.join(p, fn))
        else:
            files.append(p)
    lines, latest, latest_file = [], None, None
    keeps = []
    for f in files:
        try:
            sh = load_sheet(f)
        except (OSError, ValueError) as e:
            lines.append("  跳过 %s：%s" % (f, e))
            continue
        if not isinstance(sh, dict) or "audit" not in sh:
            continue
        d = sheet_dates(sh)
        org = _norm((sh.get("meta") or {}).get("org")) or "?"
        if not d["signed"]:
            lines.append("  %s（%s）：未签字，不计入" % (f, org))
            continue
        lines.append("  %s（%s）：%s 签字；审计表保存到 %s；影响评估表保存到 %s"
                     % (f, org, d["signed"], d["keep_audit_until"], d["keep_pia_until"]))
        keeps.append((d["keep_audit_until"], f, "审计自查表"))
        if latest is None or d["signed"] > latest["signed"]:
            latest, latest_file = d, f
    code = 0
    head = []
    if latest is None:
        head.append("没有找到已签字的合规审计自查表：小型处理者第25号令 2026-09-01 施行，应尽快做第一次。")
        code = 2
    else:
        left = (latest["next_due"] - today).days
        head.append("最近一次：%s（%s），周期 %d 年，下次最迟 %s，还有 %d 天。"
                    % (latest["signed"], latest_file, latest["cycle_years"], latest["next_due"], left))
        if left < 0:
            head.append("已过期 %d 天！" % -left)
            code = 2
        elif left <= warn_days:
            head.append("进入提醒期（%d 天内）。" % warn_days)
            code = 1
    for until, f, kind in keeps:
        if until and until < today:
            lines.append("  提示：%s 的%s保存期已到 %s，可按你的制度归档或处置（法定最低期限已满）" % (f, kind, until))
    return code, head + lines


# ---------------------------------------------------------------------------
# 导出
# ---------------------------------------------------------------------------

def _box(sel, opts):
    return "　".join(("☑" if sel == o else "☐") + o for o in opts)


def render_markdown(sheet):
    meta = sheet.get("meta") or {}
    pm = sheet.get("pia_meta") or {}
    by_no = {int(a["no"]): a for a in (sheet.get("audit") or []) if isinstance(a, dict) and a.get("no") is not None}
    d = sheet_dates(sheet)
    errs, warns = check_sheet(sheet)
    L = ["# 小型个人信息处理者个人信息保护合规审计自查表", ""]
    L.append("- 处理者：%s" % (_norm(meta.get("org")) or "（未填）"))
    L.append("- 处理个人信息人数：%s" % _norm(meta.get("people")))
    L.append("- 审计期间：%s" % (_norm(meta.get("period")) or "（未填）"))
    L.append("- 依据：网信办、公安部令第25号附件1（%s）" % SOURCE_URL)
    if d["next_due"]:
        L.append("- 下次审计最迟：%s（周期 %d 年）；本表至少保存到 %s" % (d["next_due"], d["cycle_years"], d["keep_audit_until"]))
    if errs:
        L.append("- **校验未通过（%d 处），本底稿不完整**" % len(errs))
    L.append("")
    L.append("| 序号 | 合规审计事项 | 合规情况自查 | 不合规及整改情况说明 |")
    L.append("|---|---|---|---|")
    for it in AUDIT_ITEMS:
        a = by_no.get(it["no"], {})
        subs = a.get("subs") or {}
        txt = it["title"] + "".join("<br>（%s）%s%s" % (s["id"], s["text"],
                                    ("【%s】" % _norm(subs.get(s["id"]))) if _norm(subs.get(s["id"])) else "")
                                    for s in it["subs"])
        note = _norm(a.get("note"))
        if _norm(a.get("fix_due")):
            note += "（整改期限 %s）" % _norm(a.get("fix_due"))
        if _norm(a.get("evidence")):
            note += "<br>证明材料：%s" % _norm(a.get("evidence"))
        L.append("| %d | %s | %s | %s |" % (it["no"], txt.replace("|", "｜"), _box(_norm(a.get("status")), STATUS),
                                           note.replace("|", "｜").replace("\n", "<br>")))
    L.append("")
    L.append("备注：%s" % (_norm(meta.get("remarks")) or "（无）"))
    L.append("")
    L.append("本人已对上述事项进行了合规审计，并如实填写合规审计情况，如有不实，承担相应法律责任。")
    L.append("")
    L.append("合规审计负责人签字：%s　　日期：%s" % (_norm(meta.get("auditor")), _norm(meta.get("signed_date"))))
    L.append("")
    fixes = [(it["no"], by_no.get(it["no"], {})) for it in AUDIT_ITEMS
             if _norm(by_no.get(it["no"], {}).get("status")) == "不合规"]
    if fixes:
        L.append("## 整改清单")
        L.append("")
        L.append("| 序号 | 问题与整改 | 期限 |")
        L.append("|---|---|---|")
        for n, a in sorted(fixes, key=lambda x: _norm(x[1].get("fix_due")) or "9999"):
            L.append("| %d | %s | %s |" % (n, _norm(a.get("note")).replace("|", "｜").replace("\n", "<br>"), _norm(a.get("fix_due"))))
        L.append("")
    L.append("# 小型个人信息处理者个人信息保护影响评估表")
    L.append("")
    L.append("| 序号 | 影响评估情形 | 影响评估内容 | 影响评估结论 | 备注 |")
    L.append("|---|---|---|---|---|")
    pia = {int(x.get("situation")): x for x in (sheet.get("pia") or []) if isinstance(x, dict) and x.get("situation") is not None}
    for s in PIA_SITUATIONS:
        p = pia.get(s["no"], {})
        for i, (key, text, opts) in enumerate(PIA_QUESTIONS):
            L.append("| %s | %s | %s | %s | %s |" % (s["no"] if i == 0 else "", s["name"] if i == 0 else "", text,
                                                  _box(_norm(p.get(key)), opts),
                                                  _norm(p.get("remark")).replace("|", "｜") if i == 0 else ""))
    L.append("")
    L.append("本人已对上述事项进行了影响评估，并如实填写影响评估情况，如有不实，承担相应法律责任。")
    L.append("")
    L.append("影响评估负责人签字：%s　　日期：%s" % (_norm(pm.get("assessor")), _norm(pm.get("signed_date"))))
    if d["keep_pia_until"]:
        L.append("")
        L.append("（影响评估表至少保存到 %s，第十四条）" % d["keep_pia_until"])
    L.append("")
    L.append("<sub>由 pi-audit-selfcheck v%s 生成；条目为第25号令附件原文，不是法律意见。</sub>" % __version__)
    return "\n".join(L) + "\n"


def render_html(sheet):
    e = html.escape
    meta = sheet.get("meta") or {}
    pm = sheet.get("pia_meta") or {}
    by_no = {int(a["no"]): a for a in (sheet.get("audit") or []) if isinstance(a, dict) and a.get("no") is not None}
    d = sheet_dates(sheet)
    errs, _w = check_sheet(sheet)
    css = ("body{font-family:'SimSun','Songti SC',serif;max-width:1000px;margin:20px auto;font-size:14px;line-height:1.6}"
           "h1{font-size:20px;text-align:center}table{border-collapse:collapse;width:100%;margin:10px 0}"
           "td,th{border:1px solid #000;padding:4px 6px;vertical-align:top}th{background:#eee}"
           ".c{text-align:center;white-space:nowrap}.warn{color:#b00;font-weight:bold}.sub{color:#555}"
           ".ans{color:#06c}@media print{.noprint{display:none}h1{page-break-before:always}h1:first-of-type{page-break-before:avoid}}")
    H = ["<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>合规审计自查表 - %s</title><style>%s</style></head><body>"
         % (e(_norm(meta.get("org"))), css)]
    H.append("<h1>小型个人信息处理者个人信息保护合规审计自查表</h1>")
    H.append("<p>处理者：%s　　处理人数：%s　　审计期间：%s</p>" % (e(_norm(meta.get("org"))), e(_norm(meta.get("people"))), e(_norm(meta.get("period")))))
    if errs:
        H.append("<p class='warn noprint'>校验未通过 %d 处：%s</p>" % (len(errs), e("；".join(errs[:8]))))
    H.append("<table><tr><th>序号</th><th>合规审计事项</th><th>合规情况自查</th><th>不合规及整改情况说明</th></tr>")
    for it in AUDIT_ITEMS:
        a = by_no.get(it["no"], {})
        subs = a.get("subs") or {}
        body = e(it["title"]) + "".join(
            "<br><span class='sub'>（%s）%s</span>%s" % (s["id"], e(s["text"]),
                                                        (" <span class='ans'>【%s】</span>" % e(_norm(subs.get(s["id"])))) if _norm(subs.get(s["id"])) else "")
            for s in it["subs"])
        st = _norm(a.get("status"))
        box = "<br>".join(("☑" if st == o else "☐") + o for o in STATUS)
        note = e(_norm(a.get("note"))).replace("\n", "<br>")
        if _norm(a.get("fix_due")):
            note += "<br>整改期限：%s" % e(_norm(a.get("fix_due")))
        if _norm(a.get("evidence")):
            note += "<br>证明材料：%s" % e(_norm(a.get("evidence")))
        H.append("<tr><td class='c'>%d</td><td>%s</td><td class='c'>%s</td><td>%s</td></tr>" % (it["no"], body, box, note))
    H.append("<tr><td colspan='4'>备注：其他需说明的情况及证明材料（可另附页）<br>%s</td></tr>" % e(_norm(meta.get("remarks"))).replace("\n", "<br>"))
    H.append("<tr><td colspan='4'>本人已对上述事项进行了合规审计，并如实填写合规审计情况，如有不实，承担相应法律责任。<br><br>"
             "合规审计负责人签字：%s　　　　日期：%s</td></tr></table>" % (e(_norm(meta.get("auditor"))), e(_norm(meta.get("signed_date")))))
    if d["next_due"]:
        H.append("<p class='noprint'>下次审计最迟 %s（周期 %d 年）；本表至少保存到 %s。</p>" % (d["next_due"], d["cycle_years"], d["keep_audit_until"]))
    H.append("<h1>小型个人信息处理者个人信息保护影响评估表</h1>")
    H.append("<table><tr><th>序号</th><th>影响评估情形</th><th>影响评估内容</th><th>影响评估结论</th><th>备注（如有影响，请说明影响程度、安全风险和采取的保护措施）</th></tr>")
    pia = {int(x.get("situation")): x for x in (sheet.get("pia") or []) if isinstance(x, dict) and x.get("situation") is not None}
    for s in PIA_SITUATIONS:
        p = pia.get(s["no"], {})
        for i, (key, text, opts) in enumerate(PIA_QUESTIONS):
            row = "<tr>"
            if i == 0:
                row += "<td class='c' rowspan='3'>%d</td><td rowspan='3'>%s</td>" % (s["no"], e(s["name"]))
            row += "<td>%s</td><td class='c'>%s</td>" % (e(text), "　".join(("☑" if _norm(p.get(key)) == o else "☐") + o for o in opts))
            if i == 0:
                row += "<td rowspan='3'>%s</td>" % e(_norm(p.get("remark"))).replace("\n", "<br>")
            H.append(row + "</tr>")
    H.append("<tr><td colspan='5'>本人已对上述事项进行了影响评估，并如实填写影响评估情况，如有不实，承担相应法律责任。<br><br>"
             "影响评估负责人签字：%s　　　　日期：%s</td></tr></table>" % (e(_norm(pm.get("assessor"))), e(_norm(pm.get("signed_date")))))
    H.append("<p class='noprint' style='color:#888;font-size:12px'>由 pi-audit-selfcheck v%s 生成。条目为网信办、公安部令第25号附件原文"
             "（<a href='%s'>来源</a>），不是法律意见。</p></body></html>" % (__version__, SOURCE_URL))
    return "\n".join(H) + "\n"


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------

def _ask_bool(prompt, inp, out):
    while True:
        out.write(prompt + " [y/n]: ")
        out.flush()
        a = inp.readline()
        if not a:
            return False
        a = a.strip().lower()
        if a in ("y", "yes", "是", "1", "有"):
            return True
        if a in ("n", "no", "否", "0", "无", "没有", ""):
            return False


def interactive_profile(inp=sys.stdin, out=sys.stdout):
    p = {}
    for key, qtext, typ, _items in PROFILE_QUESTIONS:
        if key == "platform_audited" and not p.get("platform_only"):
            p[key] = False
            continue
        if key == "under14" and not p.get("minors"):
            p[key] = False
            continue
        if typ == "int":
            while True:
                out.write(qtext + "：")
                out.flush()
                a = inp.readline()
                if not a:
                    p[key] = 0
                    break
                a = a.strip().replace(",", "").replace("，", "")
                m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(万)?", a)
                if m:
                    p[key] = int(float(m.group(1)) * (10000 if m.group(2) else 1))
                    break
                out.write("请输入数字，如 3200 或 2.5万\n")
        else:
            p[key] = _ask_bool(qtext, inp, out)
    return p


def print_scope(p, out=sys.stdout):
    v = scope_verdict(p)
    out.write("\n== 结论 ==\n")
    for n in v["notes"]:
        out.write("- " + n + "\n")
    if v["audit_exempt"]:
        out.write("- 合规审计：可以免予（见上）；仍建议留存依据。\n")
    else:
        out.write("- 合规审计：每 %d 年至少一次。\n" % v["cycle_years"])
    if v["na_items"]:
        out.write("- 按画像可预填“不适用”的审计项：第%s项\n" % "、".join(map(str, v["na_items"])))
    if v["pia_needed"]:
        out.write("- 需要做影响评估的情形：%s\n" % "；".join(PIA_SITUATIONS[i - 1]["name"] for i in v["pia_needed"]))
    out.write("\n不是法律意见；拿不准的条目对照原文：%s\n" % SOURCE_URL)
    return v


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pi_audit.py", description="小型个人信息处理者个保合规审计自查表（第25号令）")
    ap.add_argument("--version", action="version", version=__version__)
    sp = ap.add_subparsers(dest="cmd")

    s = sp.add_parser("scope", help="回答问题，判断适用范围（交互式；或 --profile 读 JSON）")
    s.add_argument("--profile", help="画像 JSON 文件")
    s.add_argument("--save", help="把回答存成画像 JSON")

    s = sp.add_parser("init", help="生成填表底稿 YAML")
    s.add_argument("out")
    s.add_argument("--profile", help="画像 JSON（scope --save 生成），用来预填不适用项")
    s.add_argument("--org", default="")
    s.add_argument("--force", action="store_true")

    s = sp.add_parser("check", help="校验底稿")
    s.add_argument("sheet")
    s.add_argument("--strict", action="store_true", help="有提醒也返回非 0")

    s = sp.add_parser("render", help="导出 Markdown / HTML 底稿")
    s.add_argument("sheet")
    s.add_argument("--md", help="Markdown 输出路径（默认同名 .md）")
    s.add_argument("--html", help="HTML 输出路径（默认同名 .html）")

    s = sp.add_parser("due", help="到期提醒：扫描已签字底稿（文件或目录）")
    s.add_argument("paths", nargs="+")
    s.add_argument("--warn-days", type=int, default=90)
    s.add_argument("--today", help="假定今天（YYYY-MM-DD），测试用")

    s = sp.add_parser("crossborder", help="按第十条判断向境外提供个人信息的路径")
    s.add_argument("--people", type=int, default=0, help="当年1月1日起累计向境外提供的人数（不含敏感）")
    s.add_argument("--sensitive", type=int, default=0, help="其中敏感个人信息人数")
    s.add_argument("--ciio", action="store_true", help="关键信息基础设施运营者")
    s.add_argument("--necessity", type=int, choices=[1, 2, 3, 4], help="第十条（一）合同（二）人力资源（三）紧急（四）法定义务")
    s.add_argument("--important-data", action="store_true", help="涉及重要数据")

    s = sp.add_parser("items", help="打印附件1条目原文")
    s.add_argument("--json", action="store_true")

    a = ap.parse_args(argv)
    out = sys.stdout
    if a.cmd == "scope":
        if a.profile:
            with open(a.profile, encoding="utf-8-sig") as f:
                p = json.load(f)
        else:
            out.write("回答下面的问题（y/n），用于判断能不能用第25号令的简便方式。\n\n")
            p = interactive_profile()
        print_scope(p, out)
        if a.save:
            with open(a.save, "w", encoding="utf-8") as f:
                json.dump(p, f, ensure_ascii=False, indent=2)
            out.write("画像已存到 %s；下一步：python pi_audit.py init audit.yaml --profile %s\n" % (a.save, a.save))
        return 0
    if a.cmd == "init":
        if os.path.exists(a.out) and not a.force:
            out.write("%s 已存在，加 --force 覆盖\n" % a.out)
            return 1
        p = None
        if a.profile:
            with open(a.profile, encoding="utf-8-sig") as f:
                p = json.load(f)
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(make_sheet(p, a.org))
        out.write("已生成 %s（24 项审计 + 5 类影响评估）。填完运行：python pi_audit.py check %s\n" % (a.out, a.out))
        return 0
    if a.cmd == "check":
        try:
            sh = load_sheet(a.sheet)
        except (OSError, ValueError) as ex:
            out.write("读取失败：%s\n" % ex)
            return 2
        errs, warns = check_sheet(sh)
        for x in errs:
            out.write("错误  " + x + "\n")
        for x in warns:
            out.write("提醒  " + x + "\n")
        st = {}
        for it in sh.get("audit") or []:
            if isinstance(it, dict):
                k = _norm(it.get("status")) or "未填"
                st[k] = st.get(k, 0) + 1
        out.write("统计：%s；错误 %d，提醒 %d\n" % ("，".join("%s %d" % kv for kv in sorted(st.items())), len(errs), len(warns)))
        if not errs:
            d = sheet_dates(sh)
            if d["next_due"]:
                out.write("通过。下次审计最迟 %s；自查表保存到 %s；影响评估表保存到 %s\n"
                          % (d["next_due"], d["keep_audit_until"], d["keep_pia_until"]))
            else:
                out.write("通过（尚未签字）。\n")
        return 1 if errs or (a.strict and warns) else 0
    if a.cmd == "render":
        try:
            sh = load_sheet(a.sheet)
        except (OSError, ValueError) as ex:
            out.write("读取失败：%s\n" % ex)
            return 2
        base = os.path.splitext(a.sheet)[0]
        md, hp = a.md or base + ".md", a.html or base + ".html"
        with open(md, "w", encoding="utf-8") as f:
            f.write(render_markdown(sh))
        with open(hp, "w", encoding="utf-8") as f:
            f.write(render_html(sh))
        errs, _w = check_sheet(sh)
        out.write("已导出 %s 和 %s%s\n" % (md, hp, "（注意：校验有 %d 处错误，底稿不完整）" % len(errs) if errs else ""))
        return 0
    if a.cmd == "due":
        today = parse_date(a.today) if a.today else None
        code, lines = due_report(a.paths, today, a.warn_days)
        out.write("\n".join(lines) + "\n")
        return code
    if a.cmd == "crossborder":
        path, notes = crossborder_verdict(a.people, a.sensitive, a.ciio, a.necessity, a.important_data)
        label = {"exempt": "免予申报安全评估、订立标准合同、认证", "contract_or_cert": "标准合同备案 或 个人信息保护认证",
                 "assessment": "数据出境安全评估"}[path]
        out.write("结论：%s\n" % label)
        for n in notes:
            out.write("- " + n + "\n")
        out.write("另：涉及的处理活动要做影响评估（附件2第4类），审计第14项按实际填。\n")
        return 0
    if a.cmd == "items":
        if a.json:
            json.dump({"audit": AUDIT_ITEMS, "pia": {"situations": PIA_SITUATIONS,
                                                     "questions": [x[:2] for x in PIA_QUESTIONS]}},
                      out, ensure_ascii=False, indent=1)
            out.write("\n")
            return 0
        for it in AUDIT_ITEMS:
            out.write("%d. %s\n" % (it["no"], it["title"]))
            for s_ in it["subs"]:
                out.write("   （%s）%s\n" % (s_["id"], s_["text"]))
        out.write("\n共 %d 项、%d 个子项。来源：%s\n" % (len(AUDIT_ITEMS), sum(len(i["subs"]) for i in AUDIT_ITEMS), ANNEX_URL))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    sys.exit(main())
