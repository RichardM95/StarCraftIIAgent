"""Evidence-constrained compatibility rules for active dependencies only."""
import hashlib
import re

def legacy_integer_preset(generator, d, key):
    # B98370's portrait-option GUI enum retains obsolete true/false values.
    # Its generated header establishes the current integer ABI. Do not
    # generalize this into bool-to-int coercion for other presets.
    members=[('80F671C7','true','LeavePortraitVisibleAfter'),
             ('9529DDF9','false','HidePortraitAfter'),
             ('F07838AA',None,'DontShowPortrait')]
    if key[:2]!=('SwaC','PresetValue') or key[2] not in {m[0] for m in members}:return None
    group=d.elements.get(('SwaC','Preset','2EAA9E83'))
    parents=[p for pk,p in d.elements.items() if pk[:2]==('SwaC','Preset')
             and any(r.get('Id')==key[2] for r in p.findall('Item'))]
    if (getattr(d,'standard',None)!='SwaC' or group is None or parents!=[group]
            or [c.tag for c in group]!=['PresetInteger','BaseType','Item','Item','Item']
            or group.find('PresetInteger').attrib or len(group.find('PresetInteger'))
            or group.find('BaseType').attrib!={'Value':'int'} or len(group.find('BaseType'))
            or [r.attrib for r in group.findall('Item')]!=[
                {'Type':'PresetValue','Library':'SwaC','Id':m[0]} for m in members]):
        generator.error('legacy integer preset source shape changed',d,key)
    mapping=generator.mapping()
    matched=[]
    for index,(ident,old,name) in enumerate(members):
        node=d.elements.get(('SwaC','PresetValue',ident))
        if (node is None or [c.tag for c in node]!=(['Value'] if old is not None else [])
                or node.findtext('Value')!=old or any(c.attrib or len(c) for c in node)):
            generator.error('legacy integer preset member changed',d,key)
        symbol='libSwaC_ge_CampaignTransmissionPortraitOptioins_'+name
        declarations=[(path,m.group(1)) for path in mapping.active
                      for m in re.finditer(r'(?m)^\s*const\s+int\s+'+re.escape(symbol)+r'\s*=\s*(-?\d+)\s*;',mapping.files[path])]
        if len(declarations)!=1 or int(declarations[0][1])!=index:
            generator.error('legacy integer preset declaration missing or changed',d,key)
        matched.append((symbol,declarations[0][0]))
    symbol,header=matched[[m[0] for m in members].index(key[2])]
    mapping.used.append({'definition':list(key),'name':symbol,'kind':'legacy integer preset',
                         'path':str(d.path),'sha256':d.sha256,'header':header,'header_sha256':hashlib.sha256(mapping.files[header].encode('utf-8')).hexdigest(),
                         'rule':'swac-portrait-integer-v1','group':['SwaC','Preset','2EAA9E83']})
    return symbol
