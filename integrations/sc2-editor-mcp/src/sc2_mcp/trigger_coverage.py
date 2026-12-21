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
    if code == 'galaxy_frontend_unavailable':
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


class CoverageGenerator(Generator):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.outcomes = {}
        self.gaps = []

    def attempt(self, document, key, fn):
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


def analyze(target, check_static=False):
    from .trigger_pipeline import generation_context, verify_generation_inputs, assemble_generated, compiler_libraries
    from sc2_triggers import check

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
    validation = check(target)
    if validation['errors']:
        report['input_errors'] = validation['errors']
        report['diagnostics'] = [{'category': 'project_source_error', 'error': e} for e in validation['errors']]
        return report
    try:
        files, sources, external, headers, initializers, bindings = generation_context(target)
        generator = CoverageGenerator(target, external, bindings)
        generated = generator.generate()
    except SC2Error as exc:
        report['input_errors'] = [exc.as_dict()]
        report['diagnostics'] = [{'category': classify_error(exc.as_dict()), 'error': exc.as_dict()}]
        return report
    counts = Counter(generator.outcomes.values())
    report.update(complete=not generator.gaps, gaps=generator.gaps,
                  counts={'generated': counts['generated'], 'failed': counts['failed']},
                  scripts=sources, external_libraries=sorted(external),
                  definition_inventory=definition_inventory(target),
                  unresolved_native_definitions=bindings.unresolved,
                  used_mappings=generator.mapping().used,
                  features=dict(Counter(child.tag for d in target.documents
                                        for e in d.elements.values() for child in e)))
    report['diagnostics'] = [{'category': g['diagnosis_category'], 'error': g['error']} for g in generator.gaps]
    if check_static and report['complete']:
        from .galaxy_validation import check_files
        try:
            evidence = assemble_generated(target, generated, files, headers, initializers)
            checked = check_files(files, 'agentgenerated.galaxy', generated['source_map'],
                                  declarations=['agent_native_supplement.galaxy'] if evidence else [],
                                  context=(report['context_fingerprint'], report['generation_context'],
                                           compiler_libraries(target.path, sources, target.graph)))
            report['validation']['static'] = checked['status']
            report['validation']['galaxy'] = checked['validation']
            report['diagnostics'].extend({'category': 'project_source_error', 'error': d}
                                         for d in checked['diagnostics'] if d['severity'] == 'error')
            report['complete'] = checked['status'] == 'static validation passed'
        except SC2Error as exc:
            report['validation']['static'] = 'failed'
            report['complete'] = False
            report['diagnostics'].append({'category': classify_error(exc.as_dict()), 'error': exc.as_dict()})
    verify_generation_inputs(target, original_inputs, sources, generator.resource_inputs)
    if report['capability_fingerprint'] != capability_fingerprint():
        raise SC2Error('galaxy_build_stale', 'generator capability changed during coverage; retry')
    return report
