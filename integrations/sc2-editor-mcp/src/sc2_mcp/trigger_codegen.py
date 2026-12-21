"""Conservative offline GUI compiler. Unknown executable forms are errors."""
from __future__ import annotations
import json
import re
from .errors import SC2Error

# Diagnostic collector sentinel; production generation never skips declarations.
_SKIPPED=object()
_CATALOG_STRING_OPERATORS = {
    ('Ntve', 'FunctionDef', '2FCF6091'): ('ConvertStringToCatalogEntry', 'catalogentry', 'A19FD4B8'),
    ('Ntve', 'FunctionDef', '3CB80413'): ('ConvertStringToCatalogFieldName', 'catalogfieldname', '23B136D0'),
    ('Ntve', 'FunctionDef', 'AEA77E17'): ('ConvertStringToCatalogFieldPath', 'catalogfieldpath', 'DA18B13D'),
}


class Generator:
    catalog_only = False

    def __init__(self, target, external_libraries=(), bindings=None, *, catalog_only=False):
        self.target=target; self.lines=[]; self.source_map=[]; self.stack=set(); self.functions={}; self.variables={}
        self.external_libraries={'Ntve',*external_libraries}
        self.catalog_only=catalog_only
        self.bindings = bindings
        self.parameter_scopes = []
        self.call_sites = []
        self.foreach_scopes = []
        self.switch_scopes = []
        self.template_frames = []
        self.template_locals = []
        self.expression_helpers = {}
        self.bank_preloads = []
        self.local_constants = set()
        # Per function/trigger scope: list of (group_temp,cursor_temp) tuples of the exact NativeLib
        # player-group loops, hoisted by body; playergroup_cursor is the innermost active cursor temp.
        self.playergroup_scopes = []
        self.playergroup_cursor = None
        self.body_decl_lens = {}
        self.body_init_lens = {}
        self.resource_inputs = {}
        self.campaign_ai = set()
        # (path,key) of every Variable registered at Root/Category, plus the minimal
        # ['array'|'constant'] facts applied after the complete registration pass.
        self.global_variables = {}
        # (path,key) of registered global scalar int Constants -> literal int.
        self.global_constants = {}
        # Production validates the entire active closure. These notes describe
        # natural default initialization, never omitted executable declarations.
        self.primary = None
        self.skipped = []
        self.schedule = {}
        self.structures = {}
        self.structure_members = {}

    def mapping(self):
        if self.bindings is None:
            from .trigger_pipeline import controlled_files
            from .trigger_bindings import Bindings
            files, _ = controlled_files(self.target, skip_generated=True)
            roots = [p for p in ('triggerlibs/natives.galaxy', 'triggerlibs/nativelib.galaxy') if p in files]
            self.bindings = Bindings(self.target, files, roots)
        return self.bindings

    def error(self, message, d, key):
        raise SC2Error('trigger_generation_unsupported',message,path=str(d.path),node=list(key))

    def attempt(self, d, key, fn):
        """Production compilation is strict for every active component.

        Diagnostic collection overrides this boundary, but cannot produce a build.
        """
        return fn()

    def emit(self, text, d, key):
        start=len(self.lines)+1
        self.lines.extend(text.splitlines() or [''])
        self.source_map.append({'start':start,'end':len(self.lines),'path':str(d.path),'node':list(key)})

    def resolve(self, ref, d, key):
        from sc2_triggers import ref_key
        if ref is None:self.error('missing reference',d,key)
        k=ref_key(ref,key)
        dd,e=self.target.resolve(k,d)
        return dd,k,e

    def symbol(self,d,key):
        if key[1]=='Variable':
            member=getattr(self,'structure_members',{}).get((str(d.path),key))
            if member is not None:return member['symbol']
            for scope in reversed(getattr(self,'parameter_scopes',[])):
                if (str(d.path),key) in scope:return scope[(str(d.path),key)]
            local=getattr(self,'local_symbols',{}).get((str(d.path),key))
            if local is not None:return local
        e=d.elements[key]
        ident=e.findtext('Identifier')
        if ident:
            # Explicit Identifier keeps the historical spelling and casing exactly: an authored
            # name is already valid Galaxy, so it is stripped but never case-folded or hex-encoded.
            name=re.sub('[^A-Za-z0-9_]','',ident)
        else:
            # Document.name returns key[2] when nothing is stored, so a display name equal to the key
            # tail is really the missing-name case and keeps the old raw-key fallback and casing.
            display=d.name(key) or ''
            if display==key[2] or not display:
                name=re.sub('[^A-Za-z0-9_]','',key[2])
            else:
                # ASCII characters are kept verbatim; every non-ASCII character becomes its upper-case
                # UTF-8 hex so distinct CJK labels stay distinct instead of collapsing to an empty name.
                # A display name with nothing nameable keeps the old empty result, which the guard below
                # turns into N exactly as before; it never falls back to the raw key.
                name=''.join(c if re.fullmatch('[A-Za-z0-9_]',c) else c.encode('utf-8').hex().upper()
                             for c in display if ord(c)>127 or re.fullmatch('[A-Za-z0-9_]',c))
                # Only the display-name fallback of a Variable/ParamDef lowers the initial character,
                # matching the native Editor headers (gv_rogueDifficulty, lp_talent).
                if name and key[1] in {'Variable','ParamDef'}:name=name[0].lower()+name[1:]
        if not name or name[0].isdigit():name='N'+name
        if key[1]=='FunctionDef' and e.find('FlagNoScriptPrefix') is not None:
            return name
        prefix='' if key[1]=='ParamDef' else ('lib'+key[0]+'_' if key[0] else '')
        return prefix+{'Variable':'gv_','ParamDef':'lp_','FunctionDef':'gf_','Trigger':'gt_','Structure':'gs_'}.get(key[1],'v_')+name

    def typ(self,e,d,key,tag):
        container=e.find(tag)
        t=container.find('Type') if container is not None else None
        value=t.get('Value') if t is not None else 'void' if tag=='ReturnType' else None
        if not value or not re.fullmatch('[a-z]+',value):self.error('unsupported type',d,key)
        # Constant is accepted only for the exact VariableType of a global Constant registered by
        # constant_literal; every other use (local/ParamDef/ReturnType/unknown attribute/array) fails.
        # Verified catalog selector metadata: exactly ParameterType/Type(gamelink)/GameType(Effect)/
        # EntryType(CEffectDamage) as one empty leaf with the single exact Value attribute. Selector
        # metadata only; the Galaxy expression type stays the mapped string alias.
        entries=container.findall('EntryType') if container is not None else []
        if entries:
            entry=entries[0]
            # The verified selector shape is exactly Type/GameType/EntryType, so the child-tag set is
            # fixed here; outside this shape the pre-existing guard below applies unchanged.
            if (len(entries)!=1 or set(entry.attrib)!={'Value'} or len(entry)
                    or value!='gamelink'
                    or container.findall('Type')!=[t] or not t.attrib=={'Value':'gamelink'} or len(t)
                    or container.find('GameType') is None
                    or len(container.findall('GameType'))!=1 or set(container.find('GameType').attrib)!={'Value'}
                    or len(container.find('GameType')) or not re.fullmatch(r'C'+re.escape(container.find('GameType').get('Value',''))+r'[A-Za-z0-9_]*',entry.get('Value',''))
                    or {c.tag for c in container}!={'Type','GameType','EntryType'}
                    or len(container)!=3 or container[1].tag!='GameType' or container[2] is not entry):
                self.error('unsupported array/reference type',d,key)
        constant=container is not None and container.find('Constant') is not None
        if constant:
            identity=(str(d.path),key)
            global_constant=any(k in self.global_variables.get(identity,{}) for k in ('constant','group_factory'))
            if tag!='VariableType' or (not global_constant and identity not in self.local_constants):self.error('unsupported array/reference type',d,key)
            tags={'Type','Constant','GameType'} if global_constant and value=='gamelink' else {'Type','Constant'}
            if (any(c.tag not in tags for c in container) or len(container.findall('Type'))!=1 or len(container.findall('Constant'))!=1
                    or container.find('Constant').attrib or len(container.find('Constant'))):self.error('unsupported array/reference type',d,key)
        elif container is not None and not entries and any(c.tag not in {'Type','TypeElement','GameType','ArraySize','AssetType','CmdTarget'} for c in container):self.error('unsupported array/reference type',d,key)
        if container is not None:
            for metadata,kind in [('AssetType','filepath'),('CmdTarget','abilcmd')]:
                fields=container.findall(metadata)
                if fields and (value!=kind or len(fields)!=1 or set(fields[0].attrib)!={'Value'} or len(fields[0]) or not re.fullmatch(r'[A-Za-z]+',fields[0].get('Value',''))):
                    self.error('invalid type selector metadata',d,key)
        if value=='struct':
            from .trigger_structures import record_type
            mapped=record_type(self,d,key,e,tag)
        else:mapped=self.mapping().type(e,d,key,tag)
        if not mapped:self.error('type has no resolved Galaxy representation',d,key)
        arrays=container.findall('ArraySize') if container is not None else []
        if arrays:
            if constant:self.error('unsupported array/reference type',d,key)
            if tag!='VariableType':self.error('unsupported array type',d,key)
            entry=self.global_variables.get((str(d.path),key),{})
            if 'array' in entry and mapped!='void':
                return mapped + ''.join(f'[{bound + 1}]' for bound in entry['array'])
            if (mapped=='int' and not key[0] and (str(d.path),key) in getattr(self,'local_symbols',{})
                    and len(arrays)==2 and [child.tag for child in container]==['Type','ArraySize','ArraySize']
                    and all(set(array.attrib)=={'Dim','Value'} for array in arrays)):
                bounds=[self.int_array_length(array,d,key,str(axis)) for axis,array in enumerate(arrays)]
                return mapped + ''.join(f'[{bound + 1}]' for bound in bounds)
            if len(arrays)>1:self.error('duplicate ArraySize',d,key)
            if mapped in {'string','int','fixed','bool','unit','unitgroup','playergroup','point','region','timer','trigger','abilcmd','bank','text'}:
                # Existing local/declaration string arrays: Dim0 literal editor maximum only.
                a=arrays[0]
                if set(a.attrib)!={'Dim','Value'} or len(a) or a.get('Dim')!='0' or not re.fullmatch('[0-9]+',a.get('Value','')) or int(a.get('Value'))>8191:self.error('unsupported array type',d,key)
                return mapped+'['+str(int(a.get('Value'))+1)+']'
            self.error('unsupported array type',d,key)
        return mapped

    def expr(self,d,key,e):
        if e.find('StructMember') is not None:
            from .trigger_structures import member_expression
            return member_expression(self,d,key,e)
        if e.find('CustomType') is not None:
            from .trigger_templates import expression
            if (len(e.findall('CustomType'))!=1 or len(e.findall('ScriptCode'))!=1
                    or any(c.tag not in {'ParameterDef','CustomType','ScriptCode','ExpressionCode','Comment'} for c in e)):
                self.error('invalid custom expression',d,key)
            return expression((e.findtext('ScriptCode') or '').strip(),{})
        if e.find('ExpressionType[@Type="text"]') is not None:
            identity=('text_expression',str(d.path),key)
            if identity in self.stack:self.error('cyclic text expression',d,key)
            self.stack.add(identity)
            try:
                args=[];names=[]
                anchor='Param/Expression/'+(f'lib_{key[0]}_' if key[0] else '')+key[2]
                for ref in e.findall('ExpressionParam'):
                    dd,kk,node=self.resolve(ref,d,key)
                    marker=node.find('ExpressionCode')
                    name=marker.get('Value') if marker is not None else None
                    if not name or name in names:self.error('ambiguous text expression token',d,key)
                    names.append(name);args.append(self.expr(dd,kk,node))
                helper='gf_TextExpression_'+(key[0]+'_' if key[0] else '')+key[2]
                params=', '.join('text token'+str(i) for i in range(len(names)))
                lines=['text '+helper+'('+params+') {']
                lines.extend('TextExpressionSetToken('+json.dumps(anchor)+', '+json.dumps(n)+', token'+str(i)+');' for i,n in enumerate(names))
                lines.extend(['return TextExpressionAssemble('+json.dumps(anchor)+');','}'])
                self.expression_helpers[(str(d.path),key)]='\n'.join(lines)
                return helper+'('+', '.join(args)+')'
            finally:self.stack.remove(identity)
        if e.find('ExpressionText') is not None:
            from .trigger_templates import expression
            identity=('expression',str(d.path),key)
            if identity in self.stack:self.error('cyclic GUI expression',d,key)
            if (len(e.findall('ExpressionText'))!=1 or len(e.findall('ExpressionType'))!=1
                    or any(c.tag not in {'ParameterDef','ExpressionType','ExpressionText','ExpressionParam','ExpressionCode','Comment'} for c in e)):
                self.error('invalid GUI expression fields',d,key)
            self.stack.add(identity)
            try:
                values={}
                for ref in e.findall('ExpressionParam'):
                    dd,kk,node=self.resolve(ref,d,key)
                    code=node.find('ExpressionCode')
                    name=code.get('Value') if code is not None else None
                    if not name or name in values:self.error('ambiguous expression placeholder',d,key)
                    values[name]=self.expr(dd,kk,node)
                if e.find('ExpressionType').get('Type')=='string':
                    from .trigger_templates import string_expression
                    return string_expression(e.findtext('ExpressionText') or '',values)
                return expression(e.findtext('ExpressionText') or '',values)
            finally:self.stack.remove(identity)
        variants=[c for c in e if c.tag in {'FunctionCall','Variable','Parameter','Preset','ValuePreset','ValueElement','Value'}]
        if e.find('ValueElement') is not None and e.findall('ValuePreset'):
            from sc2_triggers import ref_key
            marker=e.find('ValueElement')
            gd,gk,group=self.resolve(marker,d,key)
            members={ref_key(r,gk) for r in group.findall('Item')} if gk[1]=='Preset' else set()
            if any(ref_key(r,key) not in members for r in e.findall('ValuePreset')):
                self.error('preset value does not belong to declared group',d,key)
            variants=[v for v in variants if v is not marker]
        if any(c.tag=='Array' for c in e) and not (len(variants)==1 and variants[0].tag=='Variable'):self.error('array index requires variable reference',d,key)
        value_type=e.find('ValueType')
        value_id=e.find('ValueId')
        if not variants and value_type is not None:
            plain=(len(e.findall('ValueType'))==1 and len(e.findall('ValueId'))<=1
                   and all(c.tag in {'ParameterDef','ValueType','ValueId','Comment','ExpressionCode'} for c in e)
                   and dict(value_type.attrib)=={'Type':value_type.get('Type')} and not len(value_type))
            if plain and value_type.get('Type')=='filepath' and value_id is None:
                return '""'
            if plain and value_type.get('Type')=='playercolor':
                index=value_id.get('Id','') if value_id is not None else '0'
                if index.isdigit() and 0<=int(index)<=31:return str(int(index))
                self.error('invalid player color index',d,key)
            if plain and value_id is None and value_type.get('Type')=='preset' and len(e.findall('ParameterDef'))==1:
                pd,pk,param=self.resolve(e.find('ParameterDef'),d,key)
                group_ref=param.find('ParameterType/TypeElement') if param is not None else None
                if pk[1]=='ParamDef' and param.find("ParameterType/Type[@Value='preset']") is not None and group_ref is not None:
                    _,group_key,group=self.resolve(group_ref,pd,pk)
                    if (group_key[1]=='Preset' and group is not None and group.find('PresetAsBits') is not None
                            and group.find("BaseType[@Value='int']") is not None):
                        return '0'
        if not variants and value_type is not None and value_type.get('Type')=='difficulty' and value_id is not None:
            ident=value_id.get('Id','')
            if (len(e.findall('ValueId'))==1 and ident.isdigit() and 0<=int(ident)<=4
                    and all(c.tag in {'ParameterDef','ValueType','ValueId','Comment'} for c in e)):
                return str(int(ident))
        # Map-defined groups have a numeric handle, independent of placed unit ordinals.
        if (not key[0] and not variants and value_id is not None and value_type is not None
                and value_type.get('Type') == 'unitgroup' and len(e.findall('ValueId')) == 1
                and len(e.findall('ValueType')) == 1 and len(e.findall('ParameterDef')) == 1
                and all(c.tag in {'ParameterDef','ValueType','ValueId','Comment'} for c in e)):
            ident = value_id.get('Id', '')
            if re.fullmatch('[0-9]{1,10}', ident) and 0 < int(ident) <= 2147483647:
                return f'UnitGroupFromId({int(ident)})'
        if value_id is not None and value_type is not None and value_type.get('Type') in {'unit','point','camerainfo','doodad'}:
            # Native map unit parameters can also carry a numeric picker ordinal in Value.
            # The placed object is identified by ValueId, as in the editor's UnitFromId call.
            from .storage import digest,safe_path
            from xml.etree import ElementTree as ET
            kind=value_type.get('Type');ident=value_id.get('Id','')
            allowed={'ParameterDef','ValueType','ValueId','Comment'}
            ordinal=e.find('Value')
            if (kind=='unit' and not key[0] and ordinal is not None and variants==[ordinal]
                    and not ordinal.attrib and not len(ordinal) and re.fullmatch('[0-9]+',ordinal.text or '')):
                allowed.add('Value')
                variants=[]
            if (variants or len(e.findall('ValueId'))!=1 or len(e.findall('ValueType'))!=1
                    or any(c.tag not in allowed for c in e)
                    or not ident.isdigit() or int(ident)>2147483647):
                self.error('invalid placed resource literal',d,key)
            path=safe_path(d.component,'Objects')
            if not path.is_file():self.error('placed resource file missing',d,key)
            raw=path.read_bytes();tag={'unit':'ObjectUnit','point':'ObjectPoint','camerainfo':'ObjectCamera','doodad':'ObjectDoodad'}[kind]
            matches=[o for o in ET.fromstring(raw).findall(tag) if o.get('Id')==ident]
            if len(matches)!=1:self.error('placed resource ID missing or ambiguous',d,key)
            self.resource_inputs[str(path)]={'sha256':digest(raw),'kind':'Objects'}
            return self.mapping().bind({'unit':'UnitFromId','point':'PointFromId','camerainfo':'CameraInfoFromId','doodad':'DoodadFromId'}[kind],kind,['int'],[str(int(ident))],False,d,key,key)
        if value_id is not None and value_type is not None and value_type.get('Type')=='region':
            from .storage import digest,safe_path
            from xml.etree import ElementTree as ET
            path=safe_path(d.component,'Regions');ident=value_id.get('Id','')
            if not ident.isdigit() or not path.is_file():self.error('named region resource missing',d,key)
            raw=path.read_bytes()
            matches=[r for r in ET.fromstring(raw).findall('region') if r.get('id')==ident]
            if len(matches)!=1:self.error('named region ID missing or ambiguous',d,key)
            self.resource_inputs[str(path)]={'sha256':digest(raw),'kind':'Regions'}
            return self.mapping().bind('RegionFromId','region',['int'],[str(int(ident))],False,d,key,key)
        if not variants and value_type is not None and value_type.get('Type')=='text':
            anchor='Param/Value/'+(f'lib_{key[0]}_' if key[0] else '')+key[2]
            return 'StringExternal('+json.dumps(anchor)+')'
        if not variants and value_type is not None and value_type.get('Type') in {'string','gamelink'}:
            tag_counts={t:sum(1 for c in e if c.tag==t) for t in {'ParameterDef','ValueType','ValueGameType','Comment'}}
            allowed={'ParameterDef','ValueType','Comment'}
            if value_type.get('Type')=='gamelink':allowed.add('ValueGameType')
            if (tag_counts['ValueType']==1 and tag_counts['ParameterDef']<=1
                    and tag_counts['ValueGameType']<=(1 if value_type.get('Type')=='gamelink' else 0)
                    and all(c.tag in allowed for c in e)):
                return json.dumps('',ensure_ascii=True)
        if len(variants)>1 and all(v.tag=='ValuePreset' for v in variants):
            members=[];parents=[]
            if any(c.tag not in {'ParameterDef','ValueType','ValuePreset','ValueElement','Comment'} for c in e):self.error('ambiguous preset flags',d,key)
            for v in variants:
                vd,vk,ve=self.resolve(v,d,key)
                groups=[(pk,p) for pk,p in self._preset_parents(vd,vk)
                        if p.find('PresetAsBits') is not None and p.find("BaseType[@Value='int']") is not None]
                value=ve.findtext('Value','')
                if len(groups)!=1 or not re.fullmatch(r'[A-Za-z_]\w*|\d+',value):self.error('preset flags require one explicit integer bit group',vd,vk)
                parents.append((str(vd.path),groups[0][0]));members.append(value)
            if len(set(parents))!=1:self.error('preset flags mix groups',d,key)
            return '('+' | '.join(members)+')'
        if len(variants)!=1:self.error('ambiguous or unsupported parameter value',d,key)
        v=variants[0]
        if v.tag=='Value':
            t=e.find('ValueType'); t=t.get('Type') if t is not None else None; value=v.text or ''
            if t=='text':return 'StringExternal('+json.dumps(value)+')'
            if t in {'modelanim','convstateindex'}:
                # Native Components store model animation names as a quoted string,
                # e.g. <Value>"Stand Work"</Value>; retain that literal exactly.
                try:animation=json.loads(value)
                except (ValueError,TypeError):self.error('invalid model animation literal',d,key)
                if not isinstance(animation,str):self.error('invalid model animation literal',d,key)
                return json.dumps(animation,ensure_ascii=True)
            if (t=='filepath' and self.mapping().aliases.get(t)=='string'
                    and len(e.findall('Value'))==1 and len(e.findall('ValueType'))==1
                    and len(e.findall('ValueTypeInfo'))<=1
                    and all(c.tag in {'ParameterDef','Value','ValueType','ValueTypeInfo','Comment'} for c in e)):
                return json.dumps(value,ensure_ascii=True)
            if t=='soundlink' and re.fullmatch(r'[A-Za-z0-9_]+',value):
                return self.mapping().bind('SoundLink','soundlink',['string','int'],[json.dumps(value),'-1'],False,d,key,key)
            if t=='color' and re.fullmatch(r'\d+,\d+,\d+,\d+',value):
                channels=[int(x) for x in value.split(',')]
                if any(x>255 for x in channels):self.error('invalid color channel',d,key)
                return self.mapping().bind('ColorWithAlpha','color',['fixed']*4,[format(x*100/255,'.8f') for x in channels],False,d,key,key)
            if t in {'string','gamelink','anygamelink'}:return json.dumps(value,ensure_ascii=True)
            if (t in {'actormsg','timeofday','layoutframe','layoutframerel'} and self.mapping().aliases.get(t)=='string'
                    and len(e.findall('Value'))==1 and len(e.findall('ValueType'))==1
                    and all(c.tag in {'ParameterDef','Value','ValueType','Comment'} for c in e)):
                if t=='layoutframerel':
                    # DialogControlHookup takes the child name relative to its parent panel.
                    value=value.rsplit('/',1)[-1]
                    if not value:self.error('empty relative layout frame',d,key)
                return json.dumps(value,ensure_ascii=True)
            if t=='catalogentry' and self.mapping().aliases.get(t)=='string':
                if (set(c.tag for c in e)<={'ParameterDef','Value','ValueType','Comment'}
                        and len(e.findall('Value'))==1 and len(e.findall('ValueType'))==1
                        and len(e.findall('ParameterDef'))<=1 and not v.attrib and not len(v)
                        and set(e.attrib)<={'Type','Id'} and e.get('Type') in {None,'Param'}
                        and dict(value_type.attrib)=={'Type':'catalogentry'} and not len(value_type)
                        and not (value_type.text or '').strip()):
                    return json.dumps(value,ensure_ascii=True)
            if t in {'userfield','userinstance','catalogfieldpath'} and self.mapping().aliases.get(t)=='string':
                vt=next((c for c in e if c.tag=='ValueType'),None); ctxs=e.findall('ValueContext')
                if (sum(1 for c in e if c.tag=='Value')==1 and sum(1 for c in e if c.tag=='ValueType')==1
                        and sum(1 for c in e if c.tag=='ParameterDef')<=1
                        and all(c.tag in {'ParameterDef','Value','ValueType','ValueContext','Comment'}
                                or (t=='catalogfieldpath' and c.tag=='ValueParam') for c in e)
                        and set(e.attrib)<={'Type','Id'} and e.get('Type') in {None,'Param'}
                        and vt is not None and set(vt.attrib)=={'Type'} and not len(vt) and not (vt.text or '').strip()
                        and not v.attrib and not len(v) and bool((v.text or '').strip())
                        and len(ctxs)<=1 and all(set(ctx.attrib)=={'Value'} and not len(ctx)
                        and not (ctx.text or '').strip() and bool(ctx.get('Value','').strip()) for ctx in ctxs)):
                    refs=e.findall('ValueParam')
                    if not refs:return json.dumps(value,ensure_ascii=True)
                    parts=re.split(r'\[[^\[\]]*\]',value)
                    if len(parts)!=len(refs)+1 or any('[' in p or ']' in p for p in parts):
                        self.error('catalog field index count does not match ValueParam references',d,key)
                    identity=('catalog_field',str(d.path),key)
                    if identity in self.stack:self.error('cyclic catalog field index',d,key)
                    self.stack.add(identity)
                    try:
                        output=[json.dumps(parts[0]+'[',ensure_ascii=True)]
                        for i,ref in enumerate(refs):
                            if (set(ref.attrib)-{'Type','Library','Id'} or ref.get('Type')!='Param'
                                    or not ref.get('Id') or len(ref) or (ref.text or '').strip()):
                                self.error('invalid catalog field index reference',d,key)
                            dd,kk,ee=self.resolve(ref,d,key)
                            output.append('IntToString('+self.expr(dd,kk,ee)+')')
                            output.append(json.dumps(']'+parts[i+1]+('[' if i+1<len(refs) else ''),ensure_ascii=True))
                        return ' + '.join(output)
                    finally:
                        self.stack.remove(identity)
            if t=='bool' and value in {'true','false'}:return value
            if t=='unitfilter':
                quoted=json.dumps(value,ensure_ascii=True);return self.mapping().bind('UnitFilterStr','unitfilter',['string'],[quoted],False,d,key,key)
            if t=='abilcmd':
                ids=e.findall('ValueId');index=ids[0].get('Id','') if ids else '0'
                if (len(ids)>1 or not index.isdigit() or int(index)>2147483647
                        or len(e.findall('Value'))!=1 or len(e.findall('ValueType'))!=1
                        or len(e.findall('ValueTypeInfo'))>1
                        or any(c.tag not in {'ParameterDef','Value','ValueType','ValueId','ValueTypeInfo','Comment'} for c in e)):
                    self.error('invalid ability command literal',d,key)
                return self.mapping().bind('AbilityCommand','abilcmd',['string','int'],[json.dumps(value,ensure_ascii=True),str(int(index))],False,d,key,key)
            if t in {'int','byte','fixed'} and re.fullmatch(r'-?\d+(?:\.\d+)?',value):return value
            if (t in {'convline','charge','cooldown','catalogscope','fontstyle','gameoption','gameoptionvalue','catalogfieldname','water'}
                    and (self.mapping().aliases.get(t)=='string' or t in {'fontstyle','gameoption','gameoptionvalue'})
                    and all(c.tag in {'ParameterDef','Value','ValueType','ValueContext','Comment','ExpressionCode'} for c in e)):
                return json.dumps(value,ensure_ascii=True)
            if t == 'aidef' and not key[0] and re.fullmatch(r'ai[0-9A-F]{8}', value):
                from xml.etree import ElementTree as ET
                from .storage import digest, safe_path
                if any(c.tag not in {'ParameterDef','Value','ValueType','Comment'} for c in e):
                    self.error('invalid CustomAI literal', d, key)
                path = safe_path(d.component, 'CustomAI')
                if not path.is_file():
                    self.error('missing CustomAI', d, key)
                raw = path.read_bytes()
                if len(ET.fromstring(raw).findall("Definition[@Id='%s']" % value[2:])) != 1:
                    self.error('unknown CustomAI definition', d, key)
                self.resource_inputs[str(path)] = {'sha256':digest(raw),'kind':'CustomAI'}
                script = safe_path(d.component, value + '.galaxy')
                if not script.is_file():
                    self.error('missing CustomAI script', d, key)
                self.campaign_ai.add(value)
                return json.dumps(value)
            self.error('unsupported literal',d,key)
        dd,k,el=self.resolve(v,d,key)
        if k[1] == 'ParamDef':
            for scope in reversed(self.parameter_scopes):
                if (str(dd.path), k) in scope:
                    return scope[(str(dd.path), k)]
        if v.tag=='FunctionCall':return self.call(dd,k,el,False)
        if v.tag in {'Preset','ValuePreset'}:
            legacy=self.legacy_integer_preset(dd,k)
            if legacy is not None:return legacy
            value=el.findtext('Value')
            if value is not None and value.startswith('"'):
                try:
                    literal=json.loads(value)
                    if isinstance(literal,str):return json.dumps(literal,ensure_ascii=True)
                except ValueError:pass
            if value is None:
                implicit=self.implicit_integer_preset(dd,k,el)
                if implicit is not None:return implicit
                # Named NativeLib integer presets are backed by the active generated
                # header. Use that declaration, never infer their ordinal from labels.
                name=el.findtext('Identifier','')
                parents=[p for pk,p in self._preset_parents(dd,k)]
                if (k[0]=='Ntve' and len(parents)==1 and re.fullmatch(r'[A-Za-z_]\w*',name)
                        and parents[0].find('PresetInteger') is not None
                        and parents[0].find('BaseType') is not None and parents[0].find('BaseType').get('Value')=='int'
                        and parents[0].find('PresetGenConstVar') is not None
                        and not ({c.tag for c in el}-{'Identifier','DefinesDefault'})):
                    group=parents[0].findtext('Identifier','')
                    if re.fullmatch(r'[A-Za-z_]\w*',group):
                        symbol='libNtve_ge_'+group+'_'+name
                        mapping=self.mapping()
                        from .trigger_bindings import Bindings, preset_constants
                        counts = (mapping.preset_constants if isinstance(mapping, Bindings)
                                  else preset_constants(mapping))
                        if counts[symbol]==1:return symbol
            if value is not None:
                if k[0]=='Ntve' and value=='CameraInfoGetValue(CameraInfoDefault(), c_cameraValueDistance)':
                    camera=self.mapping().bind('CameraInfoDefault','camerainfo',[],[],False,dd,k,k)
                    return self.mapping().bind('CameraInfoGetValue','fixed',['camerainfo','int'],[camera,'c_cameraValueDistance'],False,dd,k,k)
                literal_text=re.fullmatch(r'StringToText\(("(?:[^"\\]|\\.)*")\)',value) if k[0]=='Ntve' else None
                if literal_text:
                    try:literal=json.loads(literal_text[1])
                    except ValueError:self.error('invalid literal text preset',dd,k)
                    return self.mapping().bind('StringToText','text',['string'],[json.dumps(literal,ensure_ascii=True)],False,dd,k,k)
                color=re.fullmatch(r'(Color|ColorWithAlpha)\(\s*([0-9. +*/%()-]+(?:\s*,\s*[0-9. +*/%()-]+){2,3})\s*\)',value)
                if color and len(color[2].split(','))==(3 if color[1]=='Color' else 4):return value
            if value is None or not re.fullmatch(r'-?\d+(?:\.\d+)?|[A-Za-z_]\w*|==|!=|<=|>=|<|>|\+|-|\*|/|%',value):self.error('unsupported preset',dd,k)
            return value
        if (v.tag=='ValueElement' and k[1]=='Preset' and value_type is not None and value_type.get('Type')=='preset'
                and el.find('PresetAsBits') is not None and el.find('BaseType') is not None and el.find('BaseType').get('Value')=='int'
                and not ({c.tag for c in e}-{'ParameterDef','ValueType','ValueElement','Comment'})):
            return '0'
        if v.tag=='ValueElement' and k[1]!='Trigger':self.error('unsupported element value',dd,k)
        arrays=el.findall('VariableType/ArraySize') if el is not None else []
        if el is not None and any(c.tag=='ArraySize' for c in el):self.error('duplicate ArraySize',dd,k)
        if not arrays:
            def has_array(node):
                return any(True for _ in node.iter('Array'))
            if k[1]=='Variable' and has_array(e):self.error('scalar variable cannot carry Array',d,key)
            if k[1]!='Variable' and (has_array(e) or has_array(el)):self.error('array is only supported for variable references',d,key)
            if k[1]=='Variable':self.variables[(str(dd.path),k)]=(dd,k,el)
            return self.symbol(dd,k)
        if k[1]!='Variable':self.error('array is only supported for variable references',d,key)
        if set(c.tag for c in e)-{'ParameterDef','Variable','Array','Comment','ExpressionCode'}:self.error('unsupported array reference',d,key)
        refs=e.findall('Array')
        sizes=[int(n) for n in re.findall(r'\[(\d+)\]',self.typ(el,dd,k,'VariableType'))]
        if len(refs)!=len(sizes):
            message='array reference requires exactly one Array' if len(sizes)==1 else 'array reference requires one Array index per dimension'
            self.error(message,d,key)
        indices=[self.array_index(d,key,ref,n) for ref,n in zip(refs,sizes,strict=True)]
        return self.symbol(dd,k)+''.join(f'[{index}]' for index in indices)

    def array_index(self,d,key,ref,size):
        if set(ref.attrib)-{'Type','Library','Id'}:self.error('unsupported array metadata',d,key)
        if ref.get('Type')!='Param' or len(ref) or not (ref.get('Id') or '').strip():self.error('unsupported array reference type',d,key)
        ad,ak,ae=self.resolve(ref,d,key)
        if ae is not None and ae.find('StructMember') is not None:
            from .trigger_structures import member_target
            identity=('structure_index',str(ad.path),ak)
            if identity in self.stack:self.error('recursive structure array index',d,key)
            self.stack.add(identity)
            try:
                md,mk,member,parameter=member_target(self,ad,ak,ae)
                if self.typ(member,md,mk,'VariableType')!='int':self.error('array index must be an int scalar',d,key)
                return self.expr(ad,ak,ae)
            finally:self.stack.remove(identity)
        reference_kinds={'Variable':'Variable','Parameter':'ParamDef','FunctionCall':'FunctionCall'}
        if ae is None or set(c.tag for c in ae)-{'ParameterDef','ValueType','Value','Comment','Array',*reference_kinds}:self.error('unsupported array index',d,key)
        values=ae.findall('Value')
        references=[child for child in ae if child.tag in reference_kinds]
        nested=ae.findall('Array')
        if len(values)==1 and not references and not nested:
            vtypes=ae.findall('ValueType')
            vtype=vtypes[0] if len(vtypes)==1 else None
            raw=values[0]
            if vtype is None or set(vtype.attrib)!={'Type'} or vtype.get('Type')!='int' or len(vtype) or raw.attrib or len(raw) or raw.text is None or not re.fullmatch('-?[0-9]+',raw.text):self.error('unsupported array index',d,key)
            idx=int(raw.text)
            if not 0<=idx<size:self.error('array index out of range',d,key)
            return str(idx)
        if len(references)!=1 or values or ae.findall('ValueType'):
            self.error('unsupported array index',d,key)
        target=references[0]
        kind=reference_kinds[target.tag]
        if (set(target.attrib)-{'Type','Library','Id'} or len(target) or target.get('Type')!=kind
                or not (target.get('Id') or '').strip() or (nested and kind!='Variable')):
            self.error('unsupported array index',d,key)
        index_doc,index_key,index_node=self.resolve(target,ad,ak)
        if kind=='FunctionCall':
            function_doc,function_key,function=self.resolve(index_node.find('FunctionDef'),index_doc,index_key)
            if self.typ(function,function_doc,function_key,'ReturnType')!='int':
                self.error('array index must be an int scalar',d,key)
            return self.call(index_doc,index_key,index_node,False)
        tag='VariableType' if kind=='Variable' else 'ParameterType'
        index_container=index_node.find(tag)
        expected_tags={'Type','ArraySize'} if nested else {'Type'}
        if index_container is None or index_container.attrib or {child.tag for child in index_container}-expected_tags:
            self.error('array index must be an int scalar',d,key)
        index_type=self.typ(index_node,index_doc,index_key,tag)
        if not nested:
            if index_type!='int':self.error('array index must be an int scalar',d,key)
            return self.symbol(index_doc,index_key)
        if not re.fullmatch(r'int(?:\[\d+\])+',index_type):
            self.error('array index must be an int scalar',d,key)
        identity=(str(ad.path),ak)
        if identity in self.stack:self.error('recursive array index',d,key)
        self.stack.add(identity)
        try:return self.expr(ad,ak,ae)
        finally:self.stack.remove(identity)

    def legacy_integer_preset(self,d,key):
        from .trigger_compatibility import legacy_integer_preset
        return legacy_integer_preset(self,d,key)

    def _preset_parents(self, document, key):
        # Index candidates only. Each consumer still validates its own rules
        # for Library, duplicate items, flags and declaration shape.
        slot = id(document)
        index = self.__dict__.setdefault('_preset_index', {})
        if slot not in index:
            groups = {}
            for pk, parent in getattr(document, 'elements', {}).items():
                if pk[1] != 'Preset' or parent is None:
                    continue
                ids = {r.get('Id') for r in parent.findall('Item') if r.get('Type') == 'PresetValue'}
                for ident in ids:
                    groups.setdefault((pk[0], ident), []).append((pk, parent))
            index[slot] = groups
        return index[slot].get((key[0], key[2]), ())

    def implicit_integer_preset(self,d,key,el):
        # Exact implicit PresetInteger group: a Value-less PresetValue whose single parent Preset in the
        # same document lists it by direct PresetValue refs (no Library for map-local references), the
        # group carrying exactly one empty PresetInteger and BaseType int, and every sibling item an
        # empty PresetValue. The zero-based Item position is the ordinal; any duplicate, foreign,
        # missing, explicit or unknown detail fails closed (None -> caller's unsupported preset).
        if key[1]!='PresetValue' or el is None or len(el.findall('DefinesDefault'))>1:return None
        from .trigger_structures import valid_labels
        if not valid_labels(self,d,key,el):return None
        if {c.tag for c in el}-{'Identifier','DefinesDefault','Label'} or any(len(c) or c.attrib for c in el if c.tag!='Label'):return None
        if len(el.findall('Identifier'))>1:return None
        elements=getattr(d,'elements',{})
        allowed={'Identifier','Label','PresetInteger','PresetGenConstVar','BaseType','Item'}
        attributes={'Type','Id','Library'} if key[0] else {'Type','Id'}
        def refs_ok(ref):
            return (set(ref.attrib)==attributes and ref.get('Type')=='PresetValue'
                    and ref.get('Library','')==key[0] and not len(ref) and bool((ref.get('Id') or '').strip()))
        parents=[]
        for ek,ev in self._preset_parents(d,key):
            refs=ev.findall('Item')
            keys=[(ek[0],'PresetValue',r.get('Id')) for r in refs if refs_ok(r)]
            if key in keys:parents.append((ev,refs,keys))
        if len(parents)!=1:return None
        parent,refs,keys=parents[0]
        if key[0]=='Ntve' and parent.find('PresetGenConstVar') is not None:return None
        if (set(c.tag for c in parent)-allowed or len(parent.findall('PresetInteger'))!=1
                or parent.find('PresetInteger').attrib or len(parent.find('PresetInteger'))):return None
        groups=parent.findall('BaseType')
        if (len(groups)!=1 or set(groups[0].attrib)!={'Value'} or len(groups[0]) or groups[0].get('Value')!='int'
                or len(refs)!=len(keys) or len(set(keys))!=len(keys) or keys.count(key)!=1):return None
        for ref in keys:
            node=elements.get(ref); flags=node.findall('DefinesDefault') if node is not None else []
            if (node is None or not valid_labels(self,d,ref,node) or set(c.tag for c in node)-{'Identifier','DefinesDefault','Label'} or node.get('Value') is not None
                    or len(node.findall('Identifier'))>1
                    or node.find('ScriptCode') is not None or len(flags)>1 or any(len(f) or f.attrib for f in flags)):return None
        return str(keys.index(key)) if sum(len(elements[ref].findall('DefinesDefault')) for ref in keys)<=1 else None

    def param(self,ref,d,key):
        dd,k,e=self.resolve(ref,d,key)
        return self.expr(dd,k,e)

    def foreach_temp(self,d,key):
        # One automatic int per ForEachInteger occurrence, declared at the top of the enclosing
        # function/trigger (hoisted by body) and only assigned after the trigger guard, before start.
        scopes=getattr(self,'foreach_scopes',[])
        if not scopes:self.error('ForEachInteger: dynamic bound requires an enclosing function/trigger scope',d,key)
        name='auto_foreach_ae_'+str(len(scopes[-1])+1); scopes[-1].append(name)
        return name

    def switch_temp(self,d,key):
        # One automatic string per Switch activation, declared with the enclosing function/trigger
        # locals (hoisted by body) and only assigned at the original action position, after the guard.
        scopes=getattr(self,'switch_scopes',None)
        if not scopes:self.error('Switch: string selector requires an enclosing function/trigger scope',d,key)
        name='auto_switch_str_'+str(len(scopes[-1])+1); scopes[-1].append(name)
        return name

    def switch_type(self,container,tag,d,key):
        # Expression-string type of a literal ValueType/ParameterType/VariableType/ReturnType: the exact
        # single <Type Value="..."/>, mapped through the existing GUI type/alias API; unknown -> None.
        return self.mapping().type(container,d,key,tag) if container is not None else None

    def switch_param(self,ref,d,key,expected):
        # A Switch/SwitchCase argument is a Param bound to exactly one Ntve parameter definition; its
        # expression children are the ParameterDef binding plus at most one value expression.
        pd,pk,pe=self.resolve(ref,d,key)
        pds=pe.findall('ParameterDef') if pe is not None else []
        if (pk[1]!='Param' or len(pds)!=1 or (pds[0].get('Library'),pds[0].get('Id'))!=expected
                or {c.tag for c in pe}-{'ParameterDef','ValueType','FunctionCall','Variable','Parameter','Value','Comment','Preset'}):
            self.error('Switch: argument is bound to a foreign or unsupported parameter',d,key)
        return pd,pk,pe

    def switch_expr_type(self,pd,pk,pe,d,key):
        # Proven string when the Param carries literal ValueType string (including empty value), a
        # string Parameter or Variable reference, or a FunctionCall whose definition ReturnType is string.
        vts=pe.findall('ValueType')
        if len(vts)>1:self.error('Switch: duplicate ValueType',d,key)
        if vts:
            t=vts[0]
            if (set(t.attrib)!={'Type'} or len(t) or t.get('Type')!='string'
                    or {c.tag for c in pe}-{'ParameterDef','ValueType','Value','Comment'} or len(pe.findall('Value'))>1):
                self.error('Switch: unsupported string value type',d,key)
            return 'string'
        variants=[c for c in pe if c.tag in {'FunctionCall','Variable','Parameter','Value'}]
        if len(variants)!=1:self.error('Switch: unsupported string expression',d,key)
        v=variants[0]
        if {c.tag for c in pe}-{'ParameterDef','Comment',v.tag}:self.error('Switch: unsupported string expression',d,key)
        dd,k,el=self.resolve(v,pd,pk)
        if v.tag=='Variable':          return self.switch_type(el,'VariableType',dd,k)
        if v.tag=='Parameter':         return self.switch_type(el,'ParameterType',dd,k)
        if v.tag=='FunctionCall':
            fd,fk,fe=self.resolve(el.find('FunctionDef'),dd,k)
            return self.switch_type(fe,'ReturnType',fd,fk)
        return None

    def _switch_signature(self,element,d,key,expected,fields,required):
        # Exact native definition shape: allowed child tags, required flags, and the whitespace-normalized
        # ScriptCode template must all match. SubFuncType elements carry only <Action/>.
        if {c.tag for c in element}-fields:self.error('Switch: unsupported template fields',d,key)
        if any(element.find(tag) is None for tag in required):self.error('Switch: template flag missing',d,key)
        if re.sub(r'\s+','',element.findtext('ScriptCode') or '')!=expected:self.error('Switch: mutated template',d,key)

    def native_switch(self,d,key,e,statement):
        # Only the exact native Ntve Switch 91C49196: selector Param (B4ACF12A, anycompare) of proven
        # string type, ordered children = Ntve SwitchCase (role AD43BC93) and/or default actions (role
        # 3E7C4C40). Emitted as one string cache plus a forward if/else-if chain; defaults are a plain
        # block after the cases. No loop is entered, so loop_depth and break/return stay unchanged.
        dd,k,f=self.resolve(e.find('FunctionDef'),d,key)
        if k!=('Ntve','FunctionDef','91C49196'):self.error('Switch: unexpected definition identity',d,key)
        self._switch_signature(f,d,key,'#INITAUTOVAR(val,value)#SUBFUNCS(cases)#IFHAVESUBFUNCS(cases,else){#SUBFUNCS(defaults)}',
                               {'Identifier','Label','FlagAction','FlagSubFunctions','Parameter','SubFunctionType','ScriptCode'},['FlagAction','FlagSubFunctions'])
        if f.findtext('Identifier')!='Switch' or f.find('Label') is None:self.error('Switch: unexpected definition identity',d,key)
        refs=f.findall('Parameter')
        pd,pk,pe=self.resolve(refs[0],dd,k) if len(refs)==1 else (None,None,None)
        pdt=pe.find('ParameterType/Type') if pe is not None else None
        if (pk!=('Ntve','ParamDef','B4ACF12A') or pe.findtext('Identifier')!='value' or pdt is None
                or set(pdt.attrib)!={'Value'} or len(pdt) or pdt.get('Value')!='anycompare'
                or {c.tag for c in pe}-{'Identifier','ParameterType'}):
            self.error('Switch: unexpected parameter signature',d,key)
        groups=f.findall('SubFunctionType')
        if len(groups)!=2 or {(r.get('Library'),r.get('Id')) for r in groups}!={('Ntve','AD43BC93'),('Ntve','3E7C4C40')}:
            self.error('Switch: unexpected subfunction signature',d,key)
        for ref in groups:
            sd,sk,se=self.resolve(ref,dd,k)
            tag=se.find('FunctionDef')
            if se.find('Action') is None:self.error('Switch: unexpected subfunction signature',d,key)
            if sk==('Ntve','SubFuncType','AD43BC93'):
                if (se.findtext('Identifier')!='cases' or tag is None
                        or (tag.get('Type'),tag.get('Library'),tag.get('Id'))!=('FunctionDef','Ntve','3A1227AB')):
                    self.error('Switch: unexpected case subfunction signature',d,key)
            elif sk==('Ntve','SubFuncType','3E7C4C40'):
                if (se.findtext('Identifier')!='defaults' or tag is not None
                        or se.find('FlagAction') is not None or se.find('FlagSubFunctions') is not None):
                    self.error('Switch: unexpected default subfunction signature',d,key)
            else:self.error('Switch: unexpected subfunction signature',d,key)
        parameter=e.findall('Parameter')
        if len(parameter)!=1 or parameter[0].get('Type')!='Param':self.error('Switch: exactly one selector argument required',d,key)
        spd,spk,spe=self.switch_param(parameter[0],d,key,('Ntve','B4ACF12A'))
        if self.switch_expr_type(spd,spk,spe,d,key)!='string':self.error('Switch: string selector required',d,key)
        if not statement:self.error('Switch: standalone Switch is not an expression',d,key)
        selector=self.expr(spd,spk,spe)
        chain=[]; defaults=[]
        for child in e.findall('FunctionCall'):
            cd,ck,ce=self.resolve(child,d,key)
            if ce.find('Disabled') is not None:
                # Disabled child skipped before its role is read; keep existing subtree resolution.
                for inner in ce.findall('FunctionCall'):
                    if inner.get('Library')==ce.get('Library'):self.resolve(inner,cd,ck)
                continue
            sub=ce.find('SubFunctionType')
            _,sk,_=self.resolve(sub,cd,ck) if sub is not None else (None,None,None)
            if sk==('Ntve','SubFuncType','AD43BC93'):
                # Roles are independent groups: the template emits #SUBFUNCS(cases) then
                # #SUBFUNCS(defaults), so physical interleaving order carries no meaning; only the
                # relative order within each role is preserved.
                result=self.native_switch_case(cd,ck,ce)
                if result is not None:chain.append(result)
            elif sk==('Ntve','SubFuncType','3E7C4C40'):
                # Defaults are ordered actions; multiple default children are all emitted in order.
                if {c.tag for c in ce}-{'FunctionDef','Parameter','FunctionCall','SubFunctionType','Disabled','ScriptCode','Comment'}:
                    self.error('Switch: foreign default role',d,key)
                code=self.call(cd,ck,ce,True)
                if code:defaults.append(code)
            else:self.error('Switch: foreign child role',d,key)
        temp=self.switch_temp(d,key)
        parts=[]
        for i,(value,actions) in enumerate(chain):
            parts.append(('if ' if i==0 else 'else if ')+'('+temp+' == '+value+') {\n'+'\n'.join(actions)+'\n}')
        if defaults:
            block='{\n'+'\n'.join(defaults)+'\n}'
            parts.append(('else ' if parts else '')+block)
        self.mapping().used.append({'definition':list(k),'name':'Switch','kind':'GUI native control flow',
                                    'path':str(dd.path),'sha256':dd.sha256,'call_site':list(key)})
        return temp+' = '+selector+';\n'+'\n'.join(parts)

    def native_switch_case(self,d,key,e):
        # A Switch child: resolve its FunctionDef so definition element (cf) and call metadata (e) stay
        # separate. Disabled cases never open an else branch; the caller already skips them and GUI
        # prevalidation resolves references.
        if e.find('Disabled') is not None:return None
        cd,ck,cf=self.resolve(e.find('FunctionDef'),d,key)
        if ck!=('Ntve','FunctionDef','3A1227AB'):self.error('Switch: foreign case definition',d,key)
        self._switch_signature(cf,d,key,'#IFSUBFUNC(notfirst,else)if(#AUTOVAR(val,parent)==#PARAM(value)){#SUBFUNCS(actions)}',
                               {'Identifier','Label','FlagAction','FlagSubFunctions','FlagHidden','Parameter','SubFunctionType','ScriptCode'},['FlagAction','FlagSubFunctions','FlagHidden'])
        if cf.findtext('Identifier')!='SwitchCase':self.error('Switch: foreign case definition',d,key)
        refs=cf.findall('Parameter')
        qpd,qpk,qpe=self.resolve(refs[0],cd,ck) if len(refs)==1 else (None,None,None)
        qdt=qpe.find('ParameterType/Type') if qpe is not None else None
        if (qpk!=('Ntve','ParamDef','9A8F1093') or qpe.findtext('Identifier')!='value' or qdt is None
                or set(qdt.attrib)!={'Value'} or len(qdt) or qdt.get('Value')!='sameasparent'
                or {c.tag for c in qpe}-{'Identifier','ParameterType'}):
            self.error('Switch case: unexpected parameter signature',d,key)
        refs=cf.findall('SubFunctionType')
        gpd,gpk,gpe=self.resolve(refs[0],cd,ck) if len(refs)==1 else (None,None,None)
        if (gpk!=('Ntve','SubFuncType','363CE97C') or gpe.findtext('Identifier')!='actions' or gpe.find('Action') is None
                or gpe.find('FunctionDef') is not None):
            self.error('Switch case: actions role required',d,key)
        params=e.findall('Parameter')
        if len(params)!=1 or params[0].get('Type')!='Param':self.error('Switch: case requires exactly one value',d,key)
        vpd,vpk,vpe=self.switch_param(params[0],d,key,('Ntve','9A8F1093'))
        if self.switch_expr_type(vpd,vpk,vpe,d,key)!='string':self.error('Switch case: unsupported case value type',d,key)
        # Proven string expression, evaluated only when its case is reached.
        code=self.expr(vpd,vpk,vpe)
        actions=[]
        for inner in e.findall('FunctionCall'):
            id_,ik,ie=self.resolve(inner,d,key)
            sub=ie.find('SubFunctionType')
            _,sk2,_=self.resolve(sub,id_,ik) if sub is not None else (None,None,None)
            if sk2!=('Ntve','SubFuncType','363CE97C'):self.error('Switch case: foreign action role',d,key)
            emitted=self.call(id_,ik,ie,True)
            if emitted:actions.append(emitted)
        return code,actions


    def playergroup(self,d,key,dd,k,e,f,values,definitions,statement):
        # Exact NativeLib player-group control flow only, both handlers in one place. Returns None for
        # every other definition so the generic paths in _call stay untouched.
        if k==('Ntve','FunctionDef','8570CA61'):
            # Current cursor of the nearest enclosing exact player-group loop, from the active
            # per-function/trigger scope only. Template metadata must match exactly; no expansion.
            if (f.findtext('Identifier')!='PlayerGroupLoopCurrent' or statement or len(values)!=0
                    or {c.tag for c in f}-{'Identifier','Label','FlagCall','FlagOperator','ReturnType','ScriptCode'}
                    or any(len(f.findall(tag))!=1 or len(f.find(tag)) or f.find(tag).attrib for tag in ('FlagCall','FlagOperator'))
                    or len(f.findall('ReturnType'))!=1 or len(f.find('ReturnType'))!=1
                    or len(f.findall('ScriptCode'))!=1
                    or len(f.findall('Label'))>1
                    or (f.find('Label') is not None and (len(f.find('Label')) or f.find('Label').attrib.get('Type')!='Label'))
                    or self.mapping().raw_type(f,dd,k,'ReturnType')!='int'
                    or (f.findtext('ScriptCode') or '').strip()!='#AUTOVAR(var,ancestor:PickEachPlayerInGroup)'
                    or getattr(self,'playergroup_cursor',None) is None):
                self.error('player-group cursor requires the exact NativeLib template inside an exact player-group loop',dd,k)
            return self.playergroup_cursor
        if k!=('Ntve','FunctionDef','5084725D'):return None
        # Exact PickEachPlayerInGroup: ONE outer group Parameter (42AB3EFD, playergroup, arg already
        # compiled into values[0]) and ONE actions role (DEA91B62); every direct child is that role.
        if (f.findtext('Identifier')!='PickEachPlayerInGroup' or not statement or len(values)!=1
                or {c.tag for c in f}-{'Identifier','Label','FlagAction','FlagSubFunctions','FlagAllowBreak','Parameter','SubFunctionType','ScriptCode','Comment'}
                or any(f.find(tag) is None for tag in ('FlagAction','FlagSubFunctions','FlagAllowBreak'))
                or any(len(f.findall(tag))!=1 or len(f.find(tag)) or f.find(tag).attrib for tag in ('FlagAction','FlagSubFunctions','FlagAllowBreak'))
                or len(f.findall('Identifier'))!=1 or len(f.find('Identifier')) or len(f.findall('ScriptCode'))!=1
                or len(f.findall('Label'))>1
                or (f.find('Label') is not None and (len(f.find('Label')) or f.find('Label').attrib.get('Type')!='Label'))
                or re.sub(r'\s+','',f.findtext('ScriptCode') or '')!='#AUTOVAR(g,playergroup)=#PARAM(group);#AUTOVAR(var)=-1;while(true){#AUTOVAR(var)=PlayerGroupNextPlayer(#AUTOVAR(g),#AUTOVAR(var));if(#AUTOVAR(var)<0){break;}#SUBFUNCS(actions)}'
                or getattr(self,'playergroup_scopes',None) is None or not self.playergroup_scopes):
            self.error('unsupported player-group loop template',dd,k)
        pd,pk,pe=definitions[0]
        ptys=pe.findall('ParameterType'); ptype=ptys[0].find('Type') if len(ptys)==1 else None
        if (pk!=('Ntve','ParamDef','42AB3EFD') or pe.findtext('Identifier')!='group'
                or {c.tag for c in pe}-{'Identifier','ParameterType','Default'}
                or len(pe.findall('Identifier'))!=1 or len(pe.find('Identifier'))
                or len(ptys)!=1 or len(ptys[0])!=1 or ptype is None or set(ptype.attrib)!={'Value'}
                or len(ptype) or ptype.get('Value')!='playergroup'
                or len(pe.findall('Default'))>1 or (pe.findall('Default') and len(pe.find('Default')))):
            self.error('unsupported player-group loop parameter signature',dd,k)
        groups=f.findall('SubFunctionType')
        if len(groups)!=1:
            self.error('unsupported player-group loop subfunction signature',dd,k)
        sd,sk,se=self.resolve(groups[0],dd,k)
        if (sk!=('Ntve','SubFuncType','DEA91B62') or se.findtext('Identifier')!='actions'
                or {c.tag for c in se}!={'Identifier','Action'} or len(se.findall('Identifier'))!=1
                or len(se.find('Identifier')) or len(se.findall('Action'))!=1 or len(se.find('Action'))):
            self.error('unsupported player-group loop subfunction signature',dd,k)
        for child in e.findall('FunctionCall'):
            cd,ck,ce=self.resolve(child,d,key)
            sub=ce.find('SubFunctionType')
            _,rk,_=self.resolve(sub,cd,ck) if sub is not None else (None,None,None)
            if rk!=sk:self.error('player-group loop accepts only actions children',d,key)
        temp='auto_loop_pg_'+str(len(self.playergroup_scopes[-1])+1)
        group=temp+'_group'; cursor=temp+'_cursor'
        previous_cursor=self.playergroup_cursor
        self.playergroup_scopes[-1].append((group,cursor))
        self.playergroup_cursor=cursor
        depth=getattr(self,'loop_depth',0)
        self.loop_depth=depth+1
        try:
            actions=[code for code in (self.call(*self.resolve(child,d,key), True) for child in e.findall('FunctionCall')) if code]
        finally:
            self.loop_depth=depth
            self.playergroup_cursor=previous_cursor
        next_player=self.mapping().bind('PlayerGroupNextPlayer','int',['playergroup','int'],[group,cursor],False,dd,k,k)
        return (group+' = '+values[0]+';\n'+cursor+' = -1;\nwhile (true) {\n'+cursor+' = '+next_player+';\n'
                'if ('+cursor+' < 0) { break; }\n'+'\n'.join(actions)+'\n}')

    def call(self,d,key,e,statement=True,event_trigger=None):
        if key[1]=='Comment':
            if not statement:self.error('GUI comment used as expression',d,key)
            return ''
        if e.find('Disabled') is not None:return ''
        identity=(str(d.path),key)
        if identity in self.stack:self.error('recursive expression/call instance',d,key)
        self.stack.add(identity)
        self.call_sites.append((d.standard, {'path':str(d.path),'node':list(key)}))
        try:return self._call(d,key,e,statement,event_trigger)
        except SC2Error as exc:
            sites=[site for standard,site in self.call_sites if not standard]
            exc.details.setdefault('call_site',sites[-1] if sites else self.call_sites[-1][1])
            raise
        finally:
            self.stack.remove(identity)
            self.call_sites.pop()

    def _call(self,d,key,e,statement,event_trigger=None):
        from .trigger_structures import valid_labels
        if not valid_labels(self,d,key,e):self.error('invalid call label metadata',d,key)
        unknown={c.tag for c in e}-{'FunctionDef','Parameter','FunctionCall','SubFunctionType','Disabled','ScriptCode','Comment','Label'}
        if unknown:self.error('unsupported call fields: '+','.join(sorted(unknown)),d,key)
        dd,k,f=self.resolve(e.find('FunctionDef'),d,key)
        if self.catalog_only and dd.standard!='Ntve' and str(dd.component).casefold()!=self.primary:
            self.error('catalog-only probes cannot call dependency GUI functions',d,key)
        name=f.findtext('Identifier')
        # Keep established emitters stable while progressively routing additional
        # source-bound forms through the shared template language.
        from .trigger_templates import render_call, value_type, contains_continue
        templates={'IfThen','IfThenElse','IfThenElseIf','IfThenMultiple','CombineTextMultiple','CombineStringsMultiple',
                   'ComparisonMultiple','ArithmeticIntMultiple','ArithmeticRealMultiple',
                    'ForEachReal','PickEachInteger','Continue','IntLoopCurrent','While2',
                   'Not','And','Or','WaitForCondition','IncrementReal','SetVariableParam','ForEachUnitInGroup',
                   'ConvertPresetToIdentifier'}
        bounded_wait=k==('Ntve','FunctionDef','01DD8AFF') and name=='WaitForConditionWithMaximumDuration'
        use_template=((name in templates or bounded_wait) and bool(f.findtext('ScriptCode')))
        if (k[0]=='Ntve' and re.search(r'\b(?:for|while)\s*\(',f.findtext('ScriptCode') or '')
                and contains_continue(self,d,key,e)):
            use_template=True
        if name in {'UnitGroupLoopCurrent','PlayerGroupLoopCurrent'} and any(
                frame['name']=='PickEach'+('UnitInGroup' if name=='UnitGroupLoopCurrent' else 'PlayerInGroup')
                for frame in self.template_frames):
            use_template=True
        if k==('Ntve','FunctionDef','C0083258'):
            use_template=True
        if f.find('ScriptCode') is not None and any(self.resolve(p,dd,k)[2].find('ParamFlagMultiple') is not None
                                                   for p in f.findall('Parameter') if p.get('Type')!='Comment'):
            use_template=True
        if k==('Ntve','FunctionDef','91C49196'):
            use_template=True
        if k==('Ntve','FunctionDef','3A1227AB') and self.template_frames:
            use_template=True
        if use_template:
            return render_call(self,d,key,e,dd,k,f,statement)
        difficulty_templates={('Ntve','FunctionDef','BD0E4598'):'(PlayerDifficulty(1)==#PARAM(difficulty))',
                              ('Ntve','FunctionDef','3A3B8C53'):'(PlayerDifficulty(1)==#PARAM(difficulty1)||PlayerDifficulty(1)==#PARAM(difficulty2))'}
        if f.find('FlagCustomScript') is not None and k not in difficulty_templates:
            code=e.findtext('ScriptCode')
            if code is None:self.error('missing Custom Script',d,key)
            # Editor B98370 strips the XML margin before compiling a block.
            # Only guard the observed multiline native action, not inline text.
            if (k == ('Ntve','FunctionDef','00000123') and code.startswith('\n')
                    and any(line.strip() and not line[0].isspace()
                            for line in code.splitlines()[1:])):
                self.error('ScriptCode: unindented multiline action, use 12 spaces of XML indentation',d,key)
            return code
        args={}
        for p in e.findall('Parameter'):
            pd,pk,pe=self.resolve(p,d,key)
            definition=pe.find('ParameterDef')
            fd,fk,fe=self.resolve(definition,pd,pk)
            if fk in args:self.error('duplicate argument',d,key)
            args[fk]=(self.expr(pd,pk,pe),pd,pk,pe)
        values=[]
        argument_nodes=[]
        definitions=[]
        scope={}
        for p in f.findall('Parameter'):
            if p.get('Type')=='Comment':continue
            pd,pk,pe=self.resolve(p,dd,k)
            if pk not in args:
                raise SC2Error('trigger_argument_missing','missing explicit argument',path=str(d.path),node=list(key),
                               function=name,definition=list(k),expected_parameter=list(pk),actual_parameters=[list(a) for a in args])
            value,arg_doc,arg_key,arg=args.pop(pk)
            values.append(value)
            argument_nodes.append((arg_doc,arg_key,arg))
            definitions.append((pd,pk,pe))
            scope[(str(pd.path),pk)] = values[-1]
        if args:
            raise SC2Error('trigger_argument_foreign','foreign argument',path=str(d.path),node=list(key),
                           function=name,definition=list(k),actual_parameters=[list(a) for a in args])
        if k in {('Ntve','FunctionDef','D8A21F36'), ('Ntve','FunctionDef','898E65C3')}:
            start = k[2] == 'D8A21F36'
            params = ['4F3FEDDF','E3FCBA53'] if start else ['9904C380']
            if (not statement or f.find('FlagCustomAI') is None or [pk[2] for _,pk,_ in definitions] != params
                    or values[0] not in {json.dumps(ai) for ai in self.campaign_ai}):
                self.error('unsupported CustomAI action',d,key)
            if start:
                return 'cai_start('+values[0]+', '+values[1]+');'
            return 'cai_waves_stop('+values[0]+');'
        if k == ('Ntve','FunctionDef','DF489D52'):
            if (statement or name != 'StringToText24' or f.find('FlagOperator') is None
                    or f.find('ReturnType/Type[@Value="string"]') is None
                    or [pk for _,pk,_ in definitions] != [('Ntve','ParamDef','D40AB0B4')]
                    or definitions[0][2].find('ParameterType/Type[@Value="fontstyle"]') is None):
                self.error('unsupported font style conversion',dd,k)
            return '('+values[0]+')'
        if k==('Ntve','FunctionDef','3152CF4A'):
            if (statement or name!='ConvertPresetToReal' or f.find('FlagOperator') is None
                    or f.find('FlagCall') is None or f.find('ScriptCode') is not None
                    or f.find('ReturnType/Type[@Value="fixed"]') is None
                    or [pk for pd,pk,pe in definitions]!=[('Ntve','ParamDef','C9C278F2')]
                    or definitions[0][2].find('ParameterType/Type[@Value="anypreset"]') is None
                    or definitions[0][2].find('ParameterType/VariableType[@Value="fixed"]') is None):
                self.error('unsupported real preset conversion',dd,k)
            pd,pk,pe=self.resolve(e.find('Parameter'),d,key)
            if value_type(self,pd,pk,pe)!='fixed':self.error('real conversion requires fixed preset',d,key)
            return '('+values[0]+')'
        if k==('Ntve','FunctionDef','7D278C76'):
            if (not statement or name!='BankPreload' or e.findall('FunctionCall')
                    or [p[1] for p in definitions]!=[('Ntve','ParamDef','437A2BAF'),('Ntve','ParamDef','6B3940B7')]):
                self.error('unsupported bank preload shape',d,key)
            try:bank=json.loads(values[0]);player=int(values[1])
            except (ValueError,TypeError):self.error('bank preload requires literal name and player',d,key)
            if (not isinstance(bank,str) or not re.fullmatch(r'[A-Za-z0-9 _-]{1,128}',bank)
                    or not re.fullmatch(r'\d+',values[1]) or not 1<=player<=16):
                self.error('unsupported bank preload literal',d,key)
            item={'name':bank,'player':player}
            if item not in self.bank_preloads:self.bank_preloads.append(item)
            return ''
        if k in _CATALOG_STRING_OPERATORS:
            from sc2_triggers import ref_key
            expected_name, result_type, parameter_id = _CATALOG_STRING_OPERATORS[k]
            parameter_key = ('Ntve', 'ParamDef', parameter_id)
            result = f.find('ReturnType/Type')
            source = f.find('ReturnType/TypeElement')
            if (statement or name != expected_name or f.find('FlagOperator') is None
                    or result is None or result.get('Value') != result_type
                    or source is None or ref_key(source, k) != parameter_key
                    or [item[1] for item in definitions] != [parameter_key]
                    or definitions[0][2].find('ParameterType/Type[@Value="string"]') is None):
                self.error('unsupported catalog string conversion', dd, k)
            # Catalog entry and field-path markers are GUI types over a Galaxy string expression.
            return values[0]
        if k in difficulty_templates:
            if statement or len(values)!=(1 if k[2]=='BD0E4598' else 2) or re.sub(r'\s+','',f.findtext('ScriptCode') or '')!=difficulty_templates[k]:
                self.error('unsupported difficulty template',dd,k)
            current=self.mapping().bind('PlayerDifficulty','int',['int'],['1'],False,d,key,k,dd)
            return '('+' || '.join(current+' == '+value for value in values)+')'
        # NativeLib retains GUI compatibility bodies for older builds. Prefer an
        # actual declaration in the current include closure when one exists.
        mapped_name=name if f.find('FlagNative') is not None else self.symbol(dd,k)
        if (k[0]=='Ntve' and f.find('FunctionCall') is not None
                and f.find('FlagSubFunctions') is None and f.find('FlagOperator') is None
                and getattr(self.mapping(),'candidates',lambda n:[])(mapped_name)):
            try:
                result=self.mapping().bind(mapped_name,self.mapping().raw_type(f,dd,k,'ReturnType'),
                        [self.mapping().raw_type(pe,pd,pk,'ParameterType') for pd,pk,pe in definitions],
                        values,statement,d,key,k,dd)
            except SC2Error as exc:
                # Older GUI signatures can need a compatibility body even when
                # the current native name exists (for example PowerLevel).
                if exc.code!='trigger_binding_mismatch' or f.find('FlagNative') is None:raise
            else:return result+';' if statement else result
        if f.find('FlagNative') is not None and f.find('FunctionCall') is not None:
            allowed={'Identifier','Label','Deprecated','FlagNative','FlagAction','FlagCall','FlagCondition','FlagEvent','ReturnType','Parameter','FunctionCall','Internal','Comment','Variable'}
            if any(child.tag not in allowed for child in f):self.error('unsupported compatibility template fields',d,key)
            children=[ref for ref in f.findall('FunctionCall') if ref.get('Type')!='Comment']
            if not statement and len(children)!=1:self.error('compatibility expression requires exactly one call',d,key)
            initializers=[]
            for ref in f.findall('Variable'):
                vd,vk,v=self.resolve(ref,dd,k)
                if vk[1]=='Comment':continue
                if not statement or not self.template_locals:
                    self.error('compatibility locals require an action scope',d,key)
                symbol='autoCompat_'+key[2]+'_'+self.symbol(vd,vk).removeprefix('lib'+vk[0]+'_')
                self.template_locals[-1][symbol]=self.typ(v,vd,vk,'VariableType')
                scope[(str(vd.path),vk)]=symbol
                if v.find('Value') is not None:initializers.append((symbol,vd,vk,v.find('Value')))
            self.parameter_scopes.append(scope)
            try:
                output=[symbol+' = '+self.param(ref,vd,vk)+';' for symbol,vd,vk,ref in initializers]
                for ref in children:
                    cd,ck,ce=self.resolve(ref,dd,k)
                    output.append(self.call(cd,ck,ce,statement,event_trigger))
            finally:self.parameter_scopes.pop()
            self.mapping().used.append({'definition':list(k),'name':name,'kind':'GUI compatibility body',
                                        'path':str(dd.path),'sha256':dd.sha256,'call_site':list(key)})
            return '\n'.join(output)
        if k==('Ntve','FunctionDef','91C49196'):
            # Exact native string Switch is resolved here, before the generic FlagSubFunctions walk.
            return self.native_switch(d,key,e,statement)
        if k in {('Ntve','FunctionDef','5084725D'),('Ntve','FunctionDef','8570CA61')}:
            # Exact NativeLib player-group loop/cursor handlers; values[0] is already compiled and the
            # actions children are walked here instead of the generic subfunction walk.
            return self.playergroup(d,key,dd,k,e,f,values,definitions,statement)
        if k==('Ntve','FunctionDef','19CE733E'):
            current=getattr(self,'unitgroup_cursor',None)
            if (statement or values or current is None or name!='UnitGroupLoopCurrent'
                    or re.sub(r'\s+','',f.findtext('ScriptCode') or '')!='#AUTOVAR(var,ancestor:PickEachUnitInGroup)'):
                self.error('unit-group cursor requires its native loop',dd,k)
            return current
        if k==('Ntve','FunctionDef','C4DC760C'):
            template='#AUTOVAR(g,unitgroup)=#PARAM(group);#AUTOVAR(u)=UnitGroupCount(#AUTOVAR(g),c_unitCountAll);for(;;#AUTOVAR(u)-=1){#AUTOVAR(var,unit)=UnitGroupUnitFromEnd(#AUTOVAR(g),#AUTOVAR(u));if(#AUTOVAR(var)==null){break;}#SUBFUNCS(actions)}'
            if (not statement or name!='PickEachUnitInGroup' or len(values)!=1
                    or [p[1] for p in definitions]!=[('Ntve','ParamDef','F96B466D')]
                    or re.sub(r'\s+','',f.findtext('ScriptCode') or '')!=template
                    or not getattr(self,'unitgroup_scopes',None)):
                self.error('unsupported native unit-group loop',dd,k)
            prefix='autoUnit_'+key[2];group=prefix+'_group';index=prefix+'_index';cursor=prefix+'_unit'
            self.unitgroup_scopes[-1].append((group,index,cursor))
            previous=getattr(self,'unitgroup_cursor',None);depth=getattr(self,'loop_depth',0)
            self.unitgroup_cursor=cursor;self.loop_depth=depth+1
            actions=[]
            try:
                for child in e.findall('FunctionCall'):
                    cd,ck,ce=self.resolve(child,d,key)
                    _,sk,_=self.resolve(ce.find('SubFunctionType'),cd,ck)
                    if sk!=('Ntve','SubFuncType','9441B8B5'):self.error('foreign unit-group loop branch',cd,ck)
                    actions.append(self.call(cd,ck,ce))
            finally:self.unitgroup_cursor=previous;self.loop_depth=depth
            total=self.mapping().bind('UnitGroupCount','int',['unitgroup','int'],[group,'c_unitCountAll'],False,d,key,k,dd)
            picked=self.mapping().bind('UnitGroupUnitFromEnd','unit',['unitgroup','int'],[group,index],False,d,key,k,dd)
            return group+' = '+values[0]+';\n'+index+' = '+total+';\nwhile (true) {\n'+cursor+' = '+picked+';\nif ('+cursor+' == null) { break; }\n'+'\n'.join(actions)+'\n'+index+' = '+index+' - 1;\n}'
        if f.find('FlagSubFunctions') is not None:
            groups={}
            for ref in f.findall('SubFunctionType'):
                sd,sk,se=self.resolve(ref,dd,k); groups[sk]=[se.findtext('Identifier'),[]]
            for child in e.findall('FunctionCall'):
                cd,ck,ce=self.resolve(child,d,key)
                if ck[1]=='Comment':continue
                _,sk,_=self.resolve(ce.find('SubFunctionType'),cd,ck)
                if sk not in groups:self.error('foreign subfunction type',d,key)
                role=groups[sk][0]
                entering_loop=((role or '').lower()=='actions' and k[0]=='Ntve' and (name in {'RepeatForever','While'} or (k==('Ntve','FunctionDef','66474248') and name=='ForEachInteger') or k==('Ntve','FunctionDef','00000349')))
                previous_depth=getattr(self,'loop_depth',0)
                if entering_loop:self.loop_depth=previous_depth+1
                try:
                    code=self.call(cd,ck,ce,(role or '').lower() not in {'if','conditions','cond'})
                finally:
                    if entering_loop:self.loop_depth=previous_depth
                if code:groups[sk][1].append(code)
            byname={n:v for n,v in groups.values()}
            if k==('Ntve','FunctionDef','75796BFD'):
                # Exact native ActionGroup: the 'comment' string only labels the GUI, so the compiled
                # argument is intentionally unused; actions were already compiled by the generic
                # subfunction walk above and are flattened in order without adding traversal depth.
                # Official Label metadata and a ParamDefault on the comment ParamDef stay accepted.
                sfrefs=f.findall('SubFunctionType')
                if not (len(sfrefs)==1
                        and {c.tag for c in f} <= {'Identifier','Label','Comment','FlagAction','FlagSubFunctions','Parameter','SubFunctionType','ScriptCode'}
                        and all(len(f.findall(t))==1 for t in ('Identifier','FlagAction','FlagSubFunctions','Parameter','SubFunctionType','ScriptCode'))):
                    self.error('unsupported native ActionGroup template',dd,k)
                sd,sk,se=self.resolve(sfrefs[0],dd,k)
                if not (sk==('Ntve','SubFuncType','C4F06699')
                        and {c.tag for c in se}=={'Identifier','Action'}
                        and len(se.findall('Identifier'))==1 and se.findtext('Identifier')=='actions'
                        and len(se.findall('Action'))==1 and se.find('Action').attrib=={} and len(se.find('Action'))==0
                        and list(groups)==[sk] and groups[sk][0]=='actions'):
                    self.error('unsupported native ActionGroup subfunction',dd,k)
                if not (name=='ActionGroup' and statement and len(values)==1
                        and len(definitions)==1 and definitions[0][1]==('Ntve','ParamDef','459BACBC')
                        and len(definitions[0][2].findall('Identifier'))==1
                        and definitions[0][2].findtext('Identifier')=='comment'
                        and self.mapping().raw_type(definitions[0][2],definitions[0][0],definitions[0][1],'ParameterType')=='string'
                        and re.sub(r'\s+','',f.findtext('ScriptCode') or '')=='#SUBFUNCS(actions)'
                        and f.find('FlagAction').attrib=={} and len(f.find('FlagAction'))==0
                        and f.find('FlagNative') is None and f.find('ReturnType') is None):
                    self.error('unsupported native ActionGroup template',dd,k)
                return '\n'.join(byname.get('actions',[]))
            if k==('Ntve','FunctionDef','74DFFAD8'):
                if (not statement or name!='ActionQueueAdd' or definitions
                        or set(byname)!={'Actions'}
                        or re.sub(r'\s+','',f.findtext('ScriptCode') or '')!='TriggerQueueEnter();#SUBFUNCS(Actions)TriggerQueueExit();'):
                    self.error('unsupported action queue template',dd,k)
                enter=self.mapping().bind('TriggerQueueEnter','void',[],[],True,d,key,k,dd)
                leave=self.mapping().bind('TriggerQueueExit','void',[],[],True,d,key,k,dd)
                return enter+';\n'+'\n'.join(byname['Actions'])+'\n'+leave+';'
            if k[0]=='Ntve' and name=='IfThenElse':
                cond=' && '.join(byname.get('if',[])) or 'true'
                return 'if ('+cond+') {\n'+'\n'.join(byname.get('then',[]))+'\n} else {\n'+'\n'.join(byname.get('else',[]))+'\n}'
            if k[0]=='Ntve' and name=='RepeatForever':return 'while (true) {\n'+'\n'.join(byname.get('actions',[]))+'\n}'
            if k==('Ntve','FunctionDef','00000349') and name=='Repeat':
                # Exact native counted Repeat: ONE int Parameter (count) and ONE 'actions' role. The count
                # expression is compiled once into values[0] and cached in this activation's own
                # function-scope temp at the original action position; a second temp is the 1-based
                # cursor. No clamp: zero/negative counts do zero iterations.
                if (not statement or len(values)!=1
                        or {c.tag for c in f}-{'Identifier','Label','FlagAction','FlagSubFunctions','FlagAllowBreak','Parameter','SubFunctionType','ScriptCode','Comment'}
                        or any(f.find(tag) is None for tag in ('FlagAction','FlagSubFunctions','FlagAllowBreak'))
                        or any(len(f.findall(tag))!=1 or len(f.find(tag)) or f.find(tag).attrib for tag in ('FlagAction','FlagSubFunctions','FlagAllowBreak'))
                        or len(f.findall('Identifier'))!=1 or len(f.find('Identifier'))
                        or len(f.findall('ScriptCode'))!=1
                        or len(f.findall('Label'))>1
                        or (f.find('Label') is not None and (len(f.find('Label')) or f.find('Label').attrib.get('Type')!='Label'))
                        or re.sub(r'\s+','',f.findtext('ScriptCode') or '')!='#INITAUTOVAR(n,count)for(#AUTOVAR(i)=1;#AUTOVAR(i)<=#AUTOVAR(n);#AUTOVAR(i)+=1){#SUBFUNCS(actions)}'
                        or f.find('FlagNative') is not None or f.find('ReturnType') is not None
                        or len(definitions)!=1 or definitions[0][1]!=('Ntve','ParamDef','00000677')
                        or set(byname)!={'actions'}):
                    self.error('unsupported counted Repeat template',dd,k)
                pe=definitions[0][2]
                ptys=pe.findall('ParameterType'); ptype=ptys[0].find('Type') if len(ptys)==1 else None
                if (pe.findtext('Identifier')!='count'
                        or {c.tag for c in pe}-{'Identifier','ParameterType','Default','Limits'}
                        or len(pe.findall('Identifier'))!=1 or len(pe.find('Identifier'))
                        or len(ptys)!=1 or len(ptys[0])!=1 or ptype is None or set(ptype.attrib)!={'Value'}
                        or len(ptype) or ptype.get('Value')!='int'):
                    self.error('unsupported counted Repeat parameter signature',dd,k)
                groups=f.findall('SubFunctionType')
                sd,sk,se=self.resolve(groups[0],dd,k) if len(groups)==1 else (None,None,None)
                if (len(groups)!=1 or sk!=('Ntve','SubFuncType','00000008') or se.findtext('Identifier')!='actions'
                        or {c.tag for c in se}!={'Identifier','Action'}
                        or len(se.findall('Identifier'))!=1 or len(se.find('Identifier'))
                        or len(se.findall('Action'))!=1 or len(se.find('Action'))):
                    self.error('unsupported counted Repeat subfunction signature',dd,k)
                cache=self.foreach_temp(dd,k); cursor=self.foreach_temp(dd,k)
                body='\n'.join(byname['actions'])
                return cache+' = '+values[0]+';\n'+cursor+' = 1;\nwhile ('+cursor+' <= '+cache+') {\n'+body+'\n'+cursor+' = '+cursor+' + 1;\n}'
            if k[0]=='Ntve' and name=='While':return 'while ('+(' && '.join(byname.get('Conditions',[])) or 'true')+') {\n'+'\n'.join(byname.get('Actions',[]))+'\n}'
            if k==('Ntve','FunctionDef','66474248') and name=='ForEachInteger':
                if not (statement and len(values)==4 and [definitions[i][2].findtext('Identifier') for i in range(len(definitions))]==['var','s','e','increment'] and all(f.find(t) is not None for t in ('FlagAction','FlagSubFunctions','FlagAllowBreak')) and re.sub(r'\s+','',f.findtext('ScriptCode') or '')=='#INITAUTOVAR(ae,e)#INITAUTOVAR(ai,increment)#PARAM(var)=#PARAM(s);for(;((#AUTOVAR(ai)>=0&&#PARAM(var)<=#AUTOVAR(ae))||(#AUTOVAR(ai)<0&&#PARAM(var)>=#AUTOVAR(ae)));#PARAM(var)+=#AUTOVAR(ai)){#SUBFUNCS(actions)}'):
                    self.error('unsupported control-flow template',dd,k)
                var,start,end,step=values
                # var stays a simple identifier; step stays a non-zero decimal constant literal.
                # start/end are already compiled int expressions (constant, variable or function call).
                if (not re.match(r'^[A-Za-z_]\w*$',var) or not re.match(r'^-?[0-9]+$',step) or int(step)==0
                        or not start or start[0] in ';{}' or not end or end[0] in ';{}'):
                    self.error('ForEachInteger: unsupported dynamic/zero-step loop (int start/end expressions, non-zero decimal integer literal step and simple identifier var required)',dd,k)
                if re.match(r'^-?[0-9]+$',start) and re.match(r'^-?[0-9]+$',end):
                    op='<=' if int(step)>0 else '>='
                    return var+' = '+start+';\nwhile ('+var+' '+op+' '+end+') {\n'+'\n'.join(byname.get('actions',[]))+'\n'+var+' = '+var+' + ('+step+');\n}'
                # #INITAUTOVAR(ae,e)#INITAUTOVAR(ai,increment)#PARAM(var)=#PARAM(s): a non-literal compiled
                # end is cached once in this loop's own function-scope temp, before start is assigned, so
                # edits to the end variable inside the body cannot move this activation's inclusive bound.
                if not re.match(r'^-?[0-9]+$',end):
                    ae=self.foreach_temp(dd,k); end_bound=ae
                    head=ae+' = '+end+';\n'+var+' = '+start+';'
                else:
                    end_bound=end; head=var+' = '+start+';'
                ai='('+step+')'
                cond='(('+ai+' >= 0 && '+var+' <= '+end_bound+') || ('+ai+' < 0 && '+var+' >= '+end_bound+'))'
                return head+'\nwhile ('+cond+') {\n'+'\n'.join(byname.get('actions',[]))+'\n'+var+' = '+var+' + '+ai+';\n}'
            if k[0]=='Ntve' and name in {'And','Or'}:
                return '('+(' && ' if name=='And' else ' || ').join(byname.get('cond',[]))+')' if byname.get('cond') else ('true' if name=='And' else 'false')
            self.error('unsupported control-flow template',dd,k)
        if k[0]=='Ntve' and name=='SetVariable' and len(values)==2:return values[0]+' = '+values[1]+';'
        if k[0]=='Ntve' and name=='Return' and len(values)==1:return 'return '+values[0]+';'
        if (k==('Ntve','FunctionDef','7B4A4D9D') and name=='StopLooping' and statement and not values
                and (f.findtext('ScriptCode') or '').strip()=='#SMARTBREAK'
                and f.find('FlagAction') is not None and f.find('FlagOperator') is not None
                and f.find('ReturnType') is None):
            # B98370's SMARTBREAK is empty outside a lexical loop, including
            # Switch cases (which are lowered to an if/else chain).
            return 'break;' if getattr(self,'loop_depth',0)>0 else ''
        if (k==('Ntve','FunctionDef','00000139') and name=='SkipRemaining' and not values
                and statement and getattr(self,'void_action_scope',False)
                and (f.findtext('ScriptCode') or '').strip()=='return #DEFRETURN;'
                and f.find('FlagAction') is not None and f.find('FlagOperator') is not None
                and f.find('ReturnType') is None):
            return 'return true;' if getattr(self,'trigger_callback_scope',False) else 'return;'
        if k[0]=='Ntve' and name in {'Comparison','ArithmeticInt','ArithmeticReal'} and len(values)==3:
            if values[1] not in {'==','!=','<','>','<=','>=','+','-','*','/','%'}:self.error('invalid operator',d,key)
            return '('+values[0]+' '+values[1]+' '+values[2]+')'
        if k[0]=='Ntve' and name=='CombineStrings' and len(values)==2 and not statement:
            if ((f.findtext('ScriptCode') or '').strip()!='(#PARAM(str1) + #PARAM(str2))'
                    or f.find('FlagOperator') is None
                    or self.mapping().raw_type(f,dd,k,'ReturnType')!='string'
                    or [pe.findtext('Identifier') for _,_,pe in definitions]!=['str1','str2']
                    or any(self.mapping().raw_type(pe,pd,pk,'ParameterType')!='string' for pd,pk,pe in definitions)):
                self.error('unsupported expression template',dd,k)
            return '('+values[0]+' + '+values[1]+')'
        if k==('Ntve','FunctionDef','A0F31305'):
            if (name!='IncrementInteger' or not statement or len(values)!=3
                    or re.sub(r'\s+','',f.findtext('ScriptCode') or '')!='#PARAM(var)#PARAM(operator)=#PARAM(val);'
                    or f.find('FlagAction') is None or f.find('FlagOperator') is None
                    or f.find('ReturnType') is not None
                    or [pk for pd,pk,pe in definitions]!=[('Ntve','ParamDef','7B3B0884'),('Ntve','ParamDef','5BFF7323'),('Ntve','ParamDef','6725C0EB')]
                    or values[1] not in {'+','-','*','/','%'}):
                self.error('unsupported native IncrementInteger template',dd,k)
            # values[0] must be a direct Variable reference bound to the var Parameter (7B3B0884).
            refs=[]
            for ref in e.findall('Parameter'):
                pd,pk,pe=self.resolve(ref,d,key)
                _,binding_key,_=self.resolve(pe.find('ParameterDef'),pd,pk)
                if binding_key==('Ntve','ParamDef','7B3B0884'):refs.append((pd,pk,pe))
            if len(refs)!=1:self.error('unsupported native IncrementInteger lvalue',d,key)
            pd,pk,pe=refs[0]
            targets=[c for c in pe if c.tag in {'Variable','FunctionCall','Value','Parameter','Preset'}]
            if len(targets)!=1 or targets[0].tag!='Variable':
                self.error('unsupported native IncrementInteger lvalue',d,key)
            vd,vk,ve=self.resolve(targets[0],pd,pk)
            if pe.find('StructMember') is not None:
                from .trigger_structures import member_target
                vd,vk,ve,_=member_target(self,pd,pk,pe)
            if (vk[1]!='Variable' or self.mapping().type(ve,vd,vk,'VariableType')!='int'
                    or ve.find('VariableType/Constant') is not None):
                self.error('unsupported native IncrementInteger lvalue',d,key)
            return values[0]+' '+values[1]+'= '+values[2]+';'
        if k==('Ntve','FunctionDef','E4B86923'):
            # Exact Ntve StringToText2 E4B86923 is a GUI operator, not a callable native: no Galaxy
            # libNtve_gf_StringToText2 exists and the Editor save shows (UserDataGetUpgrade(...)) for
            # the compiled argument. Exact identity only; any signature/metadata drift fails closed.
            fields={'Identifier','Label','FlagCall','FlagOperator','ReturnType','Parameter'}
            ret=f.find('ReturnType'); label=f.find('Label'); plist=f.findall('Parameter')
            if not (not statement and name=='StringToText2' and len(values)==1
                    and {c.tag for c in f}==fields
                    and all(len(f.findall(t))==1 for t in fields)
                    and all(f.find(t).attrib=={} and len(f.find(t))==0 for t in ('FlagCall','FlagOperator'))
                    and label.attrib=={'Type':'Label','Library':'Ntve','Id':'00000014'}
                    and ret.attrib=={} and [c.tag for c in ret]==['Type']
                    and ret.find('Type').attrib=={'Value':'string'} and len(ret.find('Type'))==0
                    and self.mapping().raw_type(f,dd,k,'ReturnType')=='string'
                    and len(plist)==1
                    and plist[0].attrib=={'Type':'ParamDef','Library':'Ntve','Id':'711D5A26'} and len(plist[0])==0
                    and f.find('FlagNative') is None and f.find('ScriptCode') is None):
                self.error('unsupported native StringToText2 operator template',dd,k)
            pd,pk,pe=definitions[0]
            pkids=pe.findall('Identifier'); ptys=pe.findall('ParameterType')
            if not (pk==('Ntve','ParamDef','711D5A26') and len(pkids)==1 and pkids[0].text=='val'
                    and {c.tag for c in pe}=={'Identifier','ParameterType'}
                    and len(ptys)==1 and ptys[0].attrib=={} and len(ptys[0])==1
                    and [c.tag for c in ptys[0]]==['Type']
                    and ptys[0].find('Type').attrib=={'Value':'anygamelink'} and len(ptys[0].find('Type'))==0
                    and self.mapping().raw_type(pe,pd,pk,'ParameterType')=='anygamelink'
                    and self.mapping().type(pe,pd,pk,'ParameterType')=='string'
                    and self.mapping().aliases.get('anygamelink')=='string'):
                self.error('unsupported native StringToText2 parameter signature',dd,k)
            self.mapping().used.append({'definition':list(k),'name':'StringToText2','kind':'GUI operator',
                                        'path':str(dd.path),'sha256':dd.sha256,'call_site':list(key)})
            return '('+values[0]+')'
        if (k==('Ntve','FunctionDef','86E40471') and name=='CombineText' and not statement
                and len(values)==2
                and re.sub(r'\s+','',f.findtext('ScriptCode') or '')=='(#PARAM(text1)+#PARAM(text2))'
                and f.find('FlagCall') is not None and f.find('FlagOperator') is not None
                and f.find('FlagNative') is None
                and self.mapping().raw_type(f,dd,k,'ReturnType')=='text'
                and [pk for pd,pk,pe in definitions]==[('Ntve','ParamDef','174E8B8C'),('Ntve','ParamDef','BD48D330')]
                and [pe.findtext('Identifier') for _,_,pe in definitions]==['text1','text2']
                and all(self.mapping().raw_type(pe,pd,pk,'ParameterType')=='text' for pd,pk,pe in definitions)):
            # CombineText concatenates already-compiled text handles; no StringToText/TextToString or markup evaluation here.
            return '('+values[0]+' + '+values[1]+')'
        if (k==('Ntve','FunctionDef','00000139') and name=='SkipRemaining' and statement and not values
                and getattr(self,'trigger_callback_scope',False)
                and re.sub(r'\s+','',f.findtext('ScriptCode') or '')=='return#DEFRETURN;'):
            return 'return true;'
        if (k==('Ntve','FunctionDef','B71CCE8B') and name=='TransmissionCommentSound' and statement
                and len(values)==1 and re.sub(r'\s+','',f.findtext('ScriptCode') or '')=='//Transmission-#PARAM(sound)'):
            return '// Transmission - '+values[0].replace('\n',' ').replace('\r',' ')
        if k==('Ntve','FunctionDef','1A5B44D4'):
            # Exact Ntve WithinBounds 1A5B44D4 is a GUI comparison operator, not a callable native: the
            # official operator expands to the inclusive range test with the value expression duplicated
            # in the original order (short-circuit && keeps the <= side unevaluated when >= fails).
            fields={'Identifier','Label','FlagCondition','FlagOperator','ReturnType','Parameter','ScriptCode'}
            label=f.find('Label'); ret=f.find('ReturnType'); plist=f.findall('Parameter')
            if not (not statement and name=='WithinBounds' and len(values)==3
                    and {c.tag for c in f}==fields
                    and all(len(f.findall(t))==1 for t in fields-{'Parameter'})
                    and len(plist)==3
                    and all(f.find(t).attrib=={} and len(f.find(t))==0 for t in ('FlagCondition','FlagOperator'))
                    and label.attrib=={'Type':'Label','Library':'Ntve','Id':'00000016'}
                    and ret.attrib=={} and [c.tag for c in ret]==['Type']
                    and ret.find('Type').attrib=={'Value':'bool'} and len(ret.find('Type'))==0
                    and [p.attrib for p in plist]==[{'Type':'ParamDef','Library':'Ntve','Id':i} for i in ('6342B1C3','89A1388B','0C271B21')]
                    and all(len(p)==0 for p in plist)
                    and re.sub(r'\s+','',f.findtext('ScriptCode') or '')=='((#PARAM(value)>=#PARAM(min))&&(#PARAM(value)<=#PARAM(max)))'
                    and f.find('FlagNative') is None):
                self.error('unsupported native WithinBounds operator template',dd,k)
            for (pd,pk,pe),slot,param_name,default in zip(definitions,('6342B1C3','89A1388B','0C271B21'),
                                                           ('value','min','max'),(None,'2704B907','16506488')):
                kids=pe.findall('Identifier'); ptypes=pe.findall('ParameterType'); defaults=pe.findall('Default')
                # The official min/max ParamDefs may carry one empty default Param reference; value never
                # does. A default is optional metadata only: every argument here is already explicit.
                if not (pk==('Ntve','ParamDef',slot) and len(kids)==1 and kids[0].text==param_name
                        and {c.tag for c in pe} in ({'Identifier','ParameterType'},{'Identifier','ParameterType','Default'})
                        and (len(ptypes) or 'ParameterType' not in {c.tag for c in pe})==1
                        and len(ptypes)==1 and ptypes[0].attrib=={} and len(ptypes[0])==1
                        and [c.tag for c in ptypes[0]]==['Type']
                        and ptypes[0].find('Type').attrib=={'Value':'anynumber'} and len(ptypes[0].find('Type'))==0
                        and (not defaults if default is None else len(defaults)==0
                             or (len(defaults)==1
                                 and defaults[0].attrib=={'Type':'Param','Library':'Ntve','Id':default}
                                 and len(defaults[0])==0))):
                    self.error('unsupported native WithinBounds parameter signature',dd,k)
            if self.bindings is not None:
                self.bindings.used.append({'definition':list(k),'name':'WithinBounds','kind':'GUI operator',
                                           'path':str(dd.path),'sha256':dd.sha256,'call_site':list(key)})
            return '(('+values[0]+' >= '+values[1]+') && ('+values[0]+' <= '+values[2]+'))'
        identity_operators={
            ('Ntve','FunctionDef','B843D120'):('StringToText','actormsg','8BEACAD7'),
            ('Ntve','FunctionDef','8051F8E8'):('ConvertStringToGameLink','gamelink','8CF68742'),
        }
        if k in identity_operators:
            expected,result_type,parameter_id=identity_operators[k]
            if (statement or name!=expected or f.find('FlagOperator') is None
                    or f.find('FlagNative') is not None or f.find('ScriptCode') is not None
                    or self.mapping().raw_type(f,dd,k,'ReturnType')!=result_type
                    or [pk for pd,pk,pe in definitions]!=[('Ntve','ParamDef',parameter_id)]
                    or self.mapping().raw_type(definitions[0][2],definitions[0][0],definitions[0][1],'ParameterType')!='string'
                    or self.mapping().aliases.get(result_type)!='string'):
                self.error('unsupported string identity operator',dd,k)
            return '('+values[0]+')'
        if f.find('ScriptCode') is not None or f.find('FlagOperator') is not None:
            self.error('unsupported expression template',dd,k)
        if f.find('FlagNative') is not None:
            if not name or not re.fullmatch(r'[A-Za-z_]\w*',name):self.error('invalid native binding',dd,k)
            is_event=f.find('FlagEvent') is not None
            if is_event and event_trigger is None:self.error('event call requires explicit registration trigger',d,key)
            types=[]
            for i,(pd,pk,pe) in enumerate(definitions):
                parameter_type=self.mapping().raw_type(pe,pd,pk,'ParameterType')
                if parameter_type=='unitref' and values[i]!='null':
                    conversion_name,conversion_type='UnitRefFromUnit','unit'
                    arg_doc,arg_key,arg=argument_nodes[i]
                    variable=arg.find('Variable')
                    if is_event and variable is not None:
                        var_doc,var_key,var=self.resolve(variable,arg_doc,arg_key)
                        if (str(var_doc.path),var_key) in self.global_variables:
                            # Match the Editor's late-bound reference to a global unit slot.
                            variable_type=self.typ(var,var_doc,var_key,'VariableType')
                            if not re.fullmatch(r'unit(?:\[\d+\])*',variable_type):
                                self.error('unit reference requires a unit variable',arg_doc,arg_key)
                            if not re.fullmatch(r'[A-Za-z_]\w*(?:\[\d+\])*',values[i]):
                                self.error('unsupported unit reference to a dynamic array index',arg_doc,arg_key)
                            conversion_name,conversion_type='UnitRefFromVariable','string'
                            values[i]=json.dumps(values[i])
                    candidates=self.mapping().candidates(conversion_name)
                    if not any(r['return']=='unitref' and r['parameters']==[conversion_type] for r in candidates):
                        self.error('unit reference conversion declaration missing: '+conversion_name,d,key)
                    values[i]=conversion_name+'('+values[i]+')'
                types.append(parameter_type)
            if is_event:
                values.insert(0,event_trigger)
                types.insert(0,'trigger')
            value=self.mapping().bind(name,self.mapping().raw_type(f,dd,k,'ReturnType'),types,values,statement,d,key,k,dd)
            return value+';' if statement else value
        else:
            name=self.symbol(dd,k)
            # Core GUI helper bodies are provided by the registered official
            # NativeLib.galaxy include, not regenerated under duplicate names.
            if k[0] not in self.external_libraries:self.functions[(str(dd.path),k)]=(dd,k,f)
        value=name+'('+', '.join(values)+')'
        return value+';' if statement else value

    def validate_native_declaration(self,d,k,e):
        fields={'Identifier','Label','FlagNative','FlagAction','FlagCall','ReturnType','Parameter'}
        if any(child.tag not in fields for child in e):
            self.error('unsupported native declaration fields',d,k)
        name=e.findtext('Identifier')
        params=[]
        for ref in e.findall('Parameter'):
            pd,pk,pe=self.resolve(ref,d,k)
            params.append(self.mapping().raw_type(pe,pd,pk,'ParameterType'))
        result=self.mapping().raw_type(e,d,k,'ReturnType')
        if not name or not any(r['return']==result and r['parameters']==params for r in self.mapping().candidates(name)):
            self.error('native declaration signature mismatch: '+str(name),d,k)

    def body(self,d,key,e,action_ranges=None):
        allowed={'Identifier','Variable','Action','FunctionCall','Event','Condition','Disabled','InitOff','FlagInitiallyOff','FlagRunOnMapInit','FlagAction','FlagCall','FlagCondition','FlagEvent','FlagInternal','FlagHidden','Parameter','ReturnType','Label','Comment','Internal','FlagCreateThread'}
        unknown={c.tag for c in e}-allowed
        if unknown:self.error('unsupported executable fields: '+','.join(sorted(unknown)),d,key)
        previous=getattr(self,'void_action_scope',False)
        previous_callback=getattr(self,'trigger_callback_scope',False)
        self.trigger_callback_scope=key[1]=='Trigger' or e.find('FlagCreateThread') is not None
        previous_depth=getattr(self,'loop_depth',0)
        self.loop_depth=0
        previous_frames=self.template_frames
        previous_constants=self.local_constants
        self.local_constants=set()
        self.template_frames=[]
        template_locals={}
        self.template_locals.append(template_locals)
        self.void_action_scope=(key[1]=='FunctionDef' and (e.find('ReturnType') is None
                                or e.find('ReturnType/Type') is not None and e.find('ReturnType/Type').get('Value')=='void'))
        temps=[]
        self.foreach_scopes.append(temps)
        # Distinct list for native string Switch selector caches; appended/populated independently of
        # the ForEachInteger int temps above and popped separately in the same finally.
        switchtemps=[]
        self.switch_scopes.append(switchtemps)
        # Per-scope (group,cursor) tuples of exact player-group loops: both declared with the locals,
        # assigned only at the original action position; the cursor alias never crosses a body.
        playertemps=[]
        self.playergroup_scopes.append(playertemps)
        unittemps=[]
        if not hasattr(self,'unitgroup_scopes'):self.unitgroup_scopes=[]
        self.unitgroup_scopes.append(unittemps)
        previous_unit_cursor=getattr(self,'unitgroup_cursor',None)
        self.unitgroup_cursor=None
        previous_cursor=getattr(self,'playergroup_cursor',None)
        self.playergroup_cursor=None
        try:
            locals=[]; code=[]
            if not hasattr(self,'local_symbols'):self.local_symbols={}
            for ref in e.findall('Variable'):
                vd,vk,v=self.resolve(ref,d,key)
                identity=(str(vd.path),vk)
                if vk[1]=='Variable' and identity not in self.local_symbols:
                    name=self.symbol(vd,vk)
                    prefix=('lib'+vk[0]+'_' if vk[0] else '')+'gv_'
                    self.local_symbols[identity]='lv_'+name.removeprefix(prefix)
            for ref in e.findall('Variable'):
                vd,vk,v=self.resolve(ref,d,key)
                # A real key Type Comment declaration is nonexecuting metadata, never a local; every
                # other node kind keeps the existing declaration/initialization path unchanged.
                if vk[1]=='Comment':continue
                if v.find('VariableType/Constant') is not None:
                    self.local_constants.add((str(vd.path),vk))
                    if v.find('Value') is None:self.error('local constant requires a value',vd,vk)
                    locals.append('const '+self.typ(v,vd,vk,'VariableType')+' '+self.symbol(vd,vk)+' = '+self.param(v.find('Value'),vd,vk)+';')
                    continue
                locals.append(self.typ(v,vd,vk,'VariableType')+' '+self.symbol(vd,vk)+';')
                if v.find('Value') is not None:
                    if v.findall('VariableType/ArraySize'):
                        initial=self.param(v.find('Value'),vd,vk)
                        if initial not in {'""','null','0','0.0','false'}:
                            sizes=v.findall('VariableType/ArraySize')
                            kind=v.find('VariableType/Type').get('Value')
                            if len(sizes)!=1 or not (
                                    (kind=='int' and re.fullmatch(r'-?[0-9]+',initial))
                                    or (kind=='bool' and initial=='true')
                                    or (kind=='timer' and initial=='TimerCreate()')):
                                self.error('unsupported array initializer',vd,vk)
                            # Editor ArraySize is inclusive. Keep the entire loop before trigger guards.
                            if 'int init_i;' not in locals:locals.append('int init_i;')
                            maximum=int(sizes[0].get('Value'))
                            code.extend([f'for (init_i = 0; init_i <= {maximum}; init_i += 1) {{',
                                         f'    {self.symbol(vd,vk)}[init_i] = {initial};','}'])
                    else:code.append(self.symbol(vd,vk)+' = '+self.param(v.find('Value'),vd,vk)+';')
            # Native trigger callbacks initialize GUI locals before evaluating conditions.
            # Keep this boundary explicit: action-owned loop/cache assignments stay after guards.
            self.body_init_lens[(str(d.path),key)]=len('\n'.join(code).splitlines())
            offset = 0
            for ref in list(e):
                if ref.tag in {'Action','FunctionCall'}:
                    cd,ck,c=self.resolve(ref,d,key)
                    action = self.call(cd,ck,c)
                    code.append(action)
                    if action_ranges is not None:
                        end = offset + action.count('\n')
                        if action.strip():
                            action_ranges.append(dict(start=offset, end=end, node=list(ck), path=str(cd.path)))
                        offset = end + 1
            # ForEachInteger end caches: declared with the function/trigger locals; their assignments
            # stay in code, i.e. after the trigger guard. The declaration count is reported separately.
            locals.extend('int '+t+';' for t in temps)
            # String selector caches of each Switch in this scope are declared alongside the locals;
            # their assignments stay in code (after the trigger guard) at the original action position.
            locals.extend('string '+t+';' for t in switchtemps)
            # Exact player-group loops: each (group,cursor) pair is declared once alongside the locals;
            # their assignments stay in code at the original action position (after the trigger guard).
            for group,cursor in playertemps:
                locals.append('playergroup '+group+';')
                locals.append('int '+cursor+';')
            for group,index,cursor in unittemps:
                locals.extend(['unitgroup '+group+';','int '+index+';','unit '+cursor+';'])
            locals.extend(typ+' '+name+';' for name,typ in template_locals.items())
            self.body_decl_lens[(str(d.path),key)]=len(locals)
            return '\n'.join(locals+code)
        finally:
            self.local_constants=previous_constants
            self.template_frames=previous_frames
            self.template_locals.pop()
            self.unitgroup_cursor=previous_unit_cursor
            self.unitgroup_scopes.pop()
            self.playergroup_cursor=previous_cursor
            self.playergroup_scopes.pop()
            self.switch_scopes.pop()
            self.foreach_scopes.pop()
            self.void_action_scope=previous
            self.trigger_callback_scope=previous_callback
            self.loop_depth=previous_depth

    def _map_ai(self):
        # The native map includes declared AI even without a GUI StartAI call.
        from pathlib import Path
        from xml.etree import ElementTree as ET
        from .storage import digest, safe_path
        root = Path(self.target.path)
        if root.suffix.lower() != '.sc2map' or self.catalog_only or not root.is_dir():
            return
        manifest = safe_path(root, 'ComponentList.SC2Components')
        if not manifest.is_file():
            return
        try:
            if not any((item.text or '').strip() == 'CustomAI' for item in
                       ET.parse(manifest).findall("DataComponent[@Type='aiai']")):
                return
            path = safe_path(root, 'CustomAI')
            raw = path.read_bytes()
            definitions = ET.fromstring(raw).findall('Definition')
        except (OSError, ET.ParseError) as exc:
            raise SC2Error('trigger_generation_unsupported', 'Cannot read map CustomAI', path=str(root)) from exc
        self.resource_inputs[str(path)] = {'sha256':digest(raw),'kind':'CustomAI'}
        declared = set()
        for definition in definitions:
            ident = definition.get('Id', '')
            if not re.fullmatch('[0-9a-fA-F]{8}', ident) or ident.lower() in declared:
                raise SC2Error('trigger_generation_unsupported', 'Invalid CustomAI id', path=str(path))
            declared.add(ident.lower())
            name = 'ai' + ident
            if not safe_path(root, name + '.galaxy').is_file():
                raise SC2Error('trigger_generation_unsupported', 'Missing CustomAI script', path=str(path))
            self.campaign_ai.add(name)
        return bool(declared)

    def _coverage_check(self):
        from sc2_triggers import check
        if getattr(self, 'fragments', None) is not None:
            return check(self.target, node_limit=0, _call_cache=self.fragments)
        return check(self.target, node_limit=0)

    def generate(self,proof_token=None, sample_seconds=5, runtime_smoke=False, gameplay_probe=None):
        if proof_token is not None and not re.fullmatch(r'[A-Za-z0-9_]{1,64}',proof_token):
            raise SC2Error('invalid_runtime_proof','invalid runtime proof token')
        from .trigger_writer import validate_editor_library_layout
        for document in self.target.documents:
            validate_editor_library_layout(document.root)
        report = self._coverage_check()
        if report['errors']:raise SC2Error('trigger_validation_failed','GUI dependency/structure validation failed',diagnostics=report['errors'])
        triggers=[]; globals=[]; group_order=[]; compiled_libraries=[]
        map_group = None
        # Declarations a dependency defines in a GUI form this compiler does not model (for example
        # a CustomScript item) are reported, never emitted: the generated script is a static check,
        # and the map's own source still fails closed below.
        self.skipped=[]; skipped=self.skipped
        primary=self.primary=str(self.target.path).casefold()
        loading=self.target.graph.get('loading_order',[])
        if isinstance(loading,dict):loading=loading.get('components',[])
        order={str(path).casefold():i for i,path in enumerate(loading)}
        for d in sorted(self.target.documents,key=lambda d:order.get(str(d.component).casefold(),0)):
            if d.standard in self.external_libraries:continue
            if self.catalog_only and str(d.component).casefold()!=primary:continue
            # Declaration order is Root/Category order, never XML Element order.
            def visit(container,key):
                for ref in container.findall('Item'):
                    dd,k,e=self.resolve(ref,d,key)
                    if e.find('Disabled') is not None:continue
                    group=(str(dd.path),k[0])
                    if group not in group_order:group_order.append(group)
                    if k[1]=='Category':visit(e,k)
                    elif k[1]=='Trigger':triggers.append((dd,k,e))
                    elif k[1]=='Variable':
                        identity=(str(dd.path),k)
                        if identity in self.global_variables:self.error('duplicate global variable declaration',dd,k)
                        self.global_variables[identity]={}
                        globals.append((dd,k,e))
                    elif k[1]=='FunctionDef':
                        # Native GUI declarations bind at their call sites. Emitting an
                        # empty local function here would hide the engine implementation.
                        if e.find('FlagNative') is not None:
                            self.validate_native_declaration(dd,k,e)
                        else:
                            self.functions[(str(dd.path),k)]=(dd,k,e)
                    elif k[1]=='Structure':
                        identity=(str(dd.path),k)
                        if identity in self.structures:self.error('duplicate structure declaration',dd,k)
                        self.structures[identity]=(dd,k,e)
                    elif k[1] not in {'Comment','Label','Preset'}:
                        self.attempt(dd,k,lambda dd=dd,k=k:self.error('unsupported declaration',dd,k))
            root=d.root.find('Root')
            for lib in d.root.findall('Library'):
                if lib.find('Root') is not None:
                    compiled_libraries.append({'id':lib.get('Id'),'source':str(d.path),'component':str(d.component)})
                    visit(lib.find('Root'),(lib.get('Id'),'Root',''))
            if root is not None:
                if str(d.component).casefold() == primary and not d.standard:
                    map_group = (str(d.path), d.standard)
                if d.standard:compiled_libraries.append({'id':d.standard,'source':str(d.path),'component':str(d.component)})
                visit(root,(d.standard,'Root',''))
        # All identities registered first; constants then arrays; never by declaration order. The
        # map's declarations are applied strictly; a dependency's unmodelled variable is skipped.
        from . import trigger_structures
        trigger_structures.prepare(self)
        rejected=set()
        # Constants across the dependency closure must be registered before arrays,
        # including an array whose dimension references a later declaration.
        ordered_globals=sorted(globals,key=lambda g:g[2].find('VariableType/Constant') is None)
        for d,k,e in ordered_globals:
            vt=e.find('VariableType')
            if vt is not None and vt.find('Type[@Value="struct"]') is not None:
                trigger_structures.register_global(self,d,k,e)
                continue
            if vt is None or (vt.find('Constant') is None and not vt.findall('ArraySize')):continue
            if self.attempt(d,k,lambda d=d,k=k,e=e:self.apply_global_declarations([(d,k,e)])) is _SKIPPED:rejected.add((str(d.path),k))
        globals=[g for g in globals if (str(g[0].path),g[1]) not in rejected]
        schedule={}
        # Follow component/library load order. A dependency's trigger handles
        # must exist before a dependent map initializes references to them.
        for group in group_order:schedule[group]=[]
        self.schedule=schedule
        for d,k,e in globals:
            entry=self.global_variables[(str(d.path),k)]
            if e.find('VariableType/Type[@Value="struct"]') is not None:
                initialize=trigger_structures.initializer(self,d,k,e)
                if initialize:schedule[(str(d.path),k[0])].append(initialize)
                continue
            if 'array_initializer' in entry:
                schedule[(str(d.path),k[0])].append(self.emit_array_initializer(d,k,entry))
            # This covers the array factory above, natural array defaults, and constants.
            if 'array' in entry or 'constant' in entry:continue
            if e.find('Value') is not None:self.attempt(d,k,lambda d=d,k=k,e=e:schedule[(str(d.path),k[0])].append(self.symbol(d,k)+' = '+self.param(e.find('Value'),d,k)+';'))
        # B98370 InitMap runs custom AI after libraries and map globals,
        # before the first map trigger is registered.
        map_ai = self._map_ai()
        if map_ai:
            schedule.setdefault(map_group, []).append('InitCustomAI();')
        compiled=[]
        for d,k,e in triggers:
            def emit_trigger(d=d,k=k,e=e):
                init=schedule[(str(d.path),k[0])]
                name=self.symbol(d,k); callback=name+'_Func'
                self.emit('trigger '+name+';',d,k)
                action_ranges = []
                body=self.body(d,k,e,action_ranges)
                conditions=[]
                for ref in e.findall('Condition'):
                    cd,ck,c=self.resolve(ref,d,k)
                    if ck[1]!='Comment':
                        conditions.append(self.call(cd,ck,c,False))
                guard=' && '.join(x for x in conditions if x) or 'true'
                local_count=self.body_decl_lens.get((str(d.path),k),len(e.findall('Variable')))
                body_lines=body.splitlines()
                declarations='\n'.join(body_lines[:local_count])
                init_end=local_count+self.body_init_lens[(str(d.path),k)]
                initializers='\n'.join(body_lines[local_count:init_end])
                actions='\n'.join(body_lines[init_end:])
                preamble='\n'.join(x for x in (declarations,initializers) if x)
                prefix='bool '+callback+'(bool testConds, bool runActions) {\n'+preamble+'\nif (testConds && !('+guard+')) { return false; }\nif (!runActions) { return true; }\n'
                self.emit(prefix+actions+'\nreturn true;\n}',d,k)
                if action_ranges:
                    # Relative to the callback so later header insertions move all actions together.
                    self.source_map[-1].update(action_offset=prefix.count('\n'), actions=action_ranges)
                init.append(name+' = TriggerCreate('+json.dumps(callback)+');')
                if e.find('FlagInitiallyOff') is not None or e.find('InitOff') is not None:init.append('TriggerEnable('+name+', false);')
                for ref in e.findall('Event'):
                    cd,ck,c=self.resolve(ref,d,k);init.append(self.call(cd,ck,c,event_trigger=name))
                if e.find('FlagRunOnMapInit') is not None:self.error('RunOnMapInit scheduling requires official evidence',d,k)
            if getattr(self, 'fragments', None) is not None:
                emit = lambda: self.fragments.emit(self, d, k, emit_trigger)
            else:
                emit = emit_trigger
            if self.attempt(d,k,emit) is not _SKIPPED:compiled.append((d,k,e))
        done=set()
        while set(self.functions)-done:
            identity=next(x for x in self.functions if x not in done); done.add(identity)
            d,k,e=self.functions[identity]
            def emit_function(d=d,k=k,e=e):
                if e.find('Disabled') is not None:self.error('call to disabled definition',d,k)
                params=[]
                for ref in e.findall('Parameter'):
                    if ref.get('Type')=='Comment':continue
                    pd,pk,p=self.resolve(ref,d,k);params.append(self.typ(p,pd,pk,'ParameterType')+' '+self.symbol(pd,pk))
                if e.find('FlagCreateThread') is not None:
                    self.emit_thread_function(d,k,e,params)
                else:
                    self.emit(self.typ(e,d,k,'ReturnType')+' '+self.symbol(d,k)+'('+', '.join(params)+') {\n'+self.body(d,k,e)+'\n}',d,k)
            if getattr(self, 'fragments', None) is not None:
                self.attempt(d, k, lambda: self.fragments.emit(self, d, k, emit_function))
            else:
                self.attempt(d,k,emit_function)
        # Same single string for the emitted (blanked) global and the prelude entry, so a const
        # can never leave a second non-const declaration behind.
        declared=[]
        for d,k,e in globals:
            text=self.attempt(d,k,lambda d=d,k=k,e=e:self.global_declaration(d,k,e))
            if text is _SKIPPED:continue
            self.emit(text,d,k); declared.append(text)
        # Galaxy requires declarations before use: emit prototypes and globals first.
        for (path,key),source in self.expression_helpers.items():
            document=next(d for d in self.target.documents if str(d.path)==path)
            self.emit(source,document,key)
        # source mapping remains stable by adding a separate declarations prelude.
        prelude,structure_maps=trigger_structures.prelude(self)
        structure_line_count=len(prelude)
        for text in declared:prelude.append(text)
        for d,k,e in compiled:prelude.append('trigger '+self.symbol(d,k)+';')
        for line in self.lines:
            if re.match(r'^\w+ \w+\([^;]*\) \{$',line):prelude.append(line[:-2]+';')
        # Remove the original standalone globals, retaining line count for the map.
        standalone=set(prelude[structure_line_count:])
        self.lines=['' if l in standalone else l for l in self.lines]
        shift=len(prelude)
        for m in self.source_map:m['start']+=shift;m['end']+=shift
        self.source_map.extend(structure_maps)
        if self.campaign_ai:
            ai_ids = sorted(self.campaign_ai)
            header = ['include "' + ai + '"' for ai in ai_ids]
            header.append('string[17] cai_playerAI;')
            if map_ai:
                header.extend(['void InitCustomAI() {', 'int i = 0;',
                               'while (i <= 16) { cai_playerAI[i] = null; i = i + 1; }', '}'])
            header.extend(['void cai_start(string ai, int p) {',
                           'if (p < 0 || p >= 16) { return; }', 'cai_playerAI[p] = ai;'])
            header.extend(f'if (ai == "{ai}") {{ {ai}_start(p); }}' for ai in ai_ids)
            header.extend(['}', 'void cai_waves_stop(string ai) {'])
            header.extend(f'if (ai == "{ai}") {{ {ai}_waves_stop(); }}' for ai in ai_ids)
            header.append('}')
            if map_ai:
                # B98370 emits these callbacks even if the map never starts AI.
                for result, method, params in (
                    ('void', 'setDefGather', 'int p, point val'),
                    ('string', 'getCustomData', 'int p'),
                    ('wave', 'getLastWave', 'int p'),
                    ('void', 'waves_run', 'int p, playergroup target'),
                    ('void', 'waves_enable', 'int p, bool val'),
                    ('void', 'wave_run', 'int w, int p, playergroup target, bool wait'),
                    ('void', 'wave_enable', 'int w, int p, bool val'),
                    ('bool', 'wave_isEnabled', 'int w, int p'),
                    ('unitgroup', 'wave_createdUnits', 'int w, int p'),
                    ('wave', 'wave_createdWave', 'int w, int p'),
                ):
                    args = ', '.join(param.split()[1] for param in params.split(','))
                    fallback = {'void': 'return;', 'bool': 'return false;'}.get(result, 'return null;')
                    prefix = '' if result == 'void' else 'return '
                    header.extend([f'{result} cai_{method}({params}) {{',
                                   f'if (p < 0 || p >= 16) {{ {fallback} }}'])
                    for ai in ai_ids:
                        header.append(f'if (cai_playerAI[p] == "{ai}") {{ {prefix}{ai}_{method}({args}); }}')
                    if prefix:
                        header.append(fallback)
                    header.append('}')
            prelude[:0] = header
            for item in self.source_map:
                item['start'] += len(header)
                item['end'] += len(header)
        init=[line for group in schedule.values() for line in group]
        proof=[]
        if proof_token:
            from .offline_test import proof_lines
            observations=[]
            if gameplay_probe:
                from .gameplay_probe import bank_lines as gameplay_bank_lines
                observations=gameplay_bank_lines(gameplay_probe, prelude)
            bank_lines=proof_lines(proof_token, sample_seconds, observations) if runtime_smoke else []
            proof=['bool gf_AgentOfflineProof(bool testConds, bool runActions) {', *bank_lines[:1],
                   'if (!runActions) { return true; }',
                   'UIDisplayMessage(PlayerGroupAll(), c_messageAreaChat, StringToText('+json.dumps('GUI_OFFLINE_EXEC_'+proof_token)+'));',
                   *bank_lines[1:], 'return true;','}']
            init.append('TriggerAddEventMapInit(TriggerCreate("gf_AgentOfflineProof"));')
        return {'source':'\n'.join(prelude+self.lines+proof+['void InitMap() {']+init+['}'])+'\n',
                'source_map':self.source_map,'validation':report,'complete':True,'skipped_declarations':skipped,
                'used_mappings':self.mapping().used,'resource_inputs':self.resource_inputs,
                'bank_preloads':self.bank_preloads,'compiled_libraries':compiled_libraries}

    def emit_thread_function(self,d,key,e,params):
        """B98370 editor ABI: buffer arguments, lazy trigger, non-waiting execution."""
        flag=e.find('FlagCreateThread')
        if (self.typ(e,d,key,'ReturnType')!='void' or e.find('FlagAction') is None
                or flag.attrib or len(flag) or len(e.findall('FlagCreateThread'))!=1):
            self.error('invalid threaded action definition',d,key)
        name=self.symbol(d,key)
        prefix='auto_'+name
        trigger=prefix+'_Trigger'
        callback=prefix+'_TriggerFunc'
        transfers=[];copies=[]
        for parameter in params:
            typ,symbol=parameter.rsplit(' ',1)
            if '[' in typ or typ.endswith('ref'):
                self.error('unsupported threaded reference parameter',d,key)
            buffer=prefix+'_'+symbol
            self.emit(typ+' '+buffer+';',d,key)
            transfers.append(buffer+' = '+symbol+';')
            copies.append(symbol+' = '+buffer+';')
        self.emit('trigger '+trigger+';',d,key)
        self.emit('void '+name+'('+', '.join(params)+') {\n'+'\n'.join(transfers)+
                  '\nif ('+trigger+' == null) {\n'+trigger+' = TriggerCreate('+json.dumps(callback)+');\n}\n'+
                  'TriggerExecute('+trigger+', false, false);\n}',d,key)
        body=self.body(d,key,e).splitlines()
        count=self.body_decl_lens[(str(d.path),key)]
        lines=[*(p+';' for p in params),*body[:count],*copies,*body[count:],'return true;']
        self.emit('bool '+callback+'(bool testConds, bool runActions) {\n'+'\n'.join(lines)+'\n}',d,key)

    def emit_array_initializer(self,d,key,entry):
        symbol=self.symbol(d,key)
        helper=symbol+'_InitArray'
        indices=('initIndex','initColumn')[:len(entry['array'])]
        loops=list(enumerate(zip(indices,entry['array'],strict=True),1))
        lines=[f'void {helper}() {{',*(f'    int {index};' for index in indices)]
        for depth,(index,bound) in loops:
            indent='    '*depth
            lines.extend([f'{indent}{index} = 0;',f'{indent}while ({index} <= {bound}) {{'])
        suffix=''.join(f'[{index}]' for index in indices)
        indent='    '*(len(indices)+1)
        lines.append(f"{indent}{symbol}{suffix} = {entry['array_initializer']};")
        for depth,(index,_) in reversed(loops):
            indent='    '*depth
            lines.extend([f'{indent}    {index} = {index} + 1;',f'{indent}}}'])
        self.emit('\n'.join([*lines,'}']),d,key)
        return f'{helper}();'

    def int_array_length(self,array,d,key,dim='0'):
        # ArraySize editor maximum to use as-is (callers add 1), either decimal Value 0..8191 or the
        # reference to a registered global int Constant. Map-local references omit Library.
        if set(array.attrib)=={'Dim','Value'} and len(array)==0:
            if array.get('Dim')!=dim or not re.fullmatch('[0-9]+',array.get('Value','')) or int(array.get('Value'))>8191:self.error('unsupported array type',d,key)
            return int(array.get('Value'))
        attributes={'Dim','Type','Id'}
        scoped=set(array.attrib)==attributes|{'Library'}
        map_local=not key[0] and set(array.attrib)==attributes
        if (not (scoped or map_local) or len(array) or array.get('Dim')!='0'
                or array.get('Type')!='Variable' or not (array.get('Id') or '').strip()):
            self.error('unsupported array type',d,key)
        dd,k,_=self.resolve(array,d,key)
        literal=self.global_constants.get((str(dd.path),k))
        if literal is None:self.error('array length must be a registered global constant int',d,key)
        return literal

    def array_default_literal(self,d,key,ref,scalar_type):
        # Accept the editor's typed literal for the Galaxy default value.
        what=f'unsupported global {scalar_type} array initializer'
        if ref is None or set(ref.attrib)-{'Type','Library','Id'} or len(ref) or ref.get('Type')!='Param' or (ref.get('Id') or '').strip()=='':self.error(what,d,key)
        pd,pk,pe=self.resolve(ref,d,key)
        if pe is None or pk[1]!='Param' or set(c.tag for c in pe)-{'ParameterDef','Value','ValueType'}:self.error(what,d,key)
        values=pe.findall('Value'); types=pe.findall('ValueType')
        if len(values)!=1 or len(types)!=1:self.error(what,d,key)
        literal=values[0].text or ''
        valid=literal in {'true','false'} if scalar_type=='bool' else bool(re.fullmatch(r'-?\d+' if scalar_type=='int' else r'-?\d+(?:\.\d+)?',literal))
        if values[0].attrib or len(values[0]) or not valid:self.error(what,d,key)
        if set(types[0].attrib)!={'Type'} or types[0].get('Type')!=scalar_type or len(types[0]) or (types[0].text or '').strip()!='':self.error(what,d,key)
        if literal not in {'false','0','0.0'}:
            self.global_variables[(str(d.path),key)]['array_initializer']=literal

    def handle_array_initializer(self,d,key,ref,scalar_type):
        # The editor writes a handle array's initial value as that type's own default preset, which
        # is the Galaxy zero value: the map's compiled script declares the array and never
        # initializes it. Only that single plain Ntve preset Param is accepted, and the assumption
        # is recorded so it can be audited.
        if set(ref.attrib)-{'Type','Library','Id'} or len(ref) or ref.get('Type')!='Param' or (ref.get('Id') or '').strip()=='':
            self.error('unsupported handle array initializer',d,key)
        pd,pk,pe=self.resolve(ref,d,key)
        if scalar_type in {'unitgroup','timer'} and pe is not None and pk[1]=='Param' and pe.find('FunctionCall') is not None:
            return self.handle_factory(d,key,pd,pk,pe,scalar_type)
        presets=pe.findall('Preset') if pe is not None and pk[1]=='Param' else []
        if (len(presets)!=1 or set(presets[0].attrib)!={'Type','Library','Id'} or len(presets[0])
                or presets[0].get('Type')!='PresetValue' or presets[0].get('Library')!='Ntve' or not (presets[0].get('Id') or '').strip()
                or set(c.tag for c in pe)!={'Preset'}):
            self.error('unsupported handle array initializer',d,key)
        self.skipped.append({'node':list(key),'path':str(d.path),'note':'handle array default initializer'})

    def handle_factory(self,d,key,param_doc,param_key,param,scalar_type):
        # The editor allocates one new handle per slot for these native factories.
        factory_id,factory_name={
            'unitgroup':('00000104','UnitGroupEmpty'),
            'playergroup':('00000056','PlayerGroupEmpty'),
            'timer':('00000193','TimerCreate'),
        }[scalar_type]
        error='unsupported constant value' if scalar_type=='playergroup' else f'unsupported {scalar_type} array initializer'
        call_ref = param.find('FunctionCall')
        reference_attributes = {'Type', 'Library', 'Id'}
        if (len(param) != 1 or len(call_ref) or set(call_ref.attrib) - reference_attributes
                or call_ref.get('Type') != 'FunctionCall'):
            self.error(error, d, key)
        call_doc, call_key, call = self.resolve(call_ref, param_doc, param_key)
        if call is None or call_key[1] != 'FunctionCall' or len(call) != 1:
            self.error(error, d, key)
        definition_ref = call.find('FunctionDef')
        if definition_ref is None or len(definition_ref) or set(definition_ref.attrib) - reference_attributes:
            self.error(error, d, key)
        definition_doc, definition_key, definition = self.resolve(definition_ref, call_doc, call_key)
        if (definition_key != ('Ntve','FunctionDef',factory_id) or definition_doc.standard != 'Ntve'
                or definition is None or definition.findtext('Identifier') != factory_name
                or definition.find('FlagNative') is None or definition.findall('Parameter')
                or self.typ(definition,definition_doc,definition_key,'ReturnType')!=scalar_type):
            self.error(error, d, key)
        return self.call(call_doc, call_key, call, False)

    def two_dimensional_global(self,d,key,e,arrays,scalar_type):
        defaults={
            'abilcmd':('C7E46DC5','NoAbilityCommand','null'),
            'unit':('D6EA4D09','none','null'),
            'control':('FAC49C47','none','c_invalidDialogControlId'),
            'point':('568CBBF1','NoPoint','null'),
        }
        map_point=scalar_type=='point' and not key[0]
        if (scalar_type not in defaults or set(arrays[1].attrib)!={'Dim','Value'}
                or (not map_point and set(arrays[0].attrib)!={'Dim','Value'})):
            self.error('unsupported two-dimensional global array',d,key)
        dimensions=[a.get('Dim') for a in arrays]
        if len(set(dimensions))!=2:self.error('duplicate ArraySize',d,key)
        if dimensions!=['0','1']:self.error('unsupported array dimension order',d,key)
        if [child.tag for child in e.find('VariableType')]!=['Type','ArraySize','ArraySize']:
            self.error('unsupported two-dimensional global array',d,key)
        expected_type='int' if scalar_type=='control' else scalar_type
        if self.mapping().type(e,d,key,'VariableType')!=expected_type:
            self.error('unsupported two-dimensional global array type mapping',d,key)

        error='unsupported two-dimensional array initializer'
        values=e.findall('Value')
        ref_attributes=[{'Type','Library','Id'}]
        if not key[0]:ref_attributes.append({'Type','Id'})
        if (len(values)!=1 or len(values[0]) or set(values[0].attrib) not in ref_attributes
                or values[0].get('Type')!='Param'):
            self.error(error,d,key)
        param_doc,param_key,param=self.resolve(values[0],d,key)
        preset=param.find('Preset') if param is not None else None
        identifier,name,value=defaults[scalar_type]
        if (param_key[1]!='Param' or preset is None or len(param)!=1 or len(preset)
                or preset.attrib!={'Type':'PresetValue','Library':'Ntve','Id':identifier}):
            self.error(error,d,key)
        default_doc,default_key,default=self.resolve(preset,param_doc,param_key)
        if (default_doc.standard!='Ntve' or default_key!=('Ntve','PresetValue',identifier)
                or default is None or default.findtext('Identifier')!=name or default.findtext('Value')!=value):
            self.error(error,d,key)

        entry=self.global_variables[(str(d.path),key)]
        entry['array']=tuple(self.int_array_length(array,d,key,dim) for array,dim in zip(arrays,dimensions,strict=True))
        if scalar_type=='control':entry['array_initializer']=value

    def apply_global_declarations(self,globals):
        # Pass 1 validates and registers every Constant int (all identities already exist).
        for d,k,e in globals:
            vt=e.find('VariableType')
            if vt is not None and vt.find('Constant') is not None:self.constant_literal(d,k,e)
        # Pass 2 handles arrays: Constant-length references resolve into the pass-1 registry no
        # matter where the Constant is declared. Other array shapes require separate evidence.
        for d,k,e in globals:
            vt=e.find('VariableType')
            if vt is None or vt.find('Constant') is not None:continue
            arrays=vt.findall('ArraySize')
            if not arrays:continue
            if len(arrays)>2:self.error('unsupported array rank',d,k)
            heads=vt.findall('Type')
            # Exact global gamelink Unit/Weapon arrays: VariableType is exactly Type(gamelink),
            # GameType(Unit|Weapon), ArraySize, each empty with the single Value attribute. The
            # selector only narrows the catalog; the Galaxy type stays the mapped string alias.
            # Any global heads Type of gamelink enters the verified branch below, never the
            # permissive handle branch; heads is inspected only after the length check.
            link=len(heads)==1 and heads[0].get('Value')=='gamelink'
            if (len(heads)!=1 or set(heads[0].attrib)!={'Value'} or len(heads[0])
                    or vt.find('TypeElement') is not None
                    or (vt.find('GameType') is not None and not link)
                    or not (arrays[0].get('Dim') or '').strip()):
                self.error('global arrays unsupported',d,k)
            if len(arrays)==2:
                self.two_dimensional_global(d,k,e,arrays,heads[0].get('Value'))
                continue
            if link:
                games=vt.findall('GameType')
                if (len(games)!=1 or set(games[0].attrib)!={'Value'} or len(games[0])
                        or games[0].get('Value') not in {'Unit','Weapon'}
                        or {c.tag for c in vt}!={'Type','GameType','ArraySize'} or len(vt)!=3
                        or vt[1] is not games[0] or vt[2] is not arrays[0]):
                    self.error('global arrays unsupported',d,k)
                # Literal dimension only: attributes Dim/Value, plain digits, no const reference.
                if (set(arrays[0].attrib)!={'Dim','Value'} or len(arrays[0])
                        or arrays[0].get('Dim')!='0' or not re.fullmatch('[0-9]+',arrays[0].get('Value',''))
                        or int(arrays[0].get('Value'))>8191):
                    self.error('unsupported array type',d,k)
                # Mapping must resolve to the Galaxy string alias; never a handle or empty string.
                try:mapped=self.mapping().type(e,d,k,'VariableType')
                except SC2Error:self.error('global arrays unsupported',d,k)
                if mapped!='string':self.error('global arrays unsupported',d,k)
                # Required initializer: exactly one plain Param holding only an exact Ntve
                # PresetValue C9DCA6C0 whose definition is one PresetValue None (Value null).
                # A missing initializer keeps the original 'global arrays unsupported' message.
                values=e.findall('Value')
                if len(values)!=1:self.error('global arrays unsupported',d,k)
                ref=values[0]
                if set(ref.attrib)!={'Type','Library','Id'} or len(ref) or ref.get('Type')!='Param' or (ref.get('Id') or '').strip()=='':
                    self.error('unsupported handle array initializer',d,k)
                pd,pk,pe=self.resolve(ref,d,k)
                presets=pe.findall('Preset') if pe is not None and pk[1]=='Param' else []
                if (len(presets)!=1 or set(presets[0].attrib)!={'Type','Library','Id'} or len(presets[0])
                        or presets[0].get('Type')!='PresetValue' or presets[0].get('Library')!='Ntve'
                        or presets[0].get('Id')!='C9DCA6C0'
                        or set(c.tag for c in pe)!={'Preset'} or len(pe)!=1):
                    self.error('unsupported handle array initializer',d,k)
                try:vd,vk,ve=self.resolve(presets[0],d,k)
                except SC2Error:self.error('unsupported handle array initializer',d,k)
                # Real editor node: <Element Type="PresetValue" Id="C9DCA6C0">
                # <Identifier>None</Identifier><Value>null</Value></Element>. The null Value has no
                # attributes and the literal text 'null'; one Identifier metadata leaf is allowed.
                none=ve if ve is not None and vk[1]=='PresetValue' else None
                nulls=none.findall('Value') if none is not None else []
                ids=none.findall('Identifier') if none is not None else []
                if (len(nulls)!=1 or nulls[0].attrib or len(nulls[0]) or (nulls[0].text or '')!='null'
                        or len(ids)!=1 or ids[0].attrib or len(ids[0]) or (ids[0].text or '')!='None'
                        or set(c.tag for c in none)!={'Identifier','Value'} or len(none)!=2):
                    self.error('unsupported handle array initializer',d,k)
            scalar_type=heads[0].get('Value')
            value=e.find('Value')
            if scalar_type!='int' and not link:
                try:mapped=self.mapping().type(e,d,k,'VariableType')
                except SC2Error:self.error('global arrays unsupported',d,k)
                if not mapped:self.error('global arrays unsupported',d,k)
                # The editor emits a bare declaration for a string array with no explicit value.
                if scalar_type=='string' and (mapped!='string' or value is not None
                        or set(arrays[0].attrib)!={'Dim','Value'} or [c.tag for c in vt]!=['Type','ArraySize']):
                    self.error('global arrays unsupported',d,k)
            bound=self.int_array_length(arrays[0],d,k)
            entry=self.global_variables[(str(d.path),k)]
            if value is not None:
                if scalar_type in {'int','fixed','bool'}:self.array_default_literal(d,k,value,scalar_type)
                else:
                    factory=self.handle_array_initializer(d,k,value,scalar_type)
                    if factory is not None:entry['array_initializer']=factory
            entry['array']=(bound,)

    def constant_literal(self,d,key,e):
        # Constants use a literal Param of the declared type. Game links also carry their catalog category.
        # int: signed 32-bit plain decimal (-2147483648..2147483647); only the array-eligible subset
        # 0..8191 is registered in global_constants for array dimensions, while every int literal is
        # registered as a `constant` declaration. fixed: any plain decimal spelling (optionally
        # signed), kept verbatim and registered only as a `constant` declaration; it never enters
        # global_constants. Game-link constants compile to strings and cannot supply array dimensions.
        identity=(str(d.path),key)
        vt=e.find('VariableType')
        heads=vt.findall('Type') if vt is not None else []
        constants=vt.findall('Constant') if vt is not None else []
        name=heads[0].get('Value') if len(heads)==1 else None
        type_tags={'Type','Constant'}|({'GameType'} if name=='gamelink' else set())
        # The campaign editor emits a mutable handle initialized in InitGlobals
        # for a constant player group constructed with PlayerGroupEmpty().
        if (name=='playergroup' and set(heads[0].attrib)=={'Value'} and not len(heads[0])
                and len(constants)==1 and not constants[0].attrib and not len(constants[0])
                and {c.tag for c in vt}==type_tags and len(e.findall('Value'))==1):
            ref=e.find('Value')
            if len(ref) or set(ref.attrib)-{'Type','Library','Id'} or ref.get('Type')!='Param':
                self.error('unsupported constant value',d,key)
            pd,pk,pe=self.resolve(ref,d,key)
            if pe is not None and pk[1]=='Param' and [c.tag for c in pe]==['FunctionCall']:
                self.handle_factory(d,key,pd,pk,pe,name)
                self.global_variables[identity]['group_factory']=True
                return
        if (len(heads)!=1 or set(heads[0].attrib)!={'Value'} or len(heads[0])
                or name not in {'int','fixed','gamelink'}
                or len(constants)!=1 or constants[0].attrib or len(constants[0])
                or {c.tag for c in vt}!=type_tags):
            self.error('unsupported constant type',d,key)
        value=e.find('Value')
        reference_fields=[{'Type','Library','Id'}]
        if not key[0]:reference_fields.append({'Type','Id'})
        if value is None or set(value.attrib) not in reference_fields or len(value) or value.get('Type')!='Param' or (value.get('Id') or '').strip()=='':self.error('unsupported constant value',d,key)
        pd,pk,pe=self.resolve(value,d,key)
        value_tags={'ParameterDef','Value','ValueType'}|({'ValueGameType'} if name=='gamelink' else set())
        if pe is None or pk[1]!='Param' or set(c.tag for c in pe)-value_tags:self.error('unsupported constant value',d,key)
        literals=pe.findall('Value'); types=pe.findall('ValueType')
        if len(literals)!=1 or len(types)!=1:self.error('unsupported constant value',d,key)
        text=literals[0].text or ''
        if set(types[0].attrib)!={'Type'} or types[0].get('Type')!=name or len(types[0]) or (types[0].text or '').strip()!='':self.error('unsupported constant value',d,key)
        if name=='gamelink':
            categories=vt.findall('GameType')
            value_categories=pe.findall('ValueGameType')
            if (len(categories)!=1 or len(value_categories)!=1 or len(categories[0]) or len(value_categories[0])
                    or set(categories[0].attrib)!={'Value'} or not categories[0].get('Value')
                    or value_categories[0].attrib!={'Type':categories[0].get('Value')}
                    or literals[0].attrib or len(literals[0]) or not re.fullmatch('[A-Za-z0-9_]+',text)):
                self.error('unsupported constant value',d,key)
            self.global_variables[identity]['constant']=json.dumps(text,ensure_ascii=True)
            return
        if name=='int':
            # Plain optional-minus decimal only; no space, plus, exponent, decimals or expression.
            if literals[0].attrib or len(literals[0]) or not re.fullmatch('-?[0-9]+',text) or not -2147483648<=int(text)<=2147483647:self.error('unsupported constant value',d,key)
        elif literals[0].attrib or len(literals[0]) or not re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?',text):
            # Plain decimal only: no exponent, sign duplication, nan/inf, trailing/leading dots or spacing.
            self.error('unsupported constant value',d,key)
        if name=='int':
            literal=int(text)
            # Only the array-eligible 0..8191 subset is a candidate array dimension; every int
            # Constant (including signed/negative/oversize) is still a valid const declaration.
            if 0<=literal<=8191:self.global_constants[identity]=literal
            self.global_variables[identity]['constant']=literal
        else:
            self.global_variables[identity]['constant']=text

    def global_declaration(self,d,key,e):
        # Single declaration text for both the emitted global and the prelude; a registered int
        # Constant is declared once as `const int symbol = literal;` and never in InitMap.
        identity=(str(d.path),key)
        entry=self.global_variables.get(identity) or {}
        base=self.typ(e,d,key,'VariableType')+' '+self.symbol(d,key)
        if 'constant' in entry:return 'const '+base+' = '+str(entry['constant'])+';'
        return base+';'
