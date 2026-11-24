"""Runtime subset of the checked-in 2.1.1 design; no remote schema resolution."""
import json
from copy import deepcopy
from pathlib import Path
from jsonschema import Draft202012Validator
from app.settings import PROJECT_ROOT
from app.services.common import DomainError

SCHEMA = json.loads((PROJECT_ROOT / 'docs/current/contracts/domain.schema.json').read_text())


def response_schema(name):
    """Only include definitions reachable from this operation's output contract."""
    definitions = {}
    def visit(value):
        if isinstance(value, dict):
            ref = value.get('$ref', '')
            if ref.startswith('#/$defs/'):
                key = ref.removeprefix('#/$defs/')
                if key not in definitions:
                    definitions[key] = deepcopy(SCHEMA['$defs'][key])
                    visit(definitions[key])
            for child in value.values(): visit(child)
        elif isinstance(value, list):
            for child in value: visit(child)
    root = {'$ref':f'#/$defs/{name}'}
    visit(root)
    return {'$schema':SCHEMA['$schema'], **root, '$defs':definitions}


def invalid(message='AI 输出或引用不符合约定', details=None):
    raise DomainError('AI_OUTPUT_INVALID', message, 422, details)


def schema_validate(name, data, document=None):
    # Report only field paths/validator names, never values, quotes or document text.
    errors=list(Draft202012Validator(document or {**SCHEMA, '$ref': f'#/$defs/{name}'}).iter_errors(data))
    if errors:
        raise DomainError('AI_OUTPUT_INVALID',f'{name} 类型或枚举无效',422,
            {'schema':name,'violations':[{'path':list(e.absolute_path),'validator':e.validator,**({'allowed_values':e.validator_value} if e.validator=='enum' and len(e.validator_value)<=20 else {})} for e in errors[:12]]})
    return deepcopy(data)


def parse_output(name, raw, document=None):
    if not isinstance(raw, str) or len(raw.encode()) > 2_000_000:
        invalid('输出必须为限制内的 JSON 文本')
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                invalid('JSON 对象键重复')
            result[key] = value
        return result
    try:
        data = json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda _: invalid('非有限数字'))
        return schema_validate(name, data, document)
    except (ValueError, TypeError, RecursionError):
        invalid('输出不是合法 JSON')
