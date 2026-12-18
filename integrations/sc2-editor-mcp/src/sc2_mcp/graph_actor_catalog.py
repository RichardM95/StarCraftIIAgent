"""Read active Actor definitions in dependency order without modifying components."""
from pathlib import Path
import xml.etree.ElementTree as ET

from .assets import _safe
from .errors import SC2Error


def dependency_roots(ctx, root):
    report=ctx['dependency_report']
    nodes={n['path']:n for n in report['nodes']}
    result=[]
    for key in report.get('load_order',[]):
        node=nodes.get(key)
        if not node or not node.get('materialized_root'):
            continue
        if node.get('source_kind')!='component' and node.get('build_identity')!='verified_official_cache':
            continue
        folder=Path(node['materialized_root'])
        if folder!=root and folder not in result:
            result.append(folder)
    return result


def catalog(root,dependencies=()):
    result={}
    for folder in [*dependencies,root]:
        if not (folder/'Base.SC2Data/GameData/ActorData.xml').is_file():
            if folder==root:
                raise SC2Error('actor_catalog_unavailable','Actor')
            continue
        path=_safe(folder,'Base.SC2Data/GameData/ActorData.xml')
        if path.stat().st_size>64*1024**2:
            raise SC2Error('actor_catalog_unavailable','Actor')
        try:
            xml=ET.parse(path).getroot()
        except ET.ParseError as exc:
            raise SC2Error('actor_catalog_unavailable','Invalid Actor XML') from exc
        for node in xml:
            name=node.get('id')
            if not name or not node.tag.startswith('CActor'):
                continue
            if node.get('removed')=='1':
                result.pop(name,None)
                continue
            for index,on in enumerate(node.findall('On')):
                on.set('_source',str(folder))
                on.set('_owner',name)
                on.set('_index',str(index))
            if name in result:
                prior=result[name]
                merged=ET.Element(node.tag,{**prior.attrib,**node.attrib})
                merged.extend(prior)
                merged.extend(node)
                result[name]=merged
            else:
                result[name]=node
    return result


def overlay(chain,field):
    # Preserve array positions after removal. XML overrides frequently supply
    # only Terms or Send. The other attributes belong to the inherited slot.
    positions={}
    tail=0
    for node in chain:
        for record in node.findall(field):
            raw=record.get('index','')
            idx=int(raw) if raw.isascii() and raw.isdigit() and len(raw)<9 else tail
            tail=max(idx+1,tail)
            if record.get('removed')=='1':
                positions.pop(idx,None)
                continue
            previous=positions.get(idx)
            if previous is not None:
                record=ET.Element(field,{**previous.attrib,**record.attrib})
            positions[idx]=record
    return [positions[k] for k in sorted(positions)]


def key(rule):
    return (rule.get('_owner'),rule.get('_index'),rule.get('_source'))


def aliases(chain):
    return list(dict.fromkeys(x.get('value') for x in overlay(chain,'Aliases') if x.get('value')))


def field_validators(root,dependencies):
    """Only evaluate complete, simple field comparisons from the active stack."""
    result={}
    for folder in [*dependencies,root]:
        rel='Base.SC2Data/GameData/ValidatorData.xml'
        if not (folder/rel).is_file():
            continue
        path=_safe(folder,rel)
        if path.stat().st_size>64*1024**2:
            raise SC2Error('actor_catalog_unavailable','Validator')
        try:
            nodes=ET.parse(path).getroot()
        except ET.ParseError as exc:
            raise SC2Error('actor_catalog_unavailable','Invalid Validator XML') from exc
        for node in nodes:
            name=node.get('id')
            if not name:
                continue
            result.pop(name,None)
            if (node.tag!='CValidatorUnitCompareField' or set(node.attrib)!={'id'}
                    or sorted(x.tag for x in node)!=['Compare','Field','Value']
                    or any(set(x.attrib)!={'value'} for x in node)):
                continue
            values={x.tag:x.get('value') for x in node}
            try:
                threshold=float(values['Value'])
            except ValueError:
                continue
            if abs(threshold)<1e12:
                result[name]=(values['Field'],values['Compare'],threshold)
    return result
