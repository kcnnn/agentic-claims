"""Plan local checks and route evidence to human reviewers. No model permissions."""
from . import crosscheck, engine, evidence, semantic, scope


def screen(claim, a, b):
    findings = claim['result']['findings']
    fresh = engine.run(a, b, *claim['files'], scans=claim.get('documents'),mappings=claim.get('mappings'))
    cross = crosscheck.check(fresh, a, b)
    reviews = {f['id']: evidence.compare(f, fresh, cross) for f in findings}
    try:
        pairs = len(semantic.candidates(findings))
    except ValueError:
        pairs = None
    sections = len(scope.sections(findings))
    return reviews, dict(pairs=pairs, sections=sections)


def route(claim):
    queue = {}
    def add(fid, reason):
        queue.setdefault(fid, []).append(reason)

    for f in claim['result']['findings']:
        fid = f['id']
        status = claim.get('evidence_reviews', {}).get(fid, {}).get('status')
        if f['review_required'] or status != 'corroborated':
            add(fid, status or 'Evidence check needed')
        if (f['decision'] or {}).get('decision') == 'needs_review':
            add(fid, 'Escalated by reviewer')
    for match in claim.get('semantic', {}).get('matches', []):
        for fid in match['ids']:
            add(fid, 'Possible equivalent work')
    for check in claim.get('scope_review', {}).get('checks', []):
        for fid in check['evidence']:
            add(fid, 'Possible scope gap')
    for name, job in claim['supervisor']['jobs'].items():
        if job['status'] == 'failed':
            for fid in job['findings']:
                add(fid, name + ' failed — check manually')
    flow = claim['supervisor']
    if flow.get('screening', {}).get('pairs',0) is None:
        for f in claim['result']['findings']:
            if f['method']=='unmatched':
                add(f['id'], 'Pair limit exceeded. Compare manually.')
    acknowledged = flow.get('acknowledged', {})
    flow['queue'] = queue
    flow['recheck'] = [
        f['id'] for f in claim['result']['findings'] if f['decision']
        and set(queue.get(f['id'], [])) - set(acknowledged.get(f['id'], []))
    ]


def plan(claim):
    screen = claim['supervisor']['screening']
    findings = claim['result']['findings']
    if screen['pairs'] and 'semantic' not in claim:
        yield 'matching', [f['id'] for f in findings if f['method']=='unmatched']
    if screen['sections'] and 'scope_review' not in claim:
        yield 'scope', [f['id'] for f in findings]
    for f in findings:
        if f['kinds'] and f['id'] not in claim.get('explanations', {}):
            yield 'explain '+f['id'], [f['id']]
