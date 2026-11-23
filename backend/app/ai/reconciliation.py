"""Internal merge-selection protocol; models cannot retype validated conditions.

Inputs are current validated candidate versions, not gold/expected results. Model
selects a partition and all/any relation; server copies immutable fields and
renames only local condition keys. Full public and preservation guards still run.
"""
from copy import deepcopy
from app.ai.contracts import invalid
from app.services.common import digest
from app.services.requirement_pipeline import unique_refs,cohort_key


class ReconciliationSelection:
    version='wf01.reconcile-selection.v1'

    def __init__(self,context,candidates):
        self.context=context
        self.candidates={'K'+str(i)+'_'+digest(c)[:12]:deepcopy(c) for i,c in enumerate(candidates)}

    def payload(self):
        return {'reference_protocol':self.version,'selection_candidates':[{'candidate_key':k,'candidate':c} for k,c in self.candidates.items()]}

    def schema(self,_):
        return {'type':'object','properties':{'groups':{'type':'array','minItems':1,'items':{'type':'object','properties':{
            'member_keys':{'type':'array','minItems':1,'uniqueItems':True,'items':{'type':'string','enum':list(self.candidates)}},
            'operator':{'enum':['all','any']},'questions':{'type':'array','items':{'type':'string'}}},
            'required':['member_keys','operator','questions'],'additionalProperties':False}}},'required':['groups'],'additionalProperties':False}

    def decode(self,data):
        """Return a public response with unchanged evidence/conditions, no publication.

        Every candidate appears exactly once. Foreign/missing/repeated members,
        mismatched attributes or stale sources fail. Each original logic subtree
        remains intact under the selected all/any group; conflicts stay questions.
        """
        self.context.assert_current()
        keys=[key for group in data['groups'] for key in group['member_keys']]
        if len(keys)!=len(set(keys)) or set(keys)!=set(self.candidates):invalid('合并选择没有互斥覆盖全部候选',{'path':['groups']})
        output=[];questions=[]
        for group in data['groups']:
            members=[self.candidates[k] for k in group['member_keys']]
            if len({cohort_key(m) for m in members})!=1:invalid('合并选择跨越不兼容要求属性')
            target=deepcopy(members[0]);conditions=[];trees=[]
            for index,member in enumerate(members):
                renames={c['condition_key']:f'M{index}_{i}' for i,c in enumerate(member['conditions'])}
                def tree(value):
                    if isinstance(value,str):return renames[value]
                    return {op:[tree(c) for c in children] for op,children in value.items()}
                trees.append(tree(member['logic']))
                for condition in member['conditions']:
                    conditions.append({**deepcopy(condition),'condition_key':renames[condition['condition_key']]})
            target['conditions']=conditions
            target['logic']=trees[0] if len(trees)==1 else {group['operator']:trees}
            for field in ('proof_forms','expected_material_types','ambiguities'):
                target[field]=list(dict.fromkeys(v for m in members for v in m[field]))
            target['ambiguities']=list(dict.fromkeys(target['ambiguities']+group['questions']))
            if len(members)>1:target['ambiguities'].append('跨章节关系由模型建议，条件及原逻辑完整保留，须人工复核')
            target['source_refs']=unique_refs([r for m in members for r in m['source_refs']])
            output.append(target);questions.extend(group['questions'])
        return {'candidates':output,'questions':questions,'processed_block_ids':list(self.context.blocks),'unresolved_block_ids':[]}
