# Adapted from SC2EditorTool, Copyright (c) 2026 RichardM (MIT).
# See vendor/sc2editortool/LICENSE.
"""Typed migration links, including the reverse presentation side of catalogs.

Only known link positions are interpreted. An arbitrary string equal to an ID is
not evidence of a link; actor aliases and runtime substitutions stay diagnostic.
"""
import re
from collections import Counter, defaultdict
from sc2_migrate_catalog import elements, LINKS, FAMILIES, semantic_index

FIELDS = {
    'UnitName': 'Unit', 'unitName': 'Unit', 'UnitLink': 'Unit',
    'Abil': 'Abil', 'AbilLink': 'Abil', 'Ability': 'Abil',
    'Weapon': 'Weapon', 'WeaponLink': 'Weapon',
    'BehaviorLink': 'Behavior', 'Buff': 'Behavior',
    'effectAttack': 'Effect', 'effectLaunch': 'Effect', 'effectImpact': 'Effect',
    'AttackEffect': 'Effect', 'DeathEffect': 'Effect', 'BirthEffect': 'Effect',
    'DamageEffect': 'Effect', 'FinishEffect': 'Effect', 'CancelEffect': 'Effect',
    'DeathModel': 'Model', 'ModelDeath': 'Model', 'ModelBuild': 'Model',
    'ModelPlacement': 'Model', 'ModelPortrait': 'Model', 'PortraitModel': 'Model',
    'LaunchModel': 'Model', 'ImpactModel': 'Model', 'ModelLink': 'Model',
    'BuildModel': 'Model', 'PlacementModel': 'Model',
    'LaunchActor': 'Actor', 'ImpactActor': 'Actor', 'Beam': 'Actor',
    'HostActor': 'Actor', 'HostSupporter': 'Actor', 'CopySource': 'Actor',
    'SoundArray': 'Sound', 'SoundLink': 'Sound', 'LaunchSound': 'Sound',
    'ImpactSound': 'Sound', 'DeathSound': 'Sound', 'BirthSound': 'Sound',
    'PlacementSound': 'Sound',
    'Sound': 'Sound', 'MoverLink': 'Mover', 'TurretLink': 'Turret',
    'FootprintLink': 'Footprint', 'ValidatorLink': 'Validator',
    'ValidatorRemoveArray': 'Validator', 'ValidatorDisableArray': 'Validator',
    'ValidatorRegenArray': 'Validator', 'ValidatorsArray': 'Validator',
    'CountUnit': 'Unit', 'CountUpgrade': 'Upgrade', 'UpgradeLink': 'Upgrade',
    'RequirementNode': 'RequirementNode', 'Use': 'RequirementNode',
    'Show': 'RequirementNode', 'OperandArray': 'RequirementNode',
    'Operands': 'RequirementNode', 'Operand': 'RequirementNode',
    'CombineArray': 'Validator', 'AttachQuery': 'AttachMethod',
    'LaunchAttachQuery': 'AttachMethod', 'ImpactAttachQuery': 'AttachMethod',
    'SiteOps': 'Actor', 'SiteOpsArray': 'Actor', 'Macros': 'Actor',
    'MacroArray': 'Actor', 'Texture': 'Texture', 'TextureArray': 'Texture',
    'TargetFind': 'TargetFind', 'TargetSort': 'TargetSort',
}
ASSET = re.compile(r'\.(?:m3|m3a|dds|tga|png|jpg|ogg|wav|mp3|anim)$', re.I)
TEXT_FIELD = re.compile(r'(?:Name|Description|Tooltip|Text|Label|Hotkey|EditorPrefix|EditorSuffix|EditorDescription)$')
TEXT_REF = re.compile(r'<s\s+[^>]*?(?:text|ref|val)\s*=\s*["\'](?!@@@[A-Za-z0-9_]+["\'])([^"\']+)["\']', re.I)
DATA_REF = re.compile(r'<d\s+[^>]*?ref\s*=\s*["\']([^"\']+)["\']', re.I)
ACTOR_PATTERNS = (
    (r'\bUnit(?:Birth|Revive|Death|Construction|TypeChange)?\.([^.;\s]+)', 'Unit'),
    (r'\bEffect\.([^.;\s]+)\.', 'Effect'),
    (r'\bWeapon(?:Start|Stop|Fired)?\.([^.;\s]+)', 'Weapon'),
    (r'\bBehavior(?:Level)?\.([^.;\s]+)\.', 'Behavior'),
    (r'\bAbil(?:Morph|Transport)?\.([^.;\s]+)\.', 'Abil'),
    (r'\bValidate(?:Unit|Player|Effect)\s+(\S+)', 'Validator'),
    (r'\b(?:MorphTo|MorphFrom)\s+(\S+)', 'Unit'),
)

ACTOR_LOCAL_ARGUMENTS = {
    'Terms': frozenset({
        'AbilKey', 'ActorCreation', 'ActorDestruction', 'AnimBracketState', 'AnimDone',
        'AnimName', 'AnimPlaying', 'CompareField', 'Level', 'ProgressLevel', 'Scope',
        'CursorUpdate', 'HasStatus', 'IsStatus', 'PreTargetingUpdate', 'ScopeContains',
        'SelectionLocalUpdate', 'StatusDecrement', 'StatusIncrement', 'TimerExpired',
        'Taunt', 'WeaponTargetDistance', 'WeaponTargetElevation',
    }),
    'Send': frozenset({
        'AnimBlendTimeApply', 'AnimBracketStart', 'AnimBracketStop', 'AnimClear', 'AnimGroupApply', 'AnimGroupRemove',
        'AnimPlay', 'AnimSetTime', 'ClearTintColor', 'DeathCustomize', 'DeathCustomsEnablePhysics',
        'ForceSetMagnitude', 'ForceSetRadius', 'PreTargetingUpdate', 'RefSetFromMsg',
        'SetOpacity', 'SetScale', 'SetTeamColor', 'SetTintColor', 'SetTintColorBlendPair',
        'SetVisibility', 'SetWalkAnimMoveSpeed', 'SoundSetMuted', 'SoundSetPitch',
        'StatusDecrement', 'StatusIncrement', 'StatusSet', 'Taunt', 'TimerKill', 'TimerSet',
    }),
}

ACTOR_CREATE = r'\b(?:Create|CreateCopy|ActorCreate)\s+([^;\s]+)'
MISSILE_DEATH_CREATE = re.compile(r'\s*Create\s+(SS_MissileDeathModel|SS_MissileDeathSound)\s+([^;\s]+)\s*')
ACTOR_SEND_PATTERNS = tuple((r'\b'+verb+r'\s+([^;\s]+)', family)
                            for verb,family in (('ModelSwap','Model'),('ModelSet','Model'),('SoundPlay','Sound')))
ACTOR_QUERY_PATTERNS = (
    r'^\s*QueryRadius\s+[+-]?\d+(?:\.\d+)?\s+([^;\s]+)',
    r'^\s*QueryRegion\s+([^;\s]+)',
    r'^\s*QueryRegion\s+[^;\s]+\s+([^;\s]+)',
)
ACTOR_TYPED_STAGE = re.compile(r'(?:Abil(?:Morph|Transport)?|Behavior(?:Level)?|Effect|Unit(?:Birth|Revive|Death|Construction|TypeChange)?'
                               r'|Weapon(?:Start|Stop|Fired)?)\.([^.;\s]+)\.'
                               r'(?:On|Off|Start|Stop|AttackStart|AttackStop|CargoLoad|CargoUnload|Finish|Normal|Cancel)')
ACTOR_WILDCARD_NOTICE = re.compile(r'(?:BuildCoachHover|PreSelectionUpdate|UnitDetectedByViewer|UnitHeightUpdate|UnitTaunt)\.\*\.'
                                  r'(?:On|Off|Start|Stop|Lift|Land)')
PHYSICS_IMPACT_RULE = re.compile(r'PhysicsImpactTerrainValidate\.\*\.[^.;\s]+')
ACTOR_KILLED_BY = re.compile(r'\s*!?\s*KilledByEffect\s+(?:\{([^{}]+)\}|([^\s{}]+))\s*')
ACTOR_SET_SITE_OPS = re.compile(r'\s*HostSiteOpsSet\s+[^\s{}]+\s+(?:\{([^{}]+)\}|([^\s{}]+))(?:\s+[01]){0,2}\s*')
# The stock Actor events create these instances under their Actor IDs in the unit scope.
ACTOR_TARGET_SCOPE_KEYS = frozenset({
    'FlyerHelperBeam','FlyerHelperSplat','GroundPreSelection','ModelPretargetGround',
    'PenetratingShotVisualQuad','TerrainSquibHarnessContinuous',
})
# These host subjects are created under their Actor ID in the referenced scope.
ACTOR_HOST_SCOPE_KEYS = frozenset({'SpineCrawler', 'GhostNukeTargetBillboard',
                                  'GhostNukeTargetBillboardBase',
                                  'BattlecruiserYamatoAttackChargeModel', 'JormungandYamatoAttackChargeModel'})
CORE_SCOPE_TEST = re.compile(r'\s*!?\s*ScopeContains\s+([A-Za-z0-9_]+)\s*')


def actor_catalog_references(attribute, value):
    """Yield catalog families and exact token positions in actor messages."""
    if ((attribute=='Target' and value in ACTOR_TARGET_SCOPE_KEYS)
            or (attribute=='Subject' and value in ACTOR_HOST_SCOPE_KEYS)):
        yield 'Actor',value,'actor_scope_key',0,len(value)
        return
    patterns = [(pattern,family,'actor_event') for pattern,family in ACTOR_PATTERNS]
    if attribute in {'Send','Target'}:
        patterns.append((ACTOR_CREATE,'Actor','actor_message'))
    if attribute=='Send':
        patterns.extend((pattern,family,'actor_message') for pattern,family in ACTOR_SEND_PATTERNS)
        patterns.extend((pattern,'Actor','actor_message') for pattern in ACTOR_QUERY_PATTERNS)
    local = ACTOR_LOCAL_ARGUMENTS.get(attribute, ())
    for clause in re.finditer(r'[^;]+',value):
        scope = CORE_SCOPE_TEST.fullmatch(clause[0]) if attribute=='Terms' else None
        if scope and scope[1] in ACTOR_TARGET_SCOPE_KEYS:
            start,end = scope.span(1)
            yield 'Actor',scope[1],'actor_scope_key',clause.start()+start,clause.start()+end
            continue
        list_term = ACTOR_KILLED_BY.fullmatch(clause[0]) if attribute=='Terms' else None
        operations = ACTOR_SET_SITE_OPS.fullmatch(clause[0]) if attribute=='Send' else None
        arguments = list_term or operations
        if arguments:
            group = 1 if arguments[1] is not None else 2
            start = clause.start()+arguments.start(group)
            family,role = ('Effect','actor_identity_condition') if list_term else ('Actor','actor_message')
            for match in re.finditer(r'\S+',arguments[group]):
                yield family,match[0],role,start+match.start(),start+match.end()
            continue
        missile_death = MISSILE_DEATH_CREATE.fullmatch(clause[0]) if attribute=='Send' else None
        if missile_death:
            family = 'Model' if missile_death[1]=='SS_MissileDeathModel' else 'Sound'
            start,end = missile_death.span(2)
            yield family,missile_death[2],'actor_message',clause.start()+start,clause.start()+end
        head = re.match(r'\s*!?\s*([A-Za-z0-9_]+)',clause[0])
        if head and head[1] in local:
            continue
        for pattern,family,role in patterns:
            for match in re.finditer(pattern,clause[0]):
                start,end=match.span(1)
                yield family,match[1],role,clause.start()+start,clause.start()+end


def actor_reference_tokens(attribute, value):
    """Find potential catalog IDs outside animation names and other actor-local parameters."""
    local = ACTOR_LOCAL_ARGUMENTS.get(attribute, ())
    candidates = set()
    for clause in value.split(';'):
        if ((attribute=='Terms' and ACTOR_KILLED_BY.fullmatch(clause))
                or (attribute=='Send' and ACTOR_SET_SITE_OPS.fullmatch(clause))):
            candidates.update(token for _,token,_,_,_ in actor_catalog_references(attribute,clause))
            continue
        if attribute=='Terms':
            event = clause.strip().removeprefix('!').lstrip()
            if event in {'UnitBirth', 'UnitRevive', 'UnitDeath', 'UnitConstruction'}:
                continue
            typed = ACTOR_TYPED_STAGE.fullmatch(event)
            if typed:
                candidates.add(typed[1])
                continue
            # PhysicsImpact entries use their local Name in the event, which can
            # also be the spelling of separate ModelLink and SoundLink fields.
            if ACTOR_WILDCARD_NOTICE.fullmatch(event) or PHYSICS_IMPACT_RULE.fullmatch(event):
                continue
        if attribute=='Send' and any(re.search(pattern,clause) for pattern in ACTOR_QUERY_PATTERNS):
            candidates.update(token for _,token,_,_,_ in actor_catalog_references(attribute,clause))
            continue
        tokens = re.findall(r'[A-Za-z0-9_]+', clause)
        if tokens and tokens[0] not in local:
            candidates.update(tokens)
    return candidates


def text_data_links(value):
    result = []
    for reference in DATA_REF.findall(value):
        parts = reference.split(',', 2)
        if len(parts) >= 2 and parts[0] in FAMILIES and parts[1]:
            result.append(parts[0] + ':' + parts[1])
    return result


def _known_links(node, family, oid):
    rows = []
    source = f'{family}:{oid}'
    issues = []
    resolved_sound_files = [c.get('attributes',{}).get('File','') for c in elements(node)
                            if c['@tag']=='AssetArray'] if family=='Sound' else []
    has_sound_files = bool(resolved_sound_files) and all(
        value and '^' not in value and '##' not in value and '$' not in value
        for value in resolved_sound_files)
    model_variations = 0
    if family=='Model':
        count = next((c.get('attributes',{}).get('value','') for c in elements(node)
                      if c['@tag']=='VariationCount'), node.get('attributes',{}).get('VariationCount',''))
        if re.fullmatch(r'[0-9]{1,3}', count):
            model_variations = int(count)

    def add(target_family, value, field, role='reference', lookup=''):
        value = value.rstrip(';')
        if not value or value in {'None', 'null', '*', 'Find', 'Create'}:
            return
        if target_family == 'RequirementNode' and re.fullmatch(r'-?\d+(?:\.\d+)?', value):
            return  # Inline requirement constants are operands, not catalog IDs.
        if value.startswith(('_', '::')) or value in {'Self', 'Creator', 'Host'}:
            return
        if '##' in value or '$' in value:
            issues.append(dict(code='dynamic_reference', source=source, field=field, value=value))
            return
        if (model_variations>1 and lookup in {'Model','|@Model'}
                and value.lower().endswith('.m3')):
            stem, ext = value.rsplit('.',1)
            for index in range(model_variations):
                rows.append(dict(source=source,target=f'asset:{stem}_{index:02d}.{ext}',
                                 field=field,role='model_variation',lookup=lookup))
            return
        target = 'asset:' + value if ASSET.search(value) else f'{target_family}:{value}'
        rows.append(dict(source=source, target=target, field=field, role=role, lookup=lookup))

    parent = node.get('attributes', {}).get('parent')
    if parent:
        add(family, parent, '@parent', 'parent')

    def walk(n, prefix='', lookup='', root=False):
        attrs = n.get('attributes', {})
        tag = n['@tag']
        field = prefix + tag
        mappings = {**LINKS, **FIELDS}
        if family != 'Requirement':
            mappings.pop('Use', None)
            mappings.pop('Show', None)
        if family == 'Requirement':
            mappings['NodeArray'] = 'RequirementNode'
        if family == 'RequirementNode' and tag == 'Count':
            counted_family = node['@tag'].removeprefix('CRequirementCount')
            if counted_family in FAMILIES:
                mappings['Count'] = counted_family
        if tag in mappings and not (family == 'Upgrade' and tag == 'EffectArray'):
            value = attrs.get('Link', attrs.get('value', attrs.get('Value', '')))
            for part in value.split() if tag in {'SiteOps', 'SiteOpsArray', 'Macros'} else [value]:
                add(mappings[tag], part, field, lookup=lookup)
        if tag == 'AbilCommandArray' and ',' in attrs.get('value', ''):
            add('Abil', attrs['value'].split(',', 1)[0], field, lookup=lookup)
        for attr, value in attrs.items():
            attribute_lookup = lookup if attr in {'value', 'Value', 'Link'} else lookup + '|@' + attr
            if attr in mappings:
                add(mappings[attr], value, field + '/@' + attr, 'binding', attribute_lookup)
            if attr == 'AbilCmd' and ',' in value:
                add('Abil', value.split(',', 1)[0], field + '/@' + attr, lookup=attribute_lookup)
            if attr == 'Reference' and ',' in value:
                parts = value.split(',', 2)
                add(parts[0], parts[1], field + '/@Reference', 'modifies_field', attribute_lookup)
            if ASSET.search(value):
                if has_sound_files and field=='CSound/AssetArrayTemplate/File' and '^TemplateParam' in value:
                    continue  # Concrete AssetArray slots supply the files.
                add('asset', value, field + '/@' + attr, lookup=attribute_lookup)
            if TEXT_FIELD.search(tag) and attr in {'value', 'Link'} and '/' in value and not ASSET.search(value):
                add('text', value, field, lookup=attribute_lookup)
            if family == 'Actor' and attr in {'Terms', 'Send', 'Target', 'Subject'}:
                for target_family, token, role, _, _ in actor_catalog_references(attr,value):
                    previous = len(rows)
                    add(target_family,token,field+'/@'+attr,role,attribute_lookup)
                    if len(rows)!=previous and role=='actor_event':
                        creates = bool(re.match(r'^\s*(?:Create|CreateCopy|ActorCreate)(?:\s|$)',attrs.get('Send','')))
                        rows[-1]['event_creates'] = creates
                        if not creates:
                            rows[-1]['optional_condition'] = True
                    elif len(rows)!=previous and role=='actor_identity_condition':
                        rows[-1]['optional_condition'] = True
                    elif len(rows)!=previous and attr=='Subject' and role=='actor_scope_key':
                        rows[-1]['subject_scope'] = attrs.get('Scope','')
        children = elements(n)
        counts, tags = defaultdict(int), Counter(c['@tag'] for c in children)
        for c in children:
            ctag = c['@tag']
            index = semantic_index(c)
            array = index is not None or ctag.endswith('Array') or tags[ctag] > 1
            if index is None and array:
                index = str(counts[ctag])
            counts[ctag] = max(counts[ctag] + 1, int(index) + 1) if index is not None and index.isdigit() else counts[ctag] + 1
            path = (lookup + '|' if lookup else '') + ctag + ('|' + index if array else '')
            walk(c, field + '/', path)
    walk(node, root=True)
    seen, result = set(), []
    for row in rows:
        target = row['target']
        value = target.split(':', 1)[1]
        if value.startswith(('_', '::')) or value in {'*', 'None', 'null'}:
            continue
        if target.startswith('Unit:Alias_'):
            row['conditional'] = True
        # Auto sound/footprint slots are optional runtime conventions. Keep the
        # evidence visible without turning absent conventional IDs into errors.
        if family == 'Actor' and ('/SoundArray' in row['field'] or '/EventDataFootprint' in row['field']):
            row['conditional'] = True
        if target.startswith('asset:asset:'):
            row['target'] = target[len('asset:'):]
        identity = row['target'], row['lookup'], row.get('role')
        if identity not in seen:
            result.append(row)
            seen.add(identity)
    return result, issues



def schema_shape(ctype, seen=()):
    from sc2_migrate_catalog import SCHEMA_SHAPES
    if ctype in seen or ctype not in SCHEMA_SHAPES:
        return {}, {}
    children,attrs,base = SCHEMA_SHAPES[ctype]
    inherited_children,inherited_attrs = schema_shape(base,seen+(ctype,))
    return {**inherited_children,**children},{**inherited_attrs,**attrs}


def links(node, family, oid):
    """Supplement known actor/message rules with exact XSD link positions."""
    rows, issues = _known_links(node, family, oid)
    def walk(current, ctype, path=''):
        children,attrs = schema_shape(ctype)
        for attr,value in current.get('attributes',{}).items():
            kind = attrs.get(attr,'')
            actor_key = kind.removeprefix('simple_') in {'CActorKey','CActorCreateKey'}
            if actor_key and (attr=='MinimapRenderPriority' or current['@tag']=='MinimapRenderPriority'):
                continue  # Actor Global Config priority name, not a catalog Actor.
            match = re.fullmatch(r'(?:simple_)?C(\w+)Link',kind)
            if (match or actor_key) and value and not ('##' in value or '$' in value):
                target_family = 'Actor' if actor_key else match[1]
                if target_family == 'String':
                    target_family = 'text'
                elif target_family not in FAMILIES:
                    continue  # aliases and non-catalog link classes are not IDs
                if target_family!='text' and value in {'0','None','null','*','Self','Creator','Host','Find','Create'}:
                    continue
                lookup = path if attr in {'value','Value','Link'} else path+'|@'+attr
                target = target_family+':'+value
                if actor_key:
                    # Create keys instantiate an Actor, even in fields named LaunchModel/LaunchSound.
                    rows[:] = [r for r in rows if r.get('lookup')!=lookup or r['target']==target
                               or r['target'].split(':',1)[1]!=value]
                if not any(r['target']==target and r.get('lookup')==lookup for r in rows):
                    role='runtime_alias' if target_family=='Actor' and value.startswith(('_','::')) else 'schema_reference'
                    rows.append({'source':family+':'+oid,'target':target,'field':path+'/@'+attr,
                                 'lookup':lookup,'role':role,'schema_type':kind})
        counts=defaultdict(int)
        items=elements(current);tags=Counter(c['@tag'] for c in items)
        for child in items:
            tag=child['@tag'];idx=semantic_index(child)
            array=idx is not None or tag.endswith('Array') or tags[tag]>1
            if idx is None and array:
                idx=str(counts[tag])
            counts[tag]=max(counts[tag]+1,int(idx)+1) if idx is not None and idx.isdigit() else counts[tag]+1
            lookup=(path+'|' if path else '')+tag+('|' + idx if array else '')
            walk(child,children.get(tag,''),lookup)
    walk(node,node['@tag'])
    return rows,issues
