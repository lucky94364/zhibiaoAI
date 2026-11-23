"""Internal fragment protocol v1 (shared WF01/WF02 text refs); public SourceRef unchanged.

Only immutable current-context slices are addressable. Keys bind block contents
and version, offsets use Python Unicode indices, and every character remains in
full input. No fuzzy match, normalization, model offsets or quote repair exists.
"""
from copy import deepcopy
from app.ai.contracts import response_schema,invalid
from app.services.common import digest


class FragmentReferences:
    version='wf01.fragments.v1'

    def __init__(self,context):
        self.context=context
        self.mapping={}
        for bid,b in context.blocks.items():
            text=b['text']
            # Fixed windows are citation units, not independent business inputs:
            # full blocks still reach the model to preserve all/any and exceptions.
            for start in range(0,len(text),240):
                end=min(start+240,len(text))
                key='S'+digest({'version':self.version,'block':b,'start':start,'end':end})[:20]
                self.mapping[key]={'block_id':bid,'start':start,'end':end,'text':text[start:end]}

    def schema(self,name):
        schema=response_schema(name)
        schema['$defs']['SourceRef']={'type':'object','properties':{'fragment_key':{'type':'string','enum':list(self.mapping)}},'required':['fragment_key'],'additionalProperties':False}
        return schema

    def payload(self):
        return {'reference_protocol':self.version,'source_fragments':[{'fragment_key':k,**v} for k,v in self.mapping.items()]}

    def decode(self,data):
        """Construct exact public refs only from validated server-owned keys.

        Fails on stale context or an unlisted key; no state/database side effects.
        Final public schema, source scope and logical validators still execute.
        """
        self.context.assert_current()
        def walk(value):
            if isinstance(value,dict):
                if 'fragment_key' in value:
                    if set(value)!={'fragment_key'} or value['fragment_key'] not in self.mapping:invalid('原文片段键无效')
                    fragment=self.mapping[value['fragment_key']];block=self.context.blocks[fragment['block_id']]
                    quote=block['text'][fragment['start']:fragment['end']]
                    if quote!=fragment['text']:invalid('原文片段版本已变化')
                    return {'block_id':fragment['block_id'],'quote':quote,'source_method':block['method']}
                return {k:walk(v) for k,v in value.items()}
            if isinstance(value,list):return [walk(v) for v in value]
            return deepcopy(value)
        return walk(data)
