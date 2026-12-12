"""Read retained evidence after complete CLI runs; never execute agent internals."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import zlib


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def inspect(root):
    terminal = json.loads((root / 'terminal.json').read_text())
    summary = json.loads((root / 'summary.json').read_text())
    require(terminal == json.loads((root / 'resumed.json').read_text()), 'recovery changed terminal result')
    requests = json.loads((root / 'provider-requests.json').read_text())
    require(len(requests) == summary['provider_calls'], 'call accounting differs')
    for private in ('PRIVATE_CANARY_6f13b9', 'AGENT_PRIVATE_CANARY_5d722', 'COMPACT_PRIVATE_DETAIL_768b4'):
        require(private not in json.dumps(requests), 'private material reached provider')
    database = root / 'run/stage10/agent-executions/executions.sqlite3'
    with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as db:
        rows = db.execute('select state,result,result_sha256 from invocations').fetchall()
        require(len(rows) == 1, 'expected one retained invocation')
        status, raw, sha = rows[0]
        require(status == 'TERMINAL' and hashlib.sha256(raw).hexdigest() == sha, 'terminal integrity')
        result = json.loads(raw)
        for artifact_sha, payload in db.execute('select sha256,payload from artifacts'):
            require(hashlib.sha256(payload).hexdigest() == artifact_sha, 'retained artifact integrity')
    agent = result['diagnostics'].get('syn_agent')
    durations = []
    if agent:
        require(agent['model_sha256'] == hashlib.sha256((root / 'admitted-agent/model.json').read_bytes()).hexdigest(), 'admitted state differs')
        retained_transitions = [(t['durable'], t) for t in agent['transitions']]
        if agent.get('failed_transition') is not None:
            retained_transitions.append((agent['failed_transition'], None))
        for retained, transition in retained_transitions:
            encoded = retained['payload']
            raw = zlib.decompress(base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4)))
            require(len(raw) == retained['byte_length'] and hashlib.sha256(raw).hexdigest() == retained['sha256'], 'durable bytes differ')
            durable = json.loads(raw)
            expected_status = 'COMPLETED' if transition is not None else 'ERROR'
            require(durable['status'] == expected_status and durable['memory'] is None, 'durable state or system memory binding')
            require(durable['source']['content'] == (root / 'admitted-agent/agent.syn').read_text(), 'executed program differs')
            require(durable['source']['hash'] == retained['source_hash'], 'source binding differs')
            initial = durable['initial_bindings']['value']['agent_input']
            require(initial['namespace'] == agent['namespace'], 'durable namespace differs')
            if transition is not None:
                require(initial['event']['step'] == transition['step'], 'durable step differs')
                require(initial['event']['kind'] == transition['kind'], 'durable event kind differs')
                durations.append(retained['elapsed_seconds'])
            else:
                require(result['status'] == 'ERROR', 'failed durable transition was presented as success')
        if result['status'] == 'COMPLETED':
            local = agent.get('execution_mode') == 'LOCAL'
            require(agent['transitions'] and agent['transitions'][0]['kind'] == 'BEGIN', 'initial transition was not retained')
            expected_transitions = (2 if agent['transitions'][0]['action'] == 'RETAIN_LOCAL' else 1) if local else len(requests) + 1
            require(len(agent['transitions']) == expected_transitions, 'a successful transition was not retained')
            if local:
                require(not requests and result['usage']['total_tokens'] == 0, 'local agent called a provider')
            if agent['selected'] is not None:
                encoded = result['outputs'][0]['payload']['base64url']
                candidate = json.loads(base64.urlsafe_b64decode(encoded + '=' * (-len(encoded) % 4)))
                if local:
                    proposal = candidate['diagnostics']['syn_proposal']
                    require(proposal == {'diff_text': candidate['diff_text'], 'touched_files': candidate['touched_files']}, 'local output differs from retained decision')
                    raw = json.dumps(proposal, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
                else:
                    proposal = candidate['diagnostics']['local_edit_proposal']
                    require(proposal in json.loads((root / 'supplied-replies.json').read_text()), 'agent rewrote the model proposal')
                    raw = proposal.encode()
                require(hashlib.sha256(raw).hexdigest() == agent['selected']['proposal_sha256'], 'selected proposal binding differs')
    outcome = terminal['result']['structured_outcome']['payload']['attempt_outcomes'][0]['outcome']['payload']
    c1 = outcome['verification']['payload']['c1']
    compact = {**summary, 'agent_status': result['status'], 'failure': result['diagnostics'].get('failure_code'),
               'c1_status': c1['c1_status'], 'oracle_resolved': c1['oracle_resolved'],
               'syn_seconds': durations, 'source_sha256': hashlib.sha256((root / 'admitted-agent/agent.syn').read_bytes()).hexdigest()}
    return compact, agent


def verify(root, expectation):
    compact, agent = inspect(root)
    expected = expectation.get('outcome')
    if expected is not None:
        require(compact['outcome'] == expected, 'unexpected terminal outcome: ' + compact['outcome'])
    if 'calls' in expectation:
        require(compact['provider_calls'] == expectation['calls'], 'unexpected model call count')
    if 'agent_status' in expectation:
        require(compact['agent_status'] == expectation['agent_status'], 'unexpected agent status')
    if 'c1' in expectation:
        require(compact['c1_status'] == expectation['c1'], 'unexpected C1 verdict')
    if 'recalls' in expectation:
        observed = [(r['status'], [v['value'] for v in r['records']]) for r in agent['transitions'][0]['recalls']]
        require(observed == [(v[0],v[1]) for v in expectation['recalls']], 'recall contract differs: ' + str(observed))
    memo = agent['memory'] if agent else None
    if 'weights' in expectation:
        require(memo['weights'] == expectation['weights'], 'learned weights differ')
    if 'samples' in expectation:
        require(len(memo['samples']) == expectation['samples'], 'learning evidence count differs')
    if 'labels' in expectation:
        require([s['label'] for s in memo['samples']] == expectation['labels'], 'verified learning labels differ')
    if 'facts' in expectation:
        require(len(memo['facts']) == expectation['facts'], 'active fact count differs')
    if 'episodes' in expectation:
        require(len(memo['episodes']) == expectation['episodes'], 'working episode count differs')
    if 'forgotten' in expectation:
        for key in expectation['forgotten']:
            require(key in memo['forgotten'], 'forget marker absent')
            require(not any(x['key'] == key for x in memo['facts']), 'forgotten fact active')
            require(not any(x['task'] == key for x in memo['episodes'] + memo['samples']), 'forgotten experience active')
            require(not any(x['key'] == key for x in memo.get('traces',[])), 'erased reminder active')
    if 'traces' in expectation:
        require(len(memo['traces']) == expectation['traces'], 'effect trace count differs')
    if 'trace_flags' in expectation:
        actual = [[t['verified_success'],t['verified_failure'],t['unverified']] for t in memo['traces']]
        require(actual == expectation['trace_flags'], 'effect flags differ')
    if 'active_absent' in expectation:
        for value in expectation['active_absent']:
            require(value not in json.dumps(memo,ensure_ascii=False), 'compacted detail remains active')
    if 'reminder_count' in expectation:
        count = sum(len(r.get('reminders',[])) for r in agent['transitions'][0]['recalls'])
        require(count == expectation['reminder_count'], 'recall reminder count differs')
    if expectation.get('trace_contract'):
        for trace in memo['traces']:
            require(set(trace) == {'schema','key','verified_success','verified_failure','unverified','hint','tick','details_retained','execution_authority'}, 'trace exposes unexpected structure')
            require(trace['execution_authority'] is False and trace['details_retained'] is False, 'trace claims authority or retained detail')
    if 'selected_score' in expectation:
        require(agent['selected']['score'] == expectation['selected_score'], 'decision score differs')
    compact['checks_passed'] = True
    (root / 'verified.json').write_text(json.dumps(compact, indent=2))
    return compact


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--expect', type=Path)
    args = parser.parse_args()
    result = verify(args.root, json.loads(args.expect.read_text()) if args.expect else {})
    print(json.dumps(result))


if __name__ == '__main__':
    main()
