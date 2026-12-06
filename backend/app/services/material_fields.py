"""Server-owned WF02 field vocabulary, never inferred from filenames or project context."""
from app.ai.contracts import SCHEMA

MATERIAL_TYPES = tuple(SCHEMA['$defs']['MaterialCandidate']['properties']['material_type']['enum'])
_COMMON = ('entity_name','person_name','product_model','issue_date','expiry_date','document_number')
_FIELDS = {
    'business_license': ('unified_social_credit_code','registered_capital','business_scope'),
    'qualification_certificate': ('qualification_name','qualification_level','issuer'),
    'personnel_certificate': ('certificate_name','certificate_level','issuer'),
    'financial_report': ('report_year','total_assets','total_liabilities','revenue','net_profit','auditor'),
    'performance_contract': ('project_name','customer_name','contract_amount','sign_date','delivery_date','contract_subject'),
    'credit_query': ('query_subject','subject_match','query_item','query_item_code','website','website_code',
                     'query_time','query_time_visible','query_result','query_result_code','query_result_text'),
    'performance_acceptance': ('project_name','customer_name','acceptance_date','acceptance_result'),
    'bank_credit_proof': ('bank_name','credit_amount','proof_date'),
    'tax_payment_proof': ('payment_period','paid_amount'),
    'social_security_proof': ('payment_period','insured_person','paid_amount'),
    'invoice': ('invoice_number','invoice_amount','project_name'),
    'product_document': ('manufacturer','specification'),
    'commitment': ('commitment_text',), 'commercial_response': ('response_text',),
    'performance_package': ('project_name','customer_name'),
    'award_notice': ('project_name','customer_name','notice_type','notice_date','award_amount'),
    'id_card': ('person_name','id_number','issuer'),
    'unknown': ('observed_text',),
}
CREDIT_ITEM_CODES = ('credit_china_serious_tax','credit_china_government_procurement','credit_china_court_enforcement','other')
CREDIT_RESULT_CODES = ('no_records','records_found','blank_not_loaded','subject_cropped','unclear')

FIELD_DEFINITIONS = {kind: {key:{'description':key,'nullable':True} for key in (*_COMMON,*_FIELDS[kind])} for kind in MATERIAL_TYPES}
FIELD_DEFINITIONS['credit_query'].update({
    'subject_match': {'description':'可见查询主体与投标主体一致/不一致/无法判断','nullable':True},
    'query_item_code': {'description':'查询事项代码：'+'/'.join(CREDIT_ITEM_CODES),'nullable':True},
    'website_code': {'description':'查询网站代码或域名','nullable':True},
    'query_time_visible': {'description':'页面是否显示可辨认的查询日期/时间','nullable':False},
    'query_result_code': {'description':'结果代码：'+'/'.join(CREDIT_RESULT_CODES),'nullable':False},
    'query_result_text': {'description':'页面结果原文（不予补全）','nullable':True},
})
