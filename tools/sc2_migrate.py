"""Dependency-aware unit migration analysis. Real projects are read-only here."""
from __future__ import annotations

import copy
import json
import re
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from sc2_components import component_path, provenance, parse_xml
from sc2_dependencies import build_dependency_graph, dependency_state
from sc2_official import catalog_paths, cache_manifest
from sc2_migrate_catalog import (Catalog, encode_node, render_node, digest, family,
                                elements, flatten, semantic_index, semantic_node, merge_node,
                                tokens_from, default_types)
from sc2_migrate_links import actor_reference_tokens, links, TEXT_REF, text_data_links, ASSET

_INTEGRATION_SOURCE = str(Path(__file__).resolve().parents[1] / 'integrations/sc2-editor-mcp/src')
if _INTEGRATION_SOURCE not in sys.path:
    sys.path.insert(0, _INTEGRATION_SOURCE)
from sc2_mcp.localization import TABLE_NAMES, conventional_table

VERSION = 1
TEXT_FILES = tuple(f'{table}.txt' for table in TABLE_NAMES)
TEXT_PARTS = ('Name', 'Tooltip', 'EditorPrefix', 'EditorSuffix', 'EditorDescription', 'Hotkey')
PRESERVE_IDS = 'preserve-unless-conflict'
ACTOR_EVENT_SOURCES = {'Unit','Abil','Effect','Behavior','Weapon'}
GLOBAL_FAMILIES = {'Race','Campaign','Commander','GameUI','Config','ScoreValue','ScoreResult'}
GALAXY_STRINGS = re.compile(r'//[^\r\n]*|/\*.*?\*/|"(?:[^"\\]|\\.)*"',re.S)
GUI_CATALOG_LITERAL_TYPES = {'abilcmd','catalogentry','gamelink'}


def component_listing(root):
    anchor=Path(root)
    return sorted(p.relative_to(anchor).as_posix() for p in component_path(root).rglob('*') if p.is_file())


def safe_relative(value):
    value = str(value).replace('\\', '/')
    path = PurePosixPath(value)
    if (not path.parts or path.is_absolute() or any(p in {'..', '.'} for p in value.split('/'))
            or ':' in value or '\x00' in value or any(p.endswith((' ', '.')) for p in path.parts)):
        raise ValueError('Unsafe relative path: ' + value)
    return path


def locate(root, relative):
    """Use the shared archive reader and preserve case-insensitive virtual paths."""
    current = component_path(root)
    anchor = Path(root).absolute()
    for part in safe_relative(relative).parts:
        matches = [p for p in current.iterdir() if p.name.casefold() == part.casefold()] if current.is_dir() else []
        if len(matches) > 1:
            raise ValueError('Case-conflicting path: ' + str(current / part))
        current = matches[0] if matches else current / part
    if not Path(current).resolve().is_relative_to(anchor.resolve()):
        raise ValueError('Path escapes component: ' + str(current))
    return current


def decode(raw):
    if raw.startswith(b'\xff\xfe'):
        return raw[2:].decode('utf-16-le'), 'utf-16-le', 'fffe'
    if raw.startswith(b'\xfe\xff'):
        return raw[2:].decode('utf-16-be'), 'utf-16-be', 'feff'
    if raw.startswith(b'\xef\xbb\xbf'):
        return raw[3:].decode('utf-8'), 'utf-8', 'efbbbf'
    return raw.decode('utf-8'), 'utf-8', ''


def evidence_file(path, raw):
    return {'path': str(path), 'sha256': digest(raw), 'archive': provenance(path, member_sha256=digest(raw))}


def external_reference_groups(path, text):
    if path.suffix.casefold()=='.galaxy':
        literals = ' '.join(match[0][1:-1] for match in GALAXY_STRINGS.finditer(text) if match[0].startswith('"'))
        return {None:literals}
    if path.name!='Triggers':
        return {None:text}
    root = ET.fromstring(text)
    groups = defaultdict(list)
    for node in root.iter():
        value_type = node.find('ValueType')
        if value_type is not None and value_type.get('Type','').casefold() in GUI_CATALOG_LITERAL_TYPES:
            game_type = node.find('ValueGameType')
            catalog_family = game_type.get('Type') if game_type is not None else None
            if value_type.get('Type')=='abilcmd':
                catalog_family='Abil'
            groups[catalog_family].append(node.findtext('Value') or '')
        if node.tag in {'Script','ScriptCode'}:
            groups[None].append(''.join(node.itertext()))
    return {kind:' '.join(literals) for kind,literals in groups.items()}


class ComponentLoader:
    """One invocation owns parsed sources; no persistent database or trust cache."""
    def __init__(self, *, allow_conflicting_text=False):
        self.components = {}
        self.parsed_catalogs = {}
        self.allow_conflicting_text = allow_conflicting_text

    def read(self, root):
        key = str(Path(root).resolve())
        if key in self.components:
            return self.components[key]
        source_id = key.casefold()
        records, inputs, texts = [], [], {}
        paths = list(catalog_paths(Path(root)))
        # Local Includes may register catalogs outside the conventional folder.
        pending = list(paths)
        for name in ('Base.SC2Data/GameData.xml',):
            entry = locate(root, name)
            if entry.is_file():
                pending.append(entry)
        seen, visiting = set(), set()

        def read_xml(path):
            identity = str(path).casefold()
            if identity in visiting:
                raise ValueError('Cyclic GameData include: ' + str(path))
            if identity in seen:
                return
            visiting.add(identity)
            raw = path.read_bytes()
            checksum=digest(raw)
            inputs.append(evidence_file(path, raw))
            relative = Path(path).relative_to(Path(root)).as_posix()
            if checksum in self.parsed_catalogs:
                encoded,raw_text=self.parsed_catalogs[checksum]
                records.append({'source_id':source_id,'path':relative,'nodes':[encoded],
                                'raw_xml':raw_text,'sha256':checksum})
                visiting.remove(identity);seen.add(identity)
                return
            parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
            node = ET.fromstring(raw, parser=parser)
            if node.tag == 'Includes':
                for child in node:
                    if child.tag is ET.Comment:
                        continue
                    ref = child.get('path')
                    if child.tag != 'Catalog' or not ref:
                        raise ValueError('Unsupported GameData include: ' + str(path))
                    # Includes are relative to the file containing them.
                    target = locate(path.parent, ref)
                    if not Path(target).resolve().is_relative_to(Path(root).resolve()):
                        raise ValueError('Include escapes component: ' + ref)
                    read_xml(target)
            elif node.tag == 'Catalog':
                encoded=encode_node(node);raw_text=decode(raw)[0]
                self.parsed_catalogs[checksum]=(encoded,raw_text)
                records.append({'source_id':source_id,'path':relative,'nodes':[encoded],
                                'raw_xml':raw_text,'sha256':checksum})
            else:
                raise ValueError('Unsupported catalog root: ' + str(path))
            visiting.remove(identity)
            seen.add(identity)

        for path in pending:
            read_xml(path)
        root_path = component_path(root)
        locales = [p for p in root_path.iterdir() if p.is_dir() and re.fullmatch(r'[a-z]{4}\.sc2data',p.name,re.I)]
        for locale in locales:
            locale_id = locale.name[:2].lower()+locale.name[2:4].upper()
            for name in TEXT_FILES:
                path = locate(locale, 'LocalizedData/' + name)
                if not path.is_file():
                    continue
                raw = path.read_bytes()
                text, encoding, bom = decode(raw)
                inputs.append(evidence_file(path, raw))
                for line in text.splitlines():
                    if not line.strip() or line.lstrip().startswith(('//', '#')) or '=' not in line:
                        continue
                    k, value = line.split('=', 1)
                    identity = (locale_id, name, k.strip())
                    previous = texts.get(identity)
                    if previous:
                        if previous['value'] != value:
                            if not self.allow_conflicting_text:
                                raise ValueError('Conflicting text key: ' + str(identity))
                            conflicts = previous.setdefault('conflicting_values',[previous['value']])
                            if value not in conflicts:
                                conflicts.append(value)
                        continue
                    texts[identity] = {'value': value, 'source_id': source_id, 'file': str(path),
                                       'encoding': encoding, 'bom': bom}
        for name in ('ComponentList.SC2Components', 'DocumentInfo', 'Base.SC2Data/DocumentInfo'):
            path = locate(root, name)
            if path.is_file():
                inputs.append(evidence_file(path, path.read_bytes()))
        source = {'id': source_id, 'name': Path(root).name, 'root': str(root),
                  'fingerprint': digest(inputs)}
        self.components[key] = (source, records, texts, inputs)
        return self.components[key]


class Context:
    def __init__(self, path, *, mods_dir=None, campaigns_dir=None, official_cache=None, loader=None,
                 graph=None):
        self.path = Path(path).resolve()
        mods = Path(mods_dir) if mods_dir else next((p for p in self.path.parents if p.name.casefold() == 'mods'), self.path.parent)
        self.graph = graph if graph is not None else build_dependency_graph(
            self.path, mods, campaigns_dir=Path(campaigns_dir) if campaigns_dir else None,
            official_cache=official_cache)
        self.state = dependency_state(self.graph)
        self.loader = loader or ComponentLoader(allow_conflicting_text=True)
        self.sources, records, self.texts, self.inputs = [], [], {}, []
        self.official_ids, self.local_ids = set(), set()
        self.official_sources = set()
        self.source_roots = {}
        self.component_issues = []
        self.inventories = {}
        ordered = self.graph.get('traversal_order', [])
        for key in ordered:
            node = self.graph['nodes'][key]
            root = Path(node['path'])
            try:
                source, files, texts, inputs = self.loader.read(root)
            except (ValueError, OSError, ET.ParseError) as exc:
                self.component_issues.append({'code': 'component_read_error', 'path': str(root), 'detail': str(exc)})
                continue
            self.sources.append(source)
            records.extend(files)
            self.texts.update(texts)  # Same locale only; later component wins.
            self.inputs.extend(inputs)
            self.source_roots[source['id']] = root
            self.inventories[str(root)] = component_listing(root)
            ids = {(family(n['@tag']), n.get('attributes', {}).get('id')) for r in files
                   for n in elements(r['nodes'][0]) if n['@tag'].startswith('C') and n.get('attributes', {}).get('id')}
            if node.get('origin') == 'casc' or node.get('official') is True:
                self.official_ids.update(ids)
                self.official_sources.add(source['id'])
            if root.resolve() == self.path:
                self.local_ids.update(ids)
            info=node.get('info_component')
            if info:
                registered=locate(root,info)
                if registered.is_file() and not any(r['path']==str(registered) for r in self.inputs):
                    self.inputs.append(evidence_file(registered,registered.read_bytes()))
            manifest=cache_manifest(root)
            if manifest and not any(r['path']==str(manifest) for r in self.inputs):
                self.inputs.append(evidence_file(manifest,manifest.read_bytes()))
                metadata=json.loads(manifest.read_text(encoding='utf-8'))
                build=Path(metadata['identity']['install'])/'.build.info'
                if build.is_file():
                    self.inputs.append(evidence_file(build,build.read_bytes()))
        self.catalog = Catalog(self.sources, records)
        self.definition_index = {(d['source_id'],d['file'],d['ordinal']):d for d in self.catalog.definitions}
        self.text_index = defaultdict(list)
        for (locale,name,key),value in self.texts.items():
            self.text_index[key].append((locale,name,value))
        self.primary_id = str(self.path).casefold()
        self.known_ids={oid for _,oid in self.catalog.objects}
        self.incoming = None
        self._links = {}
        self._evidence = {}
        self._compatible = {}
        self._projected_nodes = {}
        self._shared_default_profiles = {}
        self.train_slots = {}
        self.target_training_products = frozenset()
        self.omit_campaign_attachments = {}
        self.reviewed_official_english_voices = {}
        self.reviewed_shared_ui_templates = {}
        self.external_inputs = []
        self.external_hits = defaultdict(list)
        self.external_unknown = []
        self.reviewed_campaign_uses = {}
        self._scan_external()
        # Defaults/const conflicts within a component cannot be ordered by filename.
        grouped = defaultdict(list)
        for definitions in self.catalog.defaults.values():
            for d in definitions:
                grouped[d['source_id'], d['tag']].append(d)
        for (sid, tag), ds in grouped.items():
            if len({d['file'] for d in ds}) > 1:
                for n,left in enumerate(ds):
                    for right in ds[n+1:]:
                        if left['file']==right['file']:
                            continue
                        a,b=left['node'],right['node'];empty={'@tag':tag,'attributes':{},'children':[]}
                        ab=merge_node(merge_node(empty,a),b);ba=merge_node(merge_node(empty,b),a)
                        append=any(c['@tag'].endswith('Array') and 'index' not in c['attributes']
                                   for node in (a,b) for c in self._descendants(node))
                        if (append or flatten(ab)!=flatten(ba) or ab['attributes']!=ba['attributes']
                                or {**tokens_from(a),**tokens_from(b)}!={**tokens_from(b),**tokens_from(a)}):
                            self.component_issues.append({'code':'ambiguous_default_order','source_id':sid,
                                                          'tag':tag,'files':[left['file'],right['file']]})
        self.fingerprint = digest(self.inputs + self.external_inputs)

    @property
    def complete(self):
        return self.state['status'] == 'complete' and not any(
            i['code']!='ambiguous_default_order' for i in self.component_issues)

    def _scan_external(self):
        """Index exact ID evidence; arbitrary scripts remain an explicit unknown."""
        root = component_path(self.path)
        paths = [p for p in root.rglob('*') if p.is_file() and
                 (p.name == 'Triggers' or p.suffix.casefold() in {'.galaxy', '.sc2layout'})]
        local_tokens = {oid for _, oid in self.local_ids}
        seen = set()
        for path in paths:
            raw = path.read_bytes()
            self.external_inputs.append(evidence_file(path, raw))
            try:
                text = decode(raw)[0]
                reference_groups = external_reference_groups(path,text)
            except UnicodeError:
                self.external_unknown.append({'code': 'external_encoding_unknown', 'file': str(path)})
                continue
            except ET.ParseError:
                self.external_unknown.append({'code':'external_trigger_xml_unverified','file':str(path)})
                continue
            for catalog_family, references in reference_groups.items():
                for token in sorted(set(re.findall(r'[A-Za-z0-9_]+',references)) & local_tokens):
                    hit = {'file':str(path),'kind':'ui' if path.suffix.casefold()=='.sc2layout' else 'script'}
                    if catalog_family:
                        hit['catalog'] = catalog_family
                    self.external_hits[token].append(hit)
            # Generated Galaxy is evidence only. No editing or compilation here.
            if (path.suffix.casefold() == '.galaxy' and path.name not in {'MapScript.galaxy'}
                    and not re.fullmatch(r'Lib\w+(?:_h)?\.galaxy', path.name)):
                seen.add(str(path))
        self.external_unknown.extend({'code': 'script_semantics_unverified', 'file': p} for p in sorted(seen))

    def review_campaign_callers(self, reviews):
        fingerprints = {row['path']:row['sha256'] for row in self.external_inputs}
        for review in reviews:
            if not isinstance(review,dict) or any(not isinstance(review.get(key),str) or not review[key].strip()
                                                  for key in ('object','file','sha256','reason')):
                raise ValueError('Campaign caller review requires an object, source file, hash and reason')
            identity = tuple(review['object'].split(':',1))
            full = str(locate(self.path,review['file']))
            if fingerprints.get(full)!=review['sha256']:
                raise ValueError('Changed campaign caller evidence: '+review['file'])
            if len(identity)!=2 or not any(hit['file']==full and hit.get('catalog',identity[0])==identity[0]
                                           for hit in self.external_hits.get(identity[-1],())):
                raise ValueError('Campaign caller review does not match a catalog reference: '+review['object'])
            self.reviewed_campaign_uses[review['object'],full] = review

    def object_links(self, identity):
        if identity in self._links:
            return self._links[identity]
        node = self.effective_node(identity)
        if node is None:
            return [], []
        rows, issues = links(node, *identity)
        rows=[row for row in rows if row.get('role')!='runtime_alias' or
              tuple(row['target'].split(':',1)) in self.catalog.objects]
        if identity[0]=='Actor':
            known_targets={r['target'].split(':',1)[1] for r in rows}
            for child in [node,*self._descendants(node)]:
                for attr in ('Terms','Send','Target','Subject'):
                    value=child.get('attributes',{}).get(attr,'')
                    unknown=(actor_reference_tokens(attr,value) & self.known_ids)-known_targets
                    if unknown:
                        issues.append({'code':'unclassified_actor_reference','source':':'.join(identity),
                                       'attribute':attr,'value':value,'possible_ids':sorted(unknown)})
        fields = self.catalog.explain_fields(*identity)
        defs = self.definition_index
        for row in rows:
            origin = fields.get(row.get('lookup'), {}).get('source')
            if origin:
                row['provenance'] = origin
                definition = defs.get((origin['source_id'], origin['file'], origin['ordinal']))
                if definition:
                    row['inherited'] = definition['id'] != identity[1]
                    row['default'] = definition['default'] and not definition['id']
        self._links[identity] = rows, issues
        return rows, issues

    def object_evidence(self,identity):
        if identity not in self._evidence:
            node=self.effective_node(identity)
            fields=self.catalog.explain_fields(*identity)
            if identity in self._projected_nodes:
                fields={key:fields[key] for key in flatten(node) if key in fields}
            self._evidence[identity]={
                'fields':fields,
                'definitions':[{k:d[k] for k in ('source_id','file','ordinal','parent','tag')}
                               for d in self.catalog.objects[identity]],
                'original_xml':[render_node(d['node']) for d in self.catalog.objects[identity]],
                'effective_xml':render_node(node)}
        return self._evidence[identity]

    def equivalent(self,target,identity):
        key=(id(target),identity)
        if key not in self._compatible:
            self._compatible[key]=semantic_node(self.effective_node(identity))==semantic_node(target.effective_node(identity))
        return self._compatible[key]

    def shared_default_profile(self, target, catalog_family):
        """Compare inherited declarations that the native engine supplies on both sides."""
        key = (id(target),catalog_family)
        if key in self._shared_default_profiles:
            return self._shared_default_profiles[key]
        profiles = []
        for context in (self,target):
            tags = {tag for tag in context.catalog.defaults if tag=='CBase' or family(tag)==catalog_family}
            if not context.complete or any(issue['code']=='ambiguous_default_order' and issue['tag'] in tags
                                           for issue in context.component_issues):
                self._shared_default_profiles[key] = None
                return None
            declarations, constants = {}, {}
            for tag in sorted(tags):
                nodes = [d['node'] for d in context.catalog.defaults[tag]]
                declarations[tag] = [(semantic_node(node),tokens_from(node)) for node in nodes]
                for node in nodes:
                    values = set(flatten(node).values()) | set(tokens_from(node).values())
                    while values:
                        ref = values.pop()
                        if ref in context.catalog.constants and ref not in constants:
                            constants[ref] = context.catalog.constants[ref]
                            values.add(constants[ref])
            scoped = {'.'.join(path):values for path,values in context.catalog.scoped_constants.items()
                      if path[0]=='CBase' or family(path[0])==catalog_family}
            profiles.append(digest({'defaults':declarations,'constants':constants,'scoped_constants':scoped}))
        result = profiles[0] if profiles[0]==profiles[1] else None
        self._shared_default_profiles[key] = result
        return result

    def shared_native_optional_reference(self, target, edge):
        """Keep empty presentation defaults supplied by an identical, active official template."""
        scope = edge.get('provenance',{})
        origin = scope.get('source_id')
        if (not edge.get('inherited') or origin not in self.official_sources
                or origin not in target.official_sources):
            return False
        binding = (origin,scope.get('file'),scope.get('ordinal'))
        source_def = self.definition_index.get(binding)
        target_def = target.definition_index.get(binding)
        if not source_def or not target_def or source_def['node']!=target_def['node']:
            return False
        destination = tuple(edge['target'].split(':',1))
        if destination in self.catalog.objects or destination in target.catalog.objects:
            return False
        slot = edge['lookup'].split('|',1)[0]
        if destination[0]=='DataCollection' and slot=='DataCollection' and edge.get('default'):
            return True
        raw = flatten(source_def['node']).get(edge['lookup'].strip('|'),'')
        if destination[0]=='text' and edge.get('default') and '##id##' in raw:
            key = destination[1]
            return (raw.replace('##id##',edge['source'].split(':',1)[1])==key
                    and key not in self.text_index and key not in target.text_index)
        if (destination[0]=='Tactical' and source_def['tag']=='CUnit'
                and slot=='TacticalAI' and edge.get('default') and raw=='##id##'):
            return True
        if (destination[0]=='Validator' and source_def['tag'].startswith('CEffect')
                and slot=='ValidatorArray' and edge.get('default') and raw=='##id##TargetFilters'):
            return True
        if (destination==('Button','RallyExtra') and source_def['tag']=='CAbilRally'
                and edge.get('default') and raw=='RallyExtra'
                and edge['lookup'] in {'CmdButtonArray|Rally2|@DefaultButtonFace',
                                       'CmdButtonArray|Rally3|@DefaultButtonFace'}):
            return True
        if not edge['source'].startswith('Actor:'):
            return False
        if source_def['tag']=='CActorUnit' and source_def['id']=='GenericUnitBase' and destination[0]=='Model':
            if (slot,raw) in {('EventDataFootprint','##unitName##Footprint'), ('DeathArray','##unitName##')}:
                return True
        if source_def['tag']=='CActorAction':
            if destination[0] in {'Model','Sound'}:
                # Shared attack maps supply optional presentation overrides for
                # each impact/damage surface. Missing overrides use the engine's default.
                if slot in {'LaunchAssets','ImpactMap','DamageMap'} and re.fullmatch(
                        r'##id##[A-Za-z0-9_]+',raw):
                    return True
                if slot=='ContainerAssets' and raw in {'BogusBunkerAttackLaunch','##effectAttack##BunkerAttackLaunch'}:
                    return True
            if destination==('Effect','Bogus') and slot=='On':
                terms = [raw] if raw else [child.get('attributes',{}).get('Terms','')
                         for child in elements(source_def['node']) if child['@tag']=='On']
                if any(re.search(r'\bEffect\.(?:Bogus|##effect(?:Attack|Impact|Launch)##)\.',value)
                       for value in terms):
                    return True
        native_actor = tuple(edge['source'].split(':',1))
        if (edge.get('default') and raw=='##id##' and native_actor in self.official_ids
                and native_actor in target.official_ids
                and (source_def['tag'],slot,destination[0]) in {
                    ('CActorModel','Model','Model'), ('CActorSound','Sound','Sound')}):
            return True
        return ((destination[0]=='Sound' and slot in {'SoundArray','GroupSoundArray','DeathArray'})
                or (destination[0]=='Actor' and slot in {'Beam','Missile'} and source_def['tag']=='CActorAction'))

    def effective_node(self, identity):
        if identity in self._projected_nodes:
            return self._projected_nodes[identity]
        original = self.catalog._effective_node(*identity)
        if original is None or not self.omit_campaign_attachments or identity[0]!='Unit':
            return original
        omitted = self.omit_campaign_attachments
        node = copy.deepcopy(original)
        children = []
        for child in node['children']:
            tag = child.get('@tag')
            attrs = child.get('attributes',{})
            link = attrs.get('Link',attrs.get('value'))
            if tag=='AbilArray' and link in omitted['abilities']:
                continue
            if tag=='BehaviorArray' and link in omitted['behaviors']:
                continue
            if tag=='CardLayouts':
                original_entries = child.get('children', [])
                child['children'] = [button for button in original_entries
                                     if not self._omitted_layout_button(button)]
                # Later pages already carry their resolved array indices.
                if original_entries and not child['children'] and (
                    not attrs or (child.get('_implicit_page_index') and set(attrs) == {'index'})
                ):
                    continue
            children.append(child)
        node['children'] = children
        if node!=original:
            self._projected_nodes[identity] = node
        return self._projected_nodes.get(identity,original)

    def _omitted_layout_button(self, button):
        if button.get('@tag')!='LayoutButtons':
            return False
        attrs = button.get('attributes',{})
        ability = attrs.get('AbilCmd','').partition(',')[0]
        return (ability in self.omit_campaign_attachments['abilities']
                or attrs.get('Face') in self.omit_campaign_attachments['buttons'])

    def focus_campaign_attachments(self, selection):
        kinds = {'abilities':'Abil','behaviors':'Behavior','buttons':'Button'}
        if not isinstance(selection,dict) or selection.keys()-kinds.keys():
            raise ValueError('Campaign attachment scope accepts abilities, behaviors and buttons')
        for key, catalog in kinds.items():
            ids = selection.get(key,[])
            if not isinstance(ids,list) or not all(isinstance(oid,str) and (catalog,oid) in self.catalog.objects for oid in ids):
                raise ValueError('Unknown '+catalog+' ID in campaign attachment scope')
        self.omit_campaign_attachments = {key:frozenset(selection.get(key,[])) for key in kinds}

    def focus_training_slots(self, selection):
        for ability, slots in selection.items():
            identity = ('Abil',ability)
            original = self.catalog._effective_node(*identity)
            if original is None or original['@tag']!='CAbilTrain':
                raise ValueError('Training slot selection requires a CAbilTrain object: '+ability)
            available = {semantic_index(child) for child in elements(original) if child['@tag']=='InfoArray'}
            if not isinstance(slots,list) or not slots or not all(isinstance(slot,str) and slot in available for slot in slots):
                raise ValueError('Unknown or empty slot selection for '+ability)
            selected = frozenset(slots)
            node = copy.deepcopy(original)
            node['children'] = [child for child in node['children']
                                if child.get('@tag')!='InfoArray' or semantic_index(child) in selected]
            self._projected_nodes[identity] = node
            self.train_slots[ability] = selected

    @staticmethod
    def _descendants(node):
        for child in elements(node):
            yield child
            yield from Context._descendants(child)

    def reverse_links(self):
        if self.incoming is not None:
            return self.incoming
        incoming = defaultdict(list)
        seen=set()
        for definition in self.catalog.definitions:
            # Index literal candidates cheaply; evaluate overridden/inherited
            # semantics only for backlinks actually reached by this migration.
            if definition['family'] not in {'Actor', 'Abil', 'Upgrade', 'Unit', 'Effect'} or not definition['id']:
                continue
            rows, _ = links(definition['node'],definition['family'],definition['id'])
            for row in rows:
                identity=(row['source'],row['target'],row['field'])
                if identity not in seen:
                    incoming[row['target']].append(row);seen.add(identity)
        self.incoming = incoming
        return incoming

    def incoming_for(self,key,*,include_gameplay=False):
        origins={row['source'] for row in self.reverse_links().get(key,[]) if row.get('role')!='parent' and
                 ((row['source'].startswith('Actor:') and row.get('role') in {'binding','actor_event'}
                   and not row.get('optional_condition')) or
                  (include_gameplay and row['source'].split(':',1)[0] in {'Abil','Unit','Upgrade','Effect'}))}
        return [row for origin in sorted(origins) for row in self.object_links(tuple(origin.split(':',1)))[0]
                if row['target']==key]

    def summary(self):
        return {'path': str(self.path), 'fingerprint': self.fingerprint,
                'dependency_status': self.state['status'], 'dependency_problems': self.state['problems'],
                'component_issues': self.component_issues, 'complete': self.complete,
                'official_components': [s['name'] for s in self.sources if s['id'] in self.official_sources],
                'external_unknown': self.external_unknown,
                'context':{'mods_dir':self.state.get('mods_dir'),'campaigns_dir':self.state.get('campaigns_dir'),
                           'official_cache':(self.state.get('official_cache') or {}).get('root',False)}}


def classification(context, identity):
    node = context.catalog._effective_node(*identity)
    fields = flatten(node)
    rows, _ = context.object_links(identity)
    actor = any(e['source'].startswith('Actor:') and e.get('role') == 'binding'
                for e in context.incoming_for(':'.join(identity),include_gameplay=True))
    producing = any(e['source'].startswith('Abil:') and any(t in e['field'] for t in ('InfoArray', 'SpawnUnit', 'AmmoUnit', 'MorphUnit'))
                    for e in context.incoming_for(':'.join(identity),include_gameplay=True))
    flags = {p: v for p,v in fields.items() if p.startswith(('FlagArray|', 'Flags|', 'EditorFlags|'))}
    helper = [p for p,v in flags.items() if v == '1' and any(t in p for t in ('Missile', 'Dummy', 'NoDraw', 'EditorHidden'))]
    abilities = [e for e in rows if e['target'].startswith('Abil:')]
    weapons = [e for e in rows if e['target'].startswith('Weapon:')]
    cards = any(p.startswith('CardLayouts') for p in fields)
    if helper:
        kind = 'auxiliary'
    elif actor and (abilities or weapons or cards or producing or any('Structure' in p and v=='1' for p,v in flags.items())):
        kind = 'playable'
    else:
        kind = 'needs_selection'
    return {'kind': kind, 'evidence': {'actor_binding': actor, 'production_reference': producing,
            'abilities': len(abilities), 'weapons': len(weapons), 'command_card': cards, 'helper_flags': helper}}


def source_key(path):
    """Stable ASCII namespace, independent of absolute installation path."""
    stem = Path(path).stem
    name = re.sub(r'[^A-Za-z0-9_]', '_', stem)
    return (name if name and name[0].isalpha() else 'Source_' + name) + '_' + digest(stem.encode())[:6]


def mapped_id(prefix, context, identity):
    old = identity[1]
    clean = re.sub(r'[^A-Za-z0-9_]', '_', old)
    suffix = '_' + digest(old.encode())[:8] if clean != old else ''
    return prefix + source_key(context.path) + '_' + clean + suffix


def model_asset_paths(payload):
    """Bounded M3 CHAR extraction, adapted from SC2EditorTool (MIT)."""
    import struct
    if len(payload) < 12 or payload[:4] != b'43DM':
        raise ValueError('Unsupported or corrupt M3 header')
    offset, count = struct.unpack_from('<II', payload, 4)
    if offset < 12 or offset > len(payload) or count > (len(payload) - offset) // 16:
        raise ValueError('Corrupt M3 section table')
    result = set()
    for i in range(count):
        tag, start, size, _ = struct.unpack_from('<4sIII', payload, offset + i * 16)
        if tag != b'RAHC':
            continue
        if start > len(payload) or size > len(payload) - start:
            raise ValueError('Corrupt M3 CHAR section')
        for raw in payload[start:start+size].split(b'\0'):
            try:
                path = raw.decode('utf-8')
            except UnicodeError:
                continue
            if ASSET.search(path):
                result.add(str(safe_relative(path)))
    return sorted(result)


class Resources:
    def __init__(self, context, *, casc=None):
        self.context, self.casc, self.cache = context, casc, {}
        self.models={}

    def read(self, path, locale=None):
        path = str(safe_relative(path))
        key = (locale, path.casefold())
        if key in self.cache:
            return self.cache[key]
        for source in reversed(self.context.sources):
            prefixes = (locale + '.SC2Assets', locale + '.SC2Data') if locale else ('Base.SC2Assets', 'Base.SC2Data', '')
            for prefix in prefixes:
                full = locate(source['root'], (prefix + '/' if prefix else '') + path)
                if full.is_file():
                    raw = full.read_bytes()
                    row = {'path': path, 'locale': locale, 'sha256': digest(raw),
                           'source_id': source['id'], 'evidence': evidence_file(full, raw)}
                    self.cache[key] = row
                    return row
            if self.casc and source['id'] in self.context.official_sources:
                manifest = cache_manifest(Path(source['root']))
                logical = Path(source['root']).relative_to(manifest.parent).as_posix()
                for prefix in prefixes:
                    name = logical + '/' + (prefix + '/' if prefix else '') + path
                    raw = self.casc.read(name)
                    if raw is not None:
                        row = {'path': path, 'locale': locale, 'sha256': digest(raw), 'source_id': source['id'],
                               'evidence': {'casc_path': name, 'sha256': digest(raw),
                                            'manifest': str(manifest)}}
                        self.cache[key] = row
                        return row
        self.cache[key] = None
        return None

    def model_references(self,row):
        checksum=row['sha256']
        if checksum not in self.models:
            evidence=row['evidence']
            raw=component_path(evidence['path']).read_bytes() if evidence.get('path') else self.casc.read(evidence['casc_path'])
            if raw is None or digest(raw)!=checksum:
                raise ValueError('Model changed during analysis')
            self.models[checksum]=model_asset_paths(raw)
        return self.models[checksum]


def official_english_voice_reference(path, english_path, source_reader, target_reader):
    """Retain a reviewed official enUS path when the local client lacks its bytes."""
    source = source_reader.read(path,'zhCN')
    target = target_reader.read(path,'zhCN')
    if not source or not target or source['sha256']!=target['sha256']:
        return None
    official_zh = english_path.replace('/enUS.SC2Assets/', '/zhCN.SC2Assets/').casefold()
    for row in (source,target):
        actual = row['evidence'].get('casc_path','').replace('\\','/').casefold()
        if actual!=official_zh:
            return None
    return {'path':path,'locale':'enUS','action':'reuse','target_present':False,
            'evidence':{'kind':'retained_official_locale_reference','casc_path':english_path,
                        'validated_companion_sha256':source['sha256']}}


def shared_ui_templates(reviews, context, target, casc):
    if not isinstance(reviews,list):
        raise ValueError('Reviewed UI templates must be a list')
    active = context.official_sources & target.official_sources
    shared = {s['name'].casefold() for s in context.sources if s['id'] in active}
    verified = {}
    for review in reviews:
        if (not isinstance(review,dict) or set(review)!={'frame','index','layout','index_sha256','layout_sha256'}
                or not all(isinstance(value,str) for value in review.values())):
            raise ValueError('Invalid reviewed UI template evidence')
        index = review['index']
        layout = review['layout']
        root, _, relative = layout.partition('/Base.SC2Data/')
        frame_set, _, frame = review['frame'].partition('/')
        safe_relative(layout)
        if (root.rsplit('/',1)[-1].casefold() not in shared or
                not root.startswith(('mods/','campaigns/')) or
                not relative.startswith('UI/Layout/') or Path(relative).stem!=frame_set or not frame or
                index!=root+'/Base.SC2Data/UI/Layout/DescIndex.SC2Layout'):
            continue
        if casc is None:
            continue
        index_data,layout_data = casc.read(index),casc.read(layout)
        if (index_data is None or layout_data is None or digest(index_data)!=review['index_sha256']
                or digest(layout_data)!=review['layout_sha256']):
            continue
        registered = any(node.get('path','').replace('\\','/').casefold()==relative.casefold()
                         for node in ET.fromstring(index_data).iter('Include'))
        if registered and any(node.get('name')==frame for node in ET.fromstring(layout_data).iter('Frame')):
            verified[review['frame']] = review
    return verified


def closure(context, root, target, prefix, *, casc=None, max_objects=2000, preserve_ids=False):
    pending, objects, edges, issues, optional = deque([root]), {}, [], [], []
    assets, textkeys = set(), set()
    identity_references,upgrade_mutations,actor_conditions=[],[],[]
    text_unit_refs=set()
    def include_text(key):
        if key in textkeys:
            return
        textkeys.add(key)
        for _,_,record in context.text_index.get(key,[]):
            for child in TEXT_REF.findall(record['value']):
                include_text(child)
            for ref in text_data_links(record['value']):
                referenced=tuple(ref.split(':',1))
                if referenced[0]=='Unit' and referenced!=root:
                    text_unit_refs.add(ref)
                else:
                    pending.append(referenced)
    while pending:
        identity = pending.popleft()
        key = ':'.join(identity)
        if key in objects:
            continue
        if len(objects)>=max_objects:
            issues.append({'code':'object_budget_exceeded','limit':max_objects,'remaining':len(pending)+1})
            break
        node = context.effective_node(identity)
        if node is None:
            issues.append({'code': 'missing_object', 'object': key})
            objects[key] = {'action': 'missing', 'id': identity[1]}
            continue
        rows, diagnostics = context.object_links(identity)
        issues.extend(diagnostics)
        if context.train_slots and identity[0]=='Unit':
            for child in context._descendants(node):
                command = child['attributes'].get('AbilCmd','')
                ability,_,slot = command.partition(',')
                selected = context.train_slots.get(ability)
                if selected is not None and slot not in selected:
                    issues.append({'code':'selected_training_slot_missing','object':key,'command':command})
        target_node = target.catalog._effective_node(*identity)
        # Reuse is only permitted when all reached outgoing semantics also agree.
        same = target_node is not None and context.equivalent(target,identity)
        implicit={identity[0]+'/'+part+'/'+identity[1] for part in TEXT_PARTS}
        referenced={r['target'][5:] for r in rows if r['target'].startswith('text:')}|implicit
        if same:
            same=all(value['value']==target.texts.get((loc,name,key),{}).get('value')
                     and not value.get('conflicting_values')
                     and not target.texts.get((loc,name,key),{}).get('conflicting_values')
                     for key in referenced for loc,name,value in context.text_index.get(key,[]))
        if preserve_ids and not same and identity[0]=='Race' and target_node is not None:
            left,right = semantic_node(node),semantic_node(target_node)
            for record in (left,right):
                record['children'] = [child for child in record['children']
                                      if child['tag']!='GlossaryTeamColorIndex']
            same = left==right
        primary_owned = any(d['source_id'] == context.primary_id for d in context.catalog.objects[identity])
        action = 'reuse_candidate' if same and (preserve_ids or not primary_owned) else 'copy'
        objects[key] = {'action': action, 'id': mapped_id(prefix, context, identity),
                        'tag': node['@tag'],**context.object_evidence(identity)}
        if identity[0] in GLOBAL_FAMILIES:
            # These are global context bindings, not ownership of their starting
            # units, UI registries or entire faction tech trees. Crossing this seam
            # needs a separate project decision when the target context differs.
            objects[key]['action']='reuse' if same else 'missing'
            objects[key]['id']=identity[1]
            if not same:
                issues.append({'code':'global_context_incompatible','object':key})
            continue
        for row in rows:
            if row.get('role') == 'parent':
                # Materialized fields carry parent semantics; retain parent evidence.
                edges.append(dict(row, materialized_parent=True))
                continue
            if row.get('role')=='modifies_field':
                # An upgrade's mutation list is not ownership of every affected
                # faction object. Keep the operation, but require its destination
                # to belong to this migrated gameplay chain before export.
                upgrade_mutations.append(row);edges.append(row);optional.append(row)
                continue
            if row['target'].startswith('Unit:') and row['target']!=':'.join(root):
                product = row['target'].split(':',1)[1]
                if (identity[0]=='Abil' and identity[1] in context.train_slots
                        and row['lookup'].startswith('InfoArray|')
                        and product in context.target_training_products):
                    edge = dict(row,role='target_training_product',identity_reference=True)
                    edges.append(edge)
                    if ('Unit',product) not in target.catalog.objects:
                        issues.append({'code':'target_training_product_missing','edge':edge})
                    continue
                gameplay=(any(word in row['field'] for word in ('SpawnUnit','AmmoUnit','MorphUnit','InfoArray'))
                          or (node['@tag']=='CEffectCreateUnit' and '/Unit' in row['field']))
                if not gameplay:
                    identity_references.append(row);edges.append(dict(row,identity_reference=True))
                    continue
            target_key = row['target']
            if preserve_ids and row.get('subject_scope')=='Caster' and row['role']=='actor_scope_key':
                actor = tuple(target_key.split(':',1))
                source_actor = context.effective_node(actor)
                target_actor = target.effective_node(actor)
                if source_actor and target_actor and source_actor['@tag']==target_actor['@tag']=='CActorUnit':
                    binding = source_actor['attributes'].get('unitName')
                    if (binding and binding!=root[1] and binding==target_actor['attributes'].get('unitName')
                            and ('Unit',binding) in target.catalog.objects):
                        edges.append(dict(row,role='target_caster_actor_scope',identity_reference=True))
                        continue
            observes_behavior = (
                node['@tag']=='CValidatorUnitCompareBehaviorCount' and row['lookup'] in {'Behavior','|@Behavior'}
                or identity[0]=='Actor' and row['role']=='actor_event' and row['lookup'].endswith('|@Terms')
            )
            if (preserve_ids and observes_behavior and target_key.startswith('Behavior:')
                    and tuple(target_key.split(':',1)) in target.catalog.objects):
                # Event terms and predicates observe the status. A separate
                # application of this status still traces its full definition.
                edges.append(dict(row,role='target_predicate_identity',identity_reference=True))
                continue
            if (preserve_ids and row['role']=='actor_identity_condition'
                    and tuple(target_key.split(':',1)) in target.catalog.objects):
                edges.append(dict(row,role='target_predicate_identity',identity_reference=True))
                continue
            if (preserve_ids and row['role']=='actor_event' and row.get('optional_condition')
                    and target_key.startswith('Abil:')):
                cargo_id = tuple(target_key.split(':',1))
                source_ability = context.catalog.objects.get(cargo_id)
                target_ability = target.catalog.objects.get(cargo_id)
                if (source_ability and target_ability
                        and source_ability[-1]['tag']==target_ability[-1]['tag']=='CAbilTransport'):
                    edges.append(dict(row,role='target_predicate_identity',identity_reference=True))
                    continue
            if preserve_ids and context.shared_native_optional_reference(target,row):
                edges.append(dict(row,role='shared_native_optional_reference'))
                continue
            if row.get('optional_condition') or row.get('role') == 'modifies_field':
                optional.append(row)
                if row.get('role') == 'modifies_field':
                    # Upgrade effects mutate fields and need their referenced object.
                    pending.append(tuple(row['target'].split(':', 1)))
                else:
                    guarded=tuple(row['target'].split(':',1))
                    # Validators constrain the kept actor. Broad lifecycle unit
                    # guards do not import unrelated units as additional roots.
                    if guarded[0]=='Validator' or guarded==root:
                        pending.append(tuple(row['target'].split(':', 1)))
                    else:
                        actor_conditions.append((row,guarded))
                edges.append(row)
                continue
            edges.append(row)
            if target_key.startswith('asset:'):
                assets.add(target_key[6:])
            elif target_key.startswith('text:'):
                include_text(target_key[5:])
            elif row.get('default') and tuple(target_key.split(':',1)) not in context.catalog.objects:
                issues.append({'code': 'default_reference_unresolved', 'edge': row})
            elif row.get('conditional') and tuple(target_key.split(':',1)) not in context.catalog.objects:
                issues.append({'code': 'runtime_reference_unresolved', 'edge': row})
            else:
                pending.append(tuple(target_key.split(':', 1)))
        incoming_rows = context.incoming_for(key,include_gameplay=identity==root) if identity[0] in ACTOR_EVENT_SOURCES else ()
        for row in incoming_rows:
            origin = tuple(row['source'].split(':',1))
            if (origin[0] == 'Actor' and not row.get('inherited') and not row.get('default')
                    and row.get('role') in {'binding','actor_event'} and not row.get('optional_condition')):
                defs = context.catalog.objects.get(origin, [])
                unit_actor = defs and defs[-1]['tag'] in {'CActorUnit','CActorMissile'}
                if not unit_actor or row['field'].endswith('/@unitName'):
                    pending.append(origin)
                    edges.append(dict(row, reverse=True))
            elif identity == root and origin[0] in {'Abil','Unit','Upgrade'}:
                optional.append(dict(row, reverse=True))
        # Standard implicit names are real localization anchors too.
        for textkey in sorted(implicit):
            if textkey in context.text_index:
                include_text(textkey)
                if preserve_ids:
                    edges.append({'source':key,'target':'text:'+textkey,'role':'implicit_text'})
        for hit in context.external_hits.get(identity[1], []):
            if hit.get('catalog',identity[0])!=identity[0]:
                continue
            review = context.reviewed_campaign_uses.get((key,hit['file']))
            if review:
                optional.append({'source':key,'role':'reviewed_campaign_caller',**hit,'review':review})
            else:
                issues.append({'code': 'external_mechanism_reference', 'object': key, **hit})
        fields = flatten(node)
        if any(p.startswith(('CustomUnitStatusFrame', 'StatusBarOn|Custom')) for p in fields):
            frame = fields.get('CustomUnitStatusFrame',fields.get('|@CustomUnitStatusFrame'))
            review = context.reviewed_shared_ui_templates.get(frame)
            if review:
                optional.append({'source':key,'role':'reviewed_shared_ui_template','review':review})
            else:
                issues.append({'code': 'custom_ui_dependency', 'object': key})
    # Text references can reach additional catalog records; handle through a second closure
    # at the caller, never treat their embedded IDs as free-form replacements.
    texts, text_pending = {}, deque(textkeys)
    for row,guarded in actor_conditions:
        # An event may observe an ability, weapon or effect already reached
        # through gameplay. Its final package ID is available after closure.
        if (objects.get(row['target'],{}).get('action') in {'copy','reuse_candidate','reuse'}
                or context.equivalent(target,guarded)):
            continue
        issues.append({'code':'optional_condition_unresolved','edge':row})
    for row in identity_references:
        if row['target'] not in objects and target.catalog._effective_node(*row['target'].split(':',1)) is None:
            issues.append({'code':'referenced_unit_requires_selection','edge':row})
    for row in upgrade_mutations:
        if row['target'] not in objects:
            issues.append({'code':'upgrade_mutation_outside_chain','edge':row})
    for ref in text_unit_refs:
        if ref not in objects and not context.equivalent(target,tuple(ref.split(':',1))):
            issues.append({'code':'text_unit_value_requires_review','object':ref})
    seen = set()
    while text_pending:
        key = text_pending.popleft()
        if key in seen:
            continue
        seen.add(key)
        found = False
        records = context.text_index.get(key, [])
        purpose = conventional_table(key)
        destination = purpose + '.txt' if purpose else None
        correct = {locale for locale, name, _ in records if name == destination}
        routed = {}
        for locale, name, value in records:
            if value.get('conflicting_values'):
                issues.append({'code':'ambiguous_text_value','key':key,'locale':locale,
                               'file':value['file'],'values':value['conflicting_values']})
            if locale in correct and name != destination:
                continue
            slot = (locale, destination or name)
            if slot in routed and routed[slot]['value'] != value['value']:
                issues.append({'code': 'ambiguous_text_table_value', 'key': key, 'locale': locale, 'file': slot[1]})
                continue
            routed[slot] = value
        for (locale, name), value in routed.items():
            found = True
            texts[locale + ':' + name + ':' + key] = {**value,'origin_file':value['file'],
                                                     'locale':locale,'file':name,'key':key}
            text_pending.extend(TEXT_REF.findall(value['value']))
            for ref in text_data_links(value['value']):
                if ref not in objects and not context.equivalent(target,tuple(ref.split(':',1))):
                    issues.append({'code':'text_catalog_dependency', 'object':ref, 'text':key})
        if not found:
            issues.append({'code':'missing_text', 'key':key})
    resources, asset_pending = {}, deque(assets)
    if not hasattr(context,'resource_reader') or context.resource_reader.casc is not casc:
        context.resource_reader=Resources(context,casc=casc)
    if not hasattr(target,'resource_reader') or target.resource_reader.casc is not casc:
        target.resource_reader=Resources(target,casc=casc)
    reader,target_reader=context.resource_reader,target.resource_reader
    while asset_pending:
        path = asset_pending.popleft()
        localized = path.replace('\\','/').casefold().startswith('localizeddata/')
        locales = sorted({k[0] for k in context.texts}) if localized else [None]
        for locale in locales:
            resource_key = (locale or '') + ':' + path.casefold()
            if resource_key in resources:
                continue
            row = reader.read(path,locale)
            existing = target_reader.read(path,locale)
            if row is None:
                reference = context.reviewed_official_english_voices.get(path.replace('\\','/').casefold())
                retained = (official_english_voice_reference(path, reference, reader, target_reader)
                            if locale=='enUS' and reference and existing is None else None)
                if retained:
                    resources[resource_key] = retained
                    continue
                resources[resource_key] = {'path':path,'locale':locale,'action':'unverified',
                                            'target_present':existing is not None}
                issues.append({'code':'asset_unverified','path':path,'locale':locale,
                               'reason':'not_in_readable_components_or_casc_not_requested'})
                continue
            action = 'reuse' if existing and existing['sha256']==row['sha256'] else 'copy'
            if existing and existing['sha256'] != row['sha256']:
                action = 'conflict'
                issues.append({'code':'resource_conflict','path':path,'locale':locale})
            resources[resource_key] = {k:v for k,v in row.items() if k != 'payload'} | {'action':action}
            if path.lower().endswith('.m3'):
                try:
                    for child in reader.model_references(row):
                        asset_pending.append(child)
                        edges.append({'source':'asset:'+path,'target':'asset:'+child,'role':'model_asset'})
                except ValueError as exc:
                    issues.append({'code':'corrupt_model','path':path,'detail':str(exc)})
    # A parent's absence/cycle is diagnosed while materializing its child.
    related = {tuple(k.split(':',1)) for k in objects}
    ancestors=list(related)
    while ancestors:
        identity=ancestors.pop()
        for definition in context.catalog.objects.get(identity,[]):
            parent=(identity[0],definition['parent'])
            if parent[1] and parent not in related:
                related.add(parent);ancestors.append(parent)
    native_defaults = {}
    for issue in context.catalog.diagnostics:
        if not issue.get('family') or (issue['family'],issue.get('id')) in related:
            if preserve_ids and issue['code']=='unverified_type_defaults':
                profile = context.shared_default_profile(target,issue['family'])
                if profile is not None:
                    key = issue['family']+':'+issue['id']
                    native_defaults[key] = {'object':key,'type':issue['type'],'shared_profile':profile}
                    continue
            issues.append(issue)
    # Follow resources and tooltip dependencies when checking equivalence.
    if preserve_ids:
        reuse_edges = [*edges]
        for record in texts.values():
            origin = 'text:'+record['key']
            value = record['value']
            identity = (record['locale'],record['file'],record['key'])
            if target.texts.get(identity,{}).get('value') != value:
                reuse_edges.append({'source':origin,'target':'different_text:'+record['key']})
            for ref in text_data_links(value):
                reuse_edges.append({'source':origin,'target':ref})
            for ref in TEXT_REF.findall(value):
                reuse_edges.append({'source':origin,'target':'text:'+ref})
        different = {edge['target'] for edge in reuse_edges if edge['target'].startswith('different_text:')}
        different.update('asset:'+record['path'] for record in resources.values()
                         if record['action']!='reuse')
        promote_copies(objects,reuse_edges,different,reuse_action='reuse_candidate')
    # Equal local fields do not establish equal descendant semantics. Promote ancestors
    # to private copies until the reuse subgraph is closed (cycles use a fixed point).
    changed = True
    while changed:
        changed = False
        for edge in edges:
            src, dst = objects.get(edge.get('source')), objects.get(edge.get('target'))
            if src and src['action']=='reuse_candidate' and dst and dst['action'] not in {'reuse_candidate','reuse'}:
                src['action']='copy'; changed=True
    for key,obj in objects.items():
        if obj['action']=='reuse_candidate':
            obj['action']='reuse';obj['id']=key.split(':',1)[1]
    reached_types={base for obj in objects.values() if obj.get('tag') for base in default_types(obj['tag'])}
    issues.extend(i for i in context.component_issues if i['code']!='ambiguous_default_order' or i['tag'] in reached_types)
    issues.extend(i for i in target.component_issues if i['code']=='ambiguous_default_order' and i['tag'] in reached_types)
    if not context.complete:
        issues.append({'code':'source_dependency_incomplete','problems':context.state['problems']})
    if not target.complete:
        issues.append({'code':'target_dependency_incomplete','problems':target.state['problems']})
    if context.external_unknown:
        issues.append({'code':'external_semantics_unverified','evidence':context.external_unknown})
    issues = list({json.dumps(v,sort_keys=True):v for v in issues}.values())
    return {'root':':'.join(root),'source':str(context.path),'objects':objects,'edges':edges,
            'optional_connections':optional,'resources':resources,'texts':texts,
            'native_defaults':list(native_defaults.values()),
            'issues':issues,'executable':not issues,'next_step':'resolve_reported_issues' if issues else 'export_and_preview'}


def promote_copies(objects, edges, different=(), *, reuse_action='reuse'):
    """Propagate incompatible dependencies, including actors that listen to a copied object."""
    def reference_key(key):
        return key.replace('\\','/').casefold() if key.startswith('asset:') else key

    incoming = defaultdict(set)
    for edge in edges:
        if edge.get('materialized_parent'):
            continue
        source, target = reference_key(edge['source']), reference_key(edge['target'])
        incoming[target].add(source)
        if edge.get('reverse') and edge.get('role') in {'binding','actor_event'}:
            incoming[source].add(target)
    pending = deque(reference_key(key) for key in different)
    pending.extend(key for key,obj in objects.items() if obj['action'] in {'copy','missing'})
    seen = set(pending)
    while pending:
        for parent in incoming[pending.popleft()]:
            if parent in seen:
                continue
            obj = objects.get(parent)
            if obj is not None:
                if obj['action'] != reuse_action:
                    continue
                if parent.split(':',1)[0] in GLOBAL_FAMILIES:
                    continue
                obj['action'] = 'copy'
            seen.add(parent)
            pending.append(parent)


def allocate_preserved_ids(candidates, target):
    objects_by_source, edges_by_source = defaultdict(dict), defaultdict(list)
    for candidate in candidates:
        sid, chain = candidate['source'], candidate['chain']
        for key,obj in chain['objects'].items():
            if key not in objects_by_source[sid] or obj['action']=='copy':
                objects_by_source[sid][key]=obj.copy()
        edges_by_source[sid].extend(chain['edges'])
    occupied = {family+':'+oid for family,oid in target.catalog.objects}
    used = set(occupied)
    deferred = []
    for sid, objects in sorted(objects_by_source.items()):
        promote_copies(objects,edges_by_source[sid])
        for key, obj in sorted(objects.items()):
            family, oid = key.split(':',1)
            obj['id'] = oid
            if obj['action']!='copy':
                continue
            if key in used:
                reason = 'target_catalog_id' if key in occupied else 'selected_source_id'
                deferred.append((sid,key,obj,reason))
            else:
                used.add(key)
    conflicts = []
    for sid,key,obj,reason in deferred:
        family, oid = key.split(':',1)
        base = 'Dread_'+oid
        new_id = base
        suffix = 2
        while family+':'+new_id in used:
            new_id = f'{base}_{suffix}'
            suffix += 1
        used.add(family+':'+new_id)
        obj['id'] = new_id
        conflicts.append({'source':sid,'object':key,'id':new_id,'reason':reason})
    for row in candidates:
        chain=row['chain']
        for key in chain['objects']:
            chain['objects'][key].update(objects_by_source[row['source']][key])
    return conflicts


def analyze(sources, target, *, prefix='AmithImported_', selection=None, mods_dir=None,
            campaigns_dir=None, official_cache=None, source_caches=None, casc=None, progress=None, contexts=None,
            max_objects=2000, id_policy='namespaced'):
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',prefix):
        raise ValueError('Prefix must be an ASCII catalog identifier')
    if max_objects<1:
        raise ValueError('Object budget must be positive')
    if id_policy not in {'namespaced',PRESERVE_IDS}:
        raise ValueError('Unknown migration ID policy')
    implementation=[evidence_file(path,path.read_bytes()) for path in Path(__file__).parent.glob('sc2*migrat*.py')]
    loader = ComponentLoader(allow_conflicting_text=True)
    options = {'mods_dir':mods_dir,'campaigns_dir':campaigns_dir,'official_cache':official_cache,'loader':loader}
    target_context = contexts[-1] if contexts else Context(target,**options)
    source_contexts = contexts[:-1] if contexts else (Context(path,**{**options,
        'official_cache':(source_caches or {}).get(Path(path).name,official_cache)}) for path in sources)
    if len({source_key(p) for p in sources}) != len(sources):
        raise ValueError('Source namespaces collide; use distinct component names')
    selection = selection or {}
    if not isinstance(selection.get('only',False),bool):
        raise ValueError('Selection only must be a boolean')
    train_slots = selection.get('train_slots',{})
    if not isinstance(train_slots,dict):
        raise ValueError('Training slot selection must map ability IDs to slot lists')
    products = selection.get('target_training_products',[])
    if not isinstance(products,list) or not all(isinstance(product,str) and product for product in products):
        raise ValueError('Target training products must be unit IDs')
    campaign_reviews = selection.get('reviewed_campaign_uses',[])
    if not isinstance(campaign_reviews,list):
        raise ValueError('Campaign caller reviews must be a list')
    omitted_attachments = selection.get('omit_campaign_attachments',{})
    reviewed_voices = selection.get('reviewed_official_english_voices', [])
    if not isinstance(reviewed_voices,list):
        raise ValueError('Reviewed English voices must list official enUS asset paths')
    voice_paths = {}
    for value in reviewed_voices:
        expected = (re.fullmatch(r'(?:mods/[^/]+\.sc2mod|campaigns/[^/]+\.sc2campaign)'
                                 r'/enUS\.SC2Assets/(LocalizedData/Sounds/.+\.(?:ogg|wav))', value)
                    if isinstance(value,str) else None)
        if not expected:
            raise ValueError('Invalid reviewed official enUS voice path: '+str(value))
        safe_relative(value)
        key = expected[1].casefold()
        if key in voice_paths and voice_paths[key]!=value:
            raise ValueError('Conflicting official enUS voice paths: '+value)
        voice_paths[key] = value
    selected = selection.get('units',{})
    excluded = set(selection.get('exclude',[]))
    candidates, excluded_official, by_id = [], [], defaultdict(list)
    source_summaries=[];inputs=list(target_context.inputs+target_context.external_inputs)
    inventories=dict(target_context.inventories)
    for context in source_contexts:
        context.reviewed_official_english_voices = voice_paths
        context.reviewed_shared_ui_templates = shared_ui_templates(selection.get('reviewed_shared_ui_templates',[]),
                                                                   context,target_context,casc)
        if omitted_attachments:
            context.focus_campaign_attachments(omitted_attachments)
        if campaign_reviews:
            context.review_campaign_callers(campaign_reviews)
        if train_slots:
            context.focus_training_slots(train_slots)
            context.target_training_products = frozenset(products)
        if progress:
            progress('Classifying ' + context.path.name)
        for identity in sorted(context.local_ids):
            if identity[0]!='Unit':
                continue
            if selection.get('only') and identity[1] not in selected:
                continue
            if identity in context.official_ids:
                excluded_official.append({'source':str(context.path),'id':identity[1],'reason':'official_id_in_source_dependencies'})
                continue
            row = {'source':str(context.path),'source_key':source_key(context.path),'id':identity[1],
                   'official_status':'custom' if context.complete else 'unconfirmed',
                   **classification(context,identity)}
            candidates.append(row);by_id[identity[1]].append(row)
        source_summaries.append(context.summary())
        inputs.extend(context.inputs+context.external_inputs)
        inventories.update(context.inventories)
        owned=[c for c in candidates if c['source']==str(context.path)]
        for n,candidate in enumerate(owned):
            oid=candidate['id']
            if progress:
                progress(f"Tracing {context.path.name}: {n+1}/{len(owned)} {oid}")
            candidate['chain']=closure(context,('Unit',oid),target_context,prefix,casc=casc,
                                       max_objects=max_objects,preserve_ids=id_policy==PRESERVE_IDS)
            if candidate['official_status']!='custom':
                candidate['chain']['issues'].append({'code':'official_baseline_incomplete','id':oid})
            if progress:
                progress(f"  {len(candidate['chain']['objects'])} objects; {len(candidate['chain']['issues'])} issues")
        # Source resolution caches are not shared between independent mods.
        del context
    if set(selected)-set(by_id) or excluded-set(by_id):
        raise ValueError('Selection contains IDs outside the candidate inventory')
    for candidate in candidates:
        oid=candidate['id'];variants=by_id[oid];choice=selected.get(oid)
        valid=choice in {candidate['source_key'],candidate['source'],Path(candidate['source']).name}
        candidate['selected']=oid not in excluded and (valid or (choice is None and len(variants)==1 and candidate['kind']=='playable'))
        candidate['selection_required']=len(variants)>1 and choice is None
        if choice is not None and not any(choice in {r['source_key'],r['source'],Path(r['source']).name} for r in variants):
            raise ValueError('Invalid selected source for unit: '+oid)
        if candidate['selection_required']:
            candidate['chain']['issues'].append({'code':'unit_source_choice_required','id':oid})
    selected_units = defaultdict(set)
    for candidate in candidates:
        if candidate['selected']:
            selected_units[candidate['source']].update(
                key for key,obj in candidate['chain']['objects'].items()
                if key.startswith('Unit:') and obj['action'] in {'copy','reuse_candidate','reuse'})
    for candidate in candidates:
        chain = candidate['chain']
        available = selected_units[candidate['source']]
        chain['issues'] = [issue for issue in chain['issues']
                           if issue['code']!='referenced_unit_requires_selection'
                           or issue['edge']['target'] not in available]
        for oid,choice in selected.items():
            if choice is not None and 'Unit:'+oid in chain['objects'] and choice not in {
                    candidate['source_key'],candidate['source'],Path(candidate['source']).name}:
                chain['issues'].append({'code':'chain_requires_other_selected_unit_version','id':oid,'selected_source':choice})
        chain['executable'] = candidate['selected'] and not chain['issues']
    collisions = [{'id':oid,'choices':[{'source_key':r['source_key'],'source':r['source'],
                                     'fields':r['chain']['objects'].get('Unit:'+oid,{}).get('fields',{})} for r in rows],
                   'selected_source':selected.get(oid)} for oid,rows in sorted(by_id.items()) if len(rows)>1]
    result = {'schema_version':VERSION,'kind':'sc2_unit_migration_plan','prefix':prefix,
              'target':target_context.summary(),'sources':source_summaries,
              'selection':selection,'candidates':candidates,'excluded_official':excluded_official,
              'collisions':collisions,'inputs':list({r['path']:r for r in inputs}.values()),
              'inventories':inventories,
              'summary':{'candidates':len(candidates),'selected':sum(c['selected'] for c in candidates),
                         'executable':sum(c['chain']['executable'] for c in candidates),
                         'excluded_official':len(excluded_official),'collisions':len(collisions)}}
    if id_policy==PRESERVE_IDS:
        chosen = [row for row in candidates if row['selected']]
        result['id_policy'] = id_policy
        result['id_conflicts'] = allocate_preserved_ids(chosen,target_context)
        from sc2_migrate_package import preserved_text_mappings
        result['text_mapping'] = preserved_text_mappings(chosen,target_context.texts)
    if products:
        chosen = [row for row in candidates if row['selected']]
        copied_by_source = defaultdict(set)
        for row in chosen:
            copied_by_source[row['source']].update(key for key,obj in row['chain']['objects'].items()
                                                   if obj['action']=='copy')
        for row in chosen:
            chain = row['chain']
            for edge in chain['edges']:
                if edge.get('role')=='target_training_product' and edge['target'] in copied_by_source[row['source']]:
                    chain['issues'].append({'code':'target_training_product_also_migrated','edge':edge})
                    chain['executable'] = False
    result['summary']['executable'] = sum(row['chain']['executable'] for row in candidates if row['selected'])
    # Store large field/source evidence once per source/object, with lightweight
    # per-root actions. This keeps whole-mod reports inspectable and bounded.
    evidence={}
    for candidate in candidates:
        source_evidence=evidence.setdefault(candidate['source'],{})
        for key,obj in candidate['chain']['objects'].items():
            details={k:v for k,v in obj.items() if k not in {'id','action','tag'}}
            if details:
                source_evidence[key]=details
            for field in details:
                obj.pop(field,None)
    result['object_evidence']=evidence
    resources=[r['evidence'] for c in candidates for r in c['chain']['resources'].values()
               if r.get('evidence',{}).get('path')]
    result['inputs']=list({row['path']:row for row in [*result['inputs'],*implementation,*resources]}.values())
    from sc2_archive import scan
    result['target_inventory']=scan(target_context.path)
    for row in result['inputs']:
        if digest(component_path(row['path']).read_bytes())!=row['sha256']:
            raise ValueError('Input changed during analysis: '+row['path'])
    result['plan_id']=digest(result)
    return result


def report_markdown(plan):
    lines = ['# 单位数据链迁移预检','', '此报告是静态预检；没有写入目标模组。','',
             '| 来源 | 官方依赖 | 候选 | 可执行 |','|---|---|---:|---:|']
    for source in plan['sources']:
        rows=[c for c in plan['candidates'] if c['source']==source['path']]
        lines.append(f"| {Path(source['path']).name} | {source['dependency_status']} | {len(rows)} | {sum(c['chain']['executable'] for c in rows)} |")
    lines += ['', '## 依赖与证据缺口','']
    for source in [*plan['sources'],plan['target']]:
        for problem in source['dependency_problems']+source['component_issues']:
            lines.append('- '+Path(source['path']).name+': '+str(problem))
    lines += ['', '## 候选单位','', '| 来源 | ID | 分类 | 官方判定 | 已选 | 问题数 |','|---|---|---|---|---|---:|']
    for row in plan['candidates']:
        lines.append(f"| {Path(row['source']).stem} | {row['id']} | {row['kind']} | {row['official_status']} | {row['selected']} | {len(row['chain']['issues'])} |")
    lines += ['', '## 同名来源选择','']
    for row in plan['collisions']:
        lines.append('- `'+row['id']+'`: '+', '.join(Path(c['source']).stem for c in row['choices']))
    if plan.get('id_conflicts'):
        lines += ['', '## 导入 ID 冲突','']
        for row in plan['id_conflicts']:
            lines.append(f"- `{row['object']}` → `{row['id']}` ({row['reason']})")
    counts=Counter(i['code'] for c in plan['candidates'] for i in c['chain']['issues'])
    lines += ['', '## 问题统计',''] + ['- '+k+': '+str(v) for k,v in counts.most_common()]
    lines += ['', '完整对象、字段来源、原始定义、资源、文本与 ID 映射见同目录 JSON。',
              '下一步：补齐官方证据，选择同名来源和待确认主单位，处理脚本/UI及资源问题后重新分析。','']
    return '\n'.join(lines)
