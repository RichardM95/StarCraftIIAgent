"""Correlate bank observations with explicit Actor Print receipts from isolated maps."""
import math
import re
import xml.etree.ElementTree as ET


def actor_markers(log, prefix):
    """Read only USER Print lines in one probe's Alerts delta, retaining actor identity."""
    if not re.fullmatch(r'[A-Za-z0-9]{6,48}_',prefix):
        raise ValueError('Invalid capture prefix')
    pattern=re.compile(
        r'USER\s+(\d+)\s+(\d+\.\d+)\s+\d+\.\d+\s+'
        r'\[\s*([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s*\]\s+(CActor\w*)\[([^\]]+)\]\s+'
        +re.escape(prefix)+r'([A-Za-z0-9_]+)')
    out=[]
    for line in log.splitlines():
        match=pattern.fullmatch(line.strip())
        if match:
            tick,time,index,generation,kind,actor,key=match.groups()
            out.append(dict(frame=int(tick),time=float(time),instance=index+':'+generation,
                            kind=kind,actor=actor,marker=key))
    return out


def pair_markers(events, routes):
    """Pair same-frame receiver markers in log order. Never count one outcome twice."""
    pending={}
    rows=[]
    for event in events:
        key=event['marker']
        identity=(event['frame'],event['kind'],event['actor'],event['instance'])
        if key in routes:
            row=dict(target=event,outcome=None)
            rows.append(row)
            pending.setdefault((*identity,routes[key]),[]).append(row)
        else:
            matches=pending.pop((*identity,key),[])
            if len(matches)==1:
                matches[0]['outcome']=event
            elif matches:
                for row in matches:
                    row['shared_outcome']=event
    return rows


def read_capture(data):
    if len(data)>2**20 or b'<!' in data or b'\x00' in data:
        raise ValueError('Invalid observation bank')
    root=ET.fromstring(data.decode('utf-8-sig'))
    if root.tag!='Bank':
        raise ValueError('Expected SC2Bank')
    sections={}
    for section in root:
        name=section.get('name')
        if section.tag!='Section' or not name or name in sections:
            raise ValueError('Invalid observation section')
        row=sections[name]={}
        for key in section:
            field=key.get('name')
            if key.tag!='Key' or not field or field in row or len(key)!=1 or key[0].tag!='Value' or len(key[0].attrib)!=1:
                raise ValueError('Invalid observation key')
            row[field]=next(iter(key[0].attrib.values()))
    if sections.get('Run',{}).get('State')!='done':
        raise ValueError('Incomplete observation bank')
    return sections


def field_receipts(bank_data, log, bank_name, rules):
    """Match SG22 control and rule Print taps. These prove Terms, not Send results."""
    if not re.fullmatch(r'SG71[0-9a-f]{15}', bank_name):
        raise ValueError('Invalid field bank name')
    bank = read_capture(bank_data)
    events = actor_markers(log, 'SG22' + bank_name[-6:] + '_')
    run = bank['Run']
    # ActorScopeRefGet can return a handle even for a deliberately absent name.
    # Only the receiver's Print is a positive control.
    if (not any(e['marker'] == 'Control' and e['actor'] == run.get('Type') for e in events)
            or any(e['marker'] == 'Negative' for e in events)):
        raise ValueError('Failed field controls')
    hits = {number: [] for number in rules}
    for event in events:
        match = re.fullmatch(r'R([1-9][0-9]*)', event['marker'])
        if not match:
            continue
        number = int(match[1])
        if number in rules:
            if event['actor'] != rules[number]:
                raise ValueError('Unexpected rule actor')
            hits[number].append(event)
    return hits


def marker_sequences(events, markers):
    """Match ordered taps on the same Actor in the same frame, without reusing a hit."""
    if len(markers) < 2 or len(set(markers)) != len(markers):
        raise ValueError('Expected distinct lifecycle markers')
    pending = {}
    completed = []
    for event in events:
        identity = tuple(event[key] for key in ('frame','kind','actor','instance'))
        marker = event['marker']
        if marker == markers[0]:
            pending[identity] = [event]
        elif identity in pending and marker in markers:
            sequence = pending[identity]
            if marker != markers[len(sequence)]:
                del pending[identity]
                continue
            sequence.append(event)
            if len(sequence) == len(markers):
                completed.append(pending.pop(identity))
    return completed


def concurrent_grabs(events, prefix, expected):
    """Check receiver -> MyTentacle -> assignment in synchronous Print order.

    A shared global can deliver many signals to the first receiver. Count only
    distinct born instances and require a return trip through the stored link.
    """
    if not prefix or type(expected) is not int or expected <= 0:
        raise ValueError('Expected a positive launch count and actor prefix')
    sources, targets, used, paired = set(), set(), set(), set()
    links, errors = [], []
    pending = None
    for event in events:
        marker = event['marker']
        actor = event['actor']
        frame = event['frame']
        uid = event['instance']
        if marker == 'Born'+actor and actor in (prefix+'Tentacle', prefix+'AirUnit', prefix+'GroundUnit'):
            births = sources if actor == prefix+'Tentacle' else targets
            if uid in births:
                errors.append(('duplicate_birth', frame, uid))
            births.add(uid)
        elif marker in ('PairedGroundUnit', 'PairedAirUnit'):
            kind = marker[6:]
            if pending:
                errors.append(('incomplete_pair', pending[0], pending[1]))
            pending = None
            if actor != prefix+kind or uid not in targets or uid in paired:
                errors.append(('invalid_receiver', frame, uid))
            else:
                pending = (frame, uid, kind, None)
        elif marker in ('BackGroundUnit','BackAirUnit'):
            if (not pending or pending[0] != frame or pending[3] is not None
                    or marker != 'Back'+pending[2] or actor != prefix+'Tentacle'
                    or uid not in sources or uid in used):
                errors.append(('invalid_return', frame, uid))
                pending = None
            else:
                pending = (*pending[:3], uid)
        elif marker == 'Assigned':
            if not pending or pending[0] != frame or pending[3] != uid or actor != prefix+'Tentacle':
                errors.append(('unconfirmed_assignment', frame, uid))
            else:
                paired.add(pending[1])
                used.add(uid)
                links.append(dict(frame=frame, source=uid, receiver=pending[1], kind=pending[2]))
            pending = None
    if pending:
        errors.append(('incomplete_pair', pending[0], pending[1]))
    return dict(passed=not errors and len(links)==len(sources)==len(targets)==expected,
                expected=expected, sources=len(sources), receivers=len(targets),
                links=links, errors=errors, unmatched_sources=sorted(sources-used),
                unmatched_receivers=sorted(targets-paired))


def observations(bank,section):
    """Keep scene data separate from callbacks. Reject untagged and reciprocal attacks."""
    row=bank[section]
    target=bank.get(section+'Target',{})
    events=[]
    if not int(row.get('Tag',0)):
        return events
    for key,entry in bank.items():
        if re.fullmatch(r'Fire\d+',key):
            if (entry.get('Tag')!=row['Tag'] or not int(target.get('Tag',0))
                    or entry.get('Target')!=target['Tag'] or not entry.get('Weapon')):
                continue
            x,y,z,tx,ty,tz=(float(entry[k]) for k in ('X','Y','Height','TX','TY','TH'))
            if not all(map(math.isfinite,(x,y,z,tx,ty,tz))):
                raise ValueError('Non-finite observation')
            distance=math.hypot(tx-x,ty-y)
            events.append(dict(section=key,weapon=entry['Weapon'],distance=distance,
                               elevation=math.degrees(math.atan2(tz-z,distance))))
        elif re.fullmatch(r'Effect\d+',key) and row.get('Effect') and entry.get('Effect')==row['Effect']:
            if float(entry['Time'])<float(row['Time']):
                continue
            if entry.get('Impact') and entry['Impact']!=target.get('Tag'):
                continue
            events.append(dict(section=key,effect=entry['Effect'],impact_verified=bool(entry.get('Impact'))))
    return events
