"""Read-only declaration coverage; never returns an executable partial script."""
from collections import Counter

from .errors import SC2Error
from .trigger_codegen import Generator, _SKIPPED
from .generation_context import fingerprint, capability_fingerprint


def classify_error(error):
    code = error.get('code', '') if isinstance(error, dict) else ''
    if code.startswith(('generation_context_', 'trigger_dependency_', 'dependency_', 'official_')):
        return 'dependency_incomplete'
    if code.startswith(('trigger_binding_', 'trigger_native_', 'trigger_include_', 'trigger_official_', 'trigger_compatibility_')):
        return 'binding_evidence_missing'
    if code == 'sc2_compiler_unavailable':
        return 'compile_environment_error'
    if code == 'trigger_generation_unsupported':
        if str(error.get('message', '')).startswith('legacy integer preset'):
            return 'binding_evidence_missing'
        return 'generation_unsupported'
    return 'project_source_error'


def reference_path(target, document, key, error):
    """Shortest source reference path to the failing node, without guessing hops."""
    from collections import deque
    from sc2_triggers import references
    details = error.get('details', {})
    end = (details.get('path'), tuple(details.get('node', ())))
    start = {'path': str(document.path), 'node': list(key)}
    pending = deque([(document, key, [start])]); seen = set()
    while pending:
        doc, current, route = pending.popleft()
        identity = (str(doc.path), current)
        if identity in seen:
            continue
        seen.add(identity)
        if identity == end:
            return route
        element = doc.elements.get(current)
        if element is None:
            continue
        for ref in references(element, current):
            try:
                owner, _ = target.resolve(ref, doc)
            except (SC2Error, ValueError):
                continue
            pending.append((owner, ref, route + [{'path': str(owner.path), 'node': list(ref)}]))
    return [start]


def definition_inventory(target):
    """Source inventory, deliberately separate from exercised generation coverage."""
    from .trigger_templates import expand
    documents = []
    for document in target.documents:
        macros = Counter()
        errors = []
        def collect(name, args):
            macros[name] += 1
            for arg in args:
                expand(arg, collect)
            return ''
        for key, element in document.elements.items():
            if key[1] != 'FunctionDef':
                continue
            try:
                expand(element.findtext('ScriptCode') or '', collect)
            except SC2Error as exc:
                errors.append({'node': list(key), 'error': exc.as_dict()})
        documents.append({'path': str(document.path), 'sha256': document.sha256,
                          'standard_library': document.standard,
                          'element_kinds': dict(Counter(k[1] for k in document.elements)),
                          'template_macros': dict(sorted(macros.items())), 'template_errors': errors})
    return {'scope': 'definitions observed, not all invocation shapes tested', 'documents': documents}


def _containers(value):
    """Snapshot compiler containers without copying immutable source documents."""
    if isinstance(value, dict):
        return {k: _containers(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_containers(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_containers(v) for v in value)
    if isinstance(value, set):
        return set(value)
    return value


def _category(error):
    code = error['code']
    if code == 'trigger_generation_unsupported':
        return 'generation_gap'
    if code in {'trigger_validation_failed', 'trigger_argument_missing', 'trigger_argument_foreign'}:
        return 'invalid_input'
    if 'missing' in code or 'unresolved' in code:
        return 'unresolved_input'
    return 'binding_or_validation'


class _ReplayCoverage(Exception):
    """A declaration failed. Discard the optimistic generator and collect all gaps."""


class CoverageGenerator(Generator):
    optimistic = False
    validated = None

    def _coverage_check(self):
        return self.validated if self.validated is not None else super()._coverage_check()


    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.outcomes = {}
        self.gaps = []

    def attempt(self, document, key, fn):
        if self.optimistic:
            try:
                result = fn()
            except SC2Error as exc:
                raise _ReplayCoverage(str(document.path), key, exc.as_dict()) from exc
            self.outcomes.setdefault((str(document.path), key), 'generated')
            return result
        protected = {'target', 'bindings', 'outcomes', 'gaps'}
        snapshot = {k: _containers(v) for k, v in vars(self).items() if k not in protected}
        used = len(self.mapping().used)
        identity = (str(document.path), key)
        try:
            result = fn()
            self.outcomes.setdefault(identity, 'generated')
            return result
        except SC2Error as exc:
            for name in set(vars(self)) - protected:
                if name not in snapshot:
                    delattr(self, name)
            vars(self).update(snapshot)
            del self.mapping().used[used:]
            self.outcomes[identity] = 'failed'
            error = exc.as_dict()
            gap = {'path': str(document.path), 'node': list(key),
                   'component': str(document.component), 'category': _category(error),
                   'diagnosis_category': classify_error(error),
                   'input_fingerprint': fingerprint(self.target.inputs),
                   'dependency_route': self.target.routes.get(str(document.component).casefold(), []),
                   'call_path': reference_path(self.target, document, key, error),
                   'error': error}
            if gap not in self.gaps:
                self.gaps.append(gap)
            return _SKIPPED


def resident(path, context, session, *, compact_output=False):
    from .trigger_pipeline import controlled_files, target_for
    from .trigger_node_index import disk_key, load, save, materialize
    capability = capability_fingerprint()
    disk = disk_key(path, capability)
    nodes = target = None
    if (session.snapshot and session.assembly) or disk:
        target = target_for(path, generation_context=context, _inventory_only=True)
        key = session.identity(target, capability, fingerprint(target.inputs))
        if not target.problems:
            controlled = controlled_files(target, skip_generated=True)
            if (key == session.key and session.snapshot and not compact_output
                    and not materialize(session.snapshot[4])):
                session.key = session.snapshot = session.assembly = None
            if (key == session.key and session.snapshot and session.assembly
                    and list(controlled[1].items()) == session.snapshot[0]):
                result = analyze(target, True, session=session, _inventory=controlled)
                # A memory-only generation can be followed by an explicit
                # --incremental request without any intervening XML edit.
                previous = session.fragments
                if (disk and previous and previous.packed and not previous.published
                        and result['complete'] and not session.snapshot[3]['resource_inputs']):
                    import marshal
                    import zlib
                    from .trigger_node_index import pack_fragments
                    previous.portable = pack_fragments(marshal.loads(zlib.decompress(previous.packed)))
                    save(disk, session)
                    previous.portable = b''
                    previous.published = True
                    session.stats['xml_index'] = 'promoted'
                return result
            hit = load(disk, key, controlled[1], compact=compact_output)
            if hit and hit[0] == 'exact':
                details, assembly, session.functions = hit[1]
                # Only supply assembly on the exact inventory path. Verify all
                # physical inputs again and run the normal compiler checks.
                session.key, session.assembly = key, assembly
                session.fragments = None
                session.snapshot = (list(controlled[1].items()), None, None,
                                    {'resource_inputs': {}}, details)
                result = analyze(target, True, session=session, _inventory=controlled)
                session.stats['xml_index'] = 'restored'
                session.stats['mappings_deferred'] = compact_output
                return result
            if hit:
                nodes = hit[1]
    from .trigger_projection import reader
    documents = {}
    if session.fragments:
        documents = {p: reader(d.sha256, d.index, d.image)
                     for p, d in session.fragments.docs.items() if getattr(d, 'image', None)}
    elif nodes:
        documents = {p: reader(*entry) for p, entry in nodes[1].items() if entry[2]}
    if target is not None and not target.problems:
        target.load_registered(documents)
    else:
        target = target_for(path, generation_context=context, _documents=documents)
    result = analyze(target, True, session=session, _nodes=nodes, _compact_xml=True, _persist=bool(disk))
    session.stats.setdefault('xml_local', sum(hasattr(d, '_local_change') for d in target.documents))
    if session.fragments and result['complete'] and session.stats.get('gui_generation') == 'fresh':
        if disk:
            save(disk, session)
            session.stats['disk_fragments'] = session.fragments.disk_reuse
            session.fragments.portable = b''
            session.fragments.published = True
            session.stats['xml_index'] = 'nodes' if nodes else 'built'
        # Detach references to large parser string arenas. Only our own
        # in-process bytes are used, never any disk or client payload.
        import marshal
        session.snapshot, session.assembly, result = marshal.loads(
            marshal.dumps((session.snapshot, session.assembly, result)))
    session.documents = {}
    return result


def analyze(target, check_static=False, *, session=None, _inventory=None, _nodes=None, _compact_xml=False, _persist=False):
    from .trigger_pipeline import generation_context, verify_generation_inputs, assemble_generated, compiler_libraries
    from sc2_triggers import check
    from .trigger_projection import features

    report = {'schema': 2, 'scope': 'active_dependency_closure',
              'generation_context': getattr(target, 'generation_context', {}),
              'context_fingerprint': getattr(target, 'context_fingerprint', None),
              'capability_fingerprint': capability_fingerprint(), 'input_fingerprint': fingerprint(target.inputs),
              'diagnostics': [],
              'complete': False, 'inputs': target.inputs, 'counts': {'generated': 0, 'failed': 0},
              'gaps': [], 'validation': {'static': 'not_run', 'editor': 'not_run', 'runtime': 'not_run'},
              'limits': ['Declaration coverage reports the first failure within each declaration; it is not semantic acceptance.']}
    original_inputs = dict(target.inputs)
    if target.problems:
        from sc2_dependencies import dependency_problems
        dependency_errors = set(dependency_problems(target.graph))
        report['input_errors'] = target.problems
        graph = target.graph
        report['dependency_diagnostics'] = {k: graph.get(k, []) for k in ('errors','missing','official_problems')}
        report['dependency_diagnostics']['external'] = [e for e in graph.get('edges', []) if e.get('kind') == 'external']
        report['diagnostics'] = [{'category': 'dependency_incomplete' if p in dependency_errors else
                                 'binding_evidence_missing' if p.startswith('Ambiguous definition') else 'project_source_error',
                                 'error': p} for p in target.problems]
        return report
    key = session.begin(target, report) if session and check_static else None
    previous = session.snapshot if key and key == session.key else None
    if _inventory and not previous:
        raise SC2Error('galaxy_build_stale', 'coverage evidence changed while loading')
    controlled = _inventory
    fragments = None
    if key and not _inventory:
        from .trigger_pipeline import controlled_files
        from .trigger_fragments import Fragments
        controlled = controlled_files(target, skip_generated=True)
        fragments = Fragments(target, controlled[1], report['capability_fingerprint'], session.fragments, _nodes)
    if previous:
        target.refresh()
        validation = {'errors': target.problems}
        session.stats['gui_check'] = 'reused'
        if _inventory:
            session.stats['documents_reused'] = len(target.registered)
    elif fragments:
        validation, session.stats['gui_check'] = fragments.check(target, check)
        session.stats['references'] = dict(**fragments.call_stats, neutral=len(fragments.neutral),
                                            changed=len(fragments.changed) if fragments.changed is not None else None)
    else:
        validation = check(target, node_limit=0)
    if validation['errors']:
        report['input_errors'] = validation['errors']
        report['diagnostics'] = [{'category': 'project_source_error', 'error': e} for e in validation['errors']]
        return report
    try:
        # Galaxy constants and include precedence can affect GUI emission even
        # when the callable signatures are identical. Compare every script.
        if controlled:
            files, sources = controlled
        if previous and list(sources.items()) == previous[0]:
            _, headers, initializers, generated, details = previous
            session.stats['gui_generation'] = 'reused'
        else:
            files, sources, external, headers, initializers, bindings = generation_context(
                target, _controlled=controlled)
            generator = CoverageGenerator(target, external, bindings)
            generator.validated = validation
            if key:
                generator.fragments = fragments
                session.stats['triggers'] = generator.fragments.stats
                session.stats['definitions'] = generator.fragments.definitions
            # Successful declarations never need rollback. Only a failed attempt
            # requires the original per-declaration snapshots and gap collector.
            generator.optimistic = True
            used = len(bindings.used)
            try:
                generated = generator.generate()
            except _ReplayCoverage as failure:
                del bindings.used[used:]
                generator = CoverageGenerator(target, external, bindings)
                generator.validated = validation
                generated = generator.generate()
                path, failed_key, error = failure.args
                if not any(g['path'] == path and g['node'] == list(failed_key) and g['error'] == error
                           for g in generator.gaps):
                    raise SC2Error('trigger_inputs_changed', 'Declaration failure changed during coverage replay')
            counts = Counter(generator.outcomes.values())
            details = dict(complete=not generator.gaps, gaps=generator.gaps,
                          counts={'generated': counts['generated'], 'failed': counts['failed']},
                          external_libraries=sorted(external),
                          definition_inventory=definition_inventory(target),
                          unresolved_native_definitions=bindings.unresolved,
                          used_mappings=generator.mapping().used,
                          features=dict(Counter(tag for d in target.documents for tag in features(d))))
    except SC2Error as exc:
        report['input_errors'] = [exc.as_dict()]
        report['diagnostics'] = [{'category': classify_error(exc.as_dict()), 'error': exc.as_dict()}]
        return report
    report.update(details, scripts=sources)
    report['diagnostics'] = [{'category': g['diagnosis_category'], 'error': g['error']} for g in report["gaps"]]
    if check_static and report['complete']:
        from .sc2_compiler import check_files
        try:
            # Assembly adds offsets in place. Preserve relative locations for subsequent hits.
            if _inventory:
                source, evidence, assembled = session.assembly
                files.update(assembled)
            else:
                source = dict(generated, source_map=[dict(row) for row in generated['source_map']])
                evidence = assemble_generated(target, source, files, headers, initializers)
                assembled = {k: files[k] for k in ('agentgenerated.galaxy', 'agent_native_supplement.galaxy')
                             if k in files}

            def compile_source():
                return check_files(files, 'agentgenerated.galaxy', source['source_map'],
                                   declarations=['agent_native_supplement.galaxy'] if evidence else [],
                                   context=(report['context_fingerprint'], report['generation_context'],
                                            compiler_libraries(target.path, sources, target.graph)))

            if key and _compact_xml and session.stats['gui_generation'] == 'fresh' and not generated['resource_inputs']:
                # The isolated compiler consumes assembled strings. Build the
                # independent declaration index while its child process runs.
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pending = pool.submit(compile_source)
                    session.stats['functions'] = session.functions.update(files)
                    fragments = generator.fragments
                    fragments.release_xml(persist=_persist)
                    # The resident owns this one-use target. Only the verified
                    # inventory and graph are needed for the final recheck.
                    session.stats['xml_local'] = sum(hasattr(d, '_local_change') for d in target.documents)
                    target.providers.clear()
                    target.documents.clear()
                    session.documents = {}
                    del generator, bindings
                    fragments.finish()
                    if _persist:
                        from .trigger_node_index import prepare
                        fragments.sections = prepare(fragments, details, source, evidence, assembled, session.functions)
                    import gc
                    if not gc.isenabled():
                        gc.collect()
                    checked = pending.result()
            else:
                if key:
                    session.stats['functions'] = session.functions.update(files)
                checked = compile_source()
            report['validation']['static'] = checked['status']
            report['validation']['galaxy'] = checked['validation']
            report['diagnostics'].extend({'category': 'project_source_error', 'error': d}
                                         for d in checked['diagnostics'] if d['severity'] == 'error')
            report['complete'] = checked['status'] == 'static validation passed'
        except SC2Error as exc:
            report['validation']['static'] = 'failed'
            report['complete'] = False
            report['diagnostics'].append({'category': classify_error(exc.as_dict()), 'error': exc.as_dict()})
    verify_generation_inputs(target, original_inputs, sources, generated['resource_inputs'])
    if report['capability_fingerprint'] != capability_fingerprint():
        raise SC2Error('galaxy_build_stale', 'generator capability changed during coverage; retry')
    if key and report['complete'] and not generated['resource_inputs']:
        if session.stats['gui_generation'] == 'fresh':
            session.fragments = fragments if _compact_xml else generator.fragments.finish()
        session.assembly = source, evidence, assembled
        session.key, session.snapshot = key, (list(sources.items()), headers, initializers, generated, details)
    return report


def compact(report):
    """Keep all diagnostics and validation evidence. Only omit bulk inventories."""
    omitted = ('inputs', 'scripts', 'used_mappings')
    return {**{k: v for k, v in report.items() if k not in omitted},
            'omitted_counts': {k: len(report[k]) for k in omitted if k in report}}
