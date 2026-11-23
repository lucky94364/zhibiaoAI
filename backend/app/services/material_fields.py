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
    'credit_query': ('query_subject','query_item','website','query_time','query_result'),
    'performance_acceptance': ('project_name','customer_name','acceptance_date','acceptance_result'),
    'bank_credit_proof': ('bank_name','credit_amount','proof_date'),
    'tax_payment_proof': ('payment_period','paid_amount'),
    'social_security_proof': ('payment_period','insured_person','paid_amount'),
    'invoice': ('invoice_number','invoice_amount','project_name'),
    'product_document': ('manufacturer','specification'),
    'commitment': ('commitment_text',), 'commercial_response': ('response_text',),
    'performance_package': ('project_name','customer_name'), 'unknown': ('observed_text',),
}
FIELD_DEFINITIONS = {kind: {key:{'description':key,'nullable':True} for key in (*_COMMON,*_FIELDS[kind])} for kind in MATERIAL_TYPES}
