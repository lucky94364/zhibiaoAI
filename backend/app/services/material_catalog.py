"""Fixed common material-check catalog for tender requirement review.

Business intent
---------------
The solution engineer owns this catalog.  It contains the *common* description
of each material-check requirement, not the wording of one tender.  Every entry
therefore has a stable code, a standard description, the usual evidence and
matching terms; the current tender's values (years, grades, amounts, people)
still come from the published requirement and its source references.

Only entries whose matching terms occur in the current requirement text are
shown.  A catalog entry that is absent from a tender is not a "missing"
requirement: the reviewer should not be forced to explain every historical
template row.  The remaining published requirements are the second class,
"bid attention", and are projected read-only by requirement_board.py.

This module deliberately does not call an AI model.  WF01 remains responsible
for reading the tender; this catalog is the deterministic, versioned reference
that decides which extracted requirements need material checking.  Keeping the
reference out of the model prompt makes the selection reproducible and makes a
catalog change reviewable by a human.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MaterialRequirement:
    """One common material-check requirement and its matching rules."""

    item_key: str
    catalog_code: str
    stage: str
    title: str
    standard_content: str
    evidence: tuple[str, ...]
    patterns: tuple[str, ...]
    use_conditions: bool = True
    evidence_keywords: tuple[str, ...] = ()
    excludes: tuple[str, ...] = ()


QUALIFICATION_CATALOG = (
    MaterialRequirement(
        "q01", "M-Q01", "qualification", "主体资格与营业执照",
        "在中华人民共和国境内依法注册或登记，具有独立法人资格（或对应主体资格），"
        "并持有有效的营业执照、事业单位法人证书、执业许可证或身份证明。",
        ("营业执照（企业）/事业单位法人证书/执业许可证/个体工商户营业执照/自然人身份证明（按主体类型）",),
        ("独立法人", "合法注册", "营业执照", "企业法人", "事业单位法人", "执业许可证",
         "独立承担民事责任", "个体工商户营业执照", "自然人.*身份证明"),
        evidence_keywords=("营业执照", "法人证书", "执业许可", "身份证明", "登记"),
    ),
    MaterialRequirement(
        "q02", "M-Q02", "qualification", "商业信誉与财务会计制度",
        "具有良好的商业信誉和健全的财务会计制度，按招标文件要求提供经审计的财务报告、"
        "银行资信证明或其他规定的财务证明材料。",
        ("经审计的财务报告/基本开户银行资信证明/个人信用报告（按主体类型和招标文件年限）",),
        ("商业信誉", "财务会计制度", "财务状况", "财务报告", "经审计", "资信证明", "银行征信"),
        evidence_keywords=("财务", "审计", "资信", "征信", "银行"),
    ),
    MaterialRequirement(
        "q03", "M-Q03", "qualification", "设备与专业技术能力",
        "具有履行合同所必需的设备和专业技术能力，按招标文件要求提供承诺函、"
        "自述材料或其他能力证明。",
        ("设备和专业技术能力承诺函/自述材料",),
        ("设备和专业技术", "专业技术能力", "履行合同所必需", "自述材料", "设备.*能力"),
        evidence_keywords=("设备", "专业", "自述", "承诺", "能力"),
    ),
    MaterialRequirement(
        "q04", "M-Q04", "qualification", "依法缴纳税收",
        "有依法缴纳税收的良好记录，提供招标文件规定期限内的缴税凭证、纳税证明或依法免税证明。",
        ("税务登记证明/缴税凭证/纳税证明/依法免税证明（按招标文件期限）",),
        ("缴纳税收", "缴税", "税收凭证", "纳税证明", "税务登记", "完税", "纳税记录"),
        evidence_keywords=("税", "纳税", "完税", "缴税", "免税"),
    ),
    MaterialRequirement(
        "q05", "M-Q05", "qualification", "依法缴纳社会保障资金",
        "有依法缴纳社会保障资金的良好记录，提供招标文件规定期限内的社保缴纳凭证、"
        "缴纳明细或依法免缴证明。",
        ("社保缴纳凭证/社保缴纳明细/依法免缴证明（按招标文件期限）",),
        ("社会保障", "社会保险", "社保", "缴纳社会保障资金", "社保缴纳"),
        evidence_keywords=("社保", "社会保障", "社会保险", "缴纳明细", "免缴"),
    ),
    MaterialRequirement(
        "q06", "M-Q06", "qualification", "无重大违法记录",
        "参加采购活动前规定年限内，在经营活动中没有重大违法记录，按招标文件要求提供声明或承诺函。",
        ("无重大违法记录声明/承诺函",),
        ("重大违法记录", "重大违法", "无重大违法"),
        evidence_keywords=("违法", "承诺", "声明"),
    ),
    MaterialRequirement(
        "q07", "M-Q07", "qualification", "失信被执行人",
        "未被列入失信被执行人名单，按招标文件要求提供声明、承诺及指定信用网站的查询截图。",
        ("无失信声明/承诺 + 信用中国或中国执行信息公开网查询截图（按招标文件指定网站和日期）",),
        ("失信被执行人", "执行信息公开网", "失信被执行"),
        evidence_keywords=("信用", "失信", "执行", "查询", "声明", "承诺"),
    ),
    MaterialRequirement(
        "q08", "M-Q08", "qualification", "重大税收违法",
        "未被列入重大税收违法案件当事人名单，按招标文件要求提供指定信用网站的查询截图。",
        ("信用中国查询截图（重大税收违法页面，按招标文件查询日期）",),
        ("重大税收违法", "税收违法案件", "重大税收违法失信"),
        evidence_keywords=("信用", "税收", "违法", "查询"),
    ),
    MaterialRequirement(
        "q09", "M-Q09", "qualification", "政府采购严重违法失信",
        "未被列入政府采购严重违法失信行为记录名单，按招标文件要求提供指定网站的查询截图。",
        ("信用中国/中国政府采购网查询截图（政府采购严重违法失信页面）",),
        ("政府采购严重违法", "政府采购.*严重违法失信", "政府采购失信"),
        evidence_keywords=("信用", "政府采购", "违法", "查询"),
    ),
    MaterialRequirement(
        "q10", "M-Q10", "qualification", "严重违法失信企业名单",
        "未被列入严重违法失信企业名单，按招标文件要求提供国家企业信用信息公示系统"
        "或其他指定网站的查询截图。",
        ("国家企业信用信息公示系统查询截图（严重违法失信企业名单页面，按招标文件查询日期）",),
        ("严重违法失信企业", "国家企业信用信息公示系统", "严重违法失信名单"),
        evidence_keywords=("信用", "违法", "失信", "公示系统", "查询"),
    ),
    MaterialRequirement(
        "q11", "M-Q11", "qualification", "建筑业企业资质",
        "具备招标文件要求的建筑业企业资质，专业和等级以招标文件为准，"
        "如电子与智能化工程专业承包、市政公用工程施工总承包等。",
        ("建筑业企业资质证书（专业、等级以招标文件为准）",),
        ("电子与智能化工程.*(专业承包|资质)", "建筑智能化.*(专业承包|资质)",
         "市政.*(公用工程|工程).*(承包|施工).*资质", "施工总承包.*资质",
         "专业承包.*资质", "建筑业企业资质"),
        evidence_keywords=("资质", "承包", "专业", "等级"),
    ),
    MaterialRequirement(
        "q12", "M-Q12", "qualification", "工程设计资质",
        "具备招标文件要求的工程设计资质，专业、行业和等级以招标文件为准，"
        "如工程设计综合甲级、电子通信广电行业甲级、建筑智能化系统设计专项甲级等。",
        ("工程设计资质证书（专业、行业、等级以招标文件为准）",),
        ("工程设计.*(综合|行业|专项|甲级|乙级|资质)", "电子通信广电.*(设计|资质)",
         "建筑智能化系统设计", "工程设计综合甲级"),
        evidence_keywords=("设计", "资质", "甲级", "专项", "行业"),
    ),
    MaterialRequirement(
        "q13", "M-Q13", "qualification", "安全生产许可证",
        "具有有效的施工企业安全生产许可证。",
        ("施工企业安全生产许可证",),
        ("安全生产许可证", "施工企业安全生产许可"),
        evidence_keywords=("安全生产", "许可证"),
    ),
    MaterialRequirement(
        "q14", "M-Q14", "qualification", "项目经理资格",
        "项目经理具备招标文件要求的注册建造师专业和等级、安全生产考核合格证书（B证），"
        "并满足本单位注册、在职和从业年限要求。",
        ("注册建造师证书、安全生产考核合格证（B证）、本单位社保证明/在职证明、从业年限证明",),
        ("项目经理.*(建造师|安全生产考核|B证|从业年限|在职)",
         "注册建造师.*项目经理", "项目经理.*一级注册建造师"),
        evidence_keywords=("建造师", "项目经理", "安全生产考核", "B证", "社保", "在职"),
    ),
    MaterialRequirement(
        "q15", "M-Q15", "qualification", "设计负责人资格",
        "设计负责人具备招标文件要求的职称或执业资格，如高级职称、信息系统项目管理师，"
        "并为本单位在职人员、满足从业年限要求。",
        ("职称证书/信息系统项目管理师证书、本单位在职或社保证明、从业年限证明",),
        ("设计负责人.*(职称|项目管理师|从业年限|在职)",
         "高级.*职称.*设计", "信息系统项目管理师.*设计负责人"),
        evidence_keywords=("设计负责人", "职称", "项目管理师", "社保", "在职"),
    ),
    MaterialRequirement(
        "q16", "M-Q16", "qualification", "技术负责人资格",
        "技术负责人具备招标文件要求的注册建造师或信息系统项目管理师资格，"
        "并满足本单位注册、在职和从业年限要求。",
        ("注册建造师证书/信息系统项目管理师证书、本单位在职或社保证明、从业年限证明",),
        ("技术负责人.*(建造师|项目管理师|职称|从业年限|在职)",
         "技术负责人.*一级注册建造师"),
        evidence_keywords=("技术负责人", "建造师", "项目管理师", "职称", "社保", "在职"),
    ),
    MaterialRequirement(
        "q17", "M-Q17", "qualification", "项目运营团队",
        "项目运营团队的人数、运营负责人业绩和运营人员能力符合招标文件要求，"
        "并提供在职、社保及承诺材料。",
        ("运营团队名单、运营负责人类似业绩证明、在职或社保证明、运营人员承诺函",),
        ("运营团队", "运营负责人", "运营人员.*(承诺|能力)", "项目运营团队"),
        evidence_keywords=("运营", "团队", "承诺", "业绩", "社保", "在职"),
    ),
)

COMMERCIAL_CATALOG = (
    MaterialRequirement(
        "c02", "M-C01", "commercial", "同类项目业绩",
        "按招标文件要求提供规定时间、类似领域和金额/规模标准的同类项目业绩，"
        "通常需合同复印件（加盖公章）及验收报告；具体年限、金额和领域以招标文件为准。",
        ("合同复印件（加盖公章）/验收报告（按招标文件要求）",),
        ("业绩", "同类.*(项目|供货|服务)", "类似项目", "合同.*验收", "验收报告"),
        use_conditions=True,
        evidence_keywords=("合同", "验收", "业绩", "项目"),
    ),
)

MATERIAL_CATALOG = QUALIFICATION_CATALOG + COMMERCIAL_CATALOG
CATALOG_VERSION = "material_catalog_2026_12_07"

# Keep the legacy item key c02: existing evidence-manifest and material
# classification previews use it for performance packages.  The human-facing
# catalog code is M-C01, so changing the source wording does not break old
# projects or the stored links.
