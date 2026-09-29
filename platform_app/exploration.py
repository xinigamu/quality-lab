"""Small, deterministic graph exploration strategies; extend ALGORITHMS with factories."""
import hashlib
import json
import random
import re
import xml.etree.ElementTree as ET
from collections import deque


def state_hash(xml):
    root = ET.fromstring(xml)
    def normalize(node):
        attrs = {k: re.sub(r'\b\d{2,}\b', '#', re.sub(r'\s+', ' ', v)).strip()
                 for k,v in node.attrib.items() if k in ('class','resource-id','text','content-desc','clickable','enabled','scrollable','password')}
        return [attrs, [normalize(c) for c in node if c.get('visible-to-user', 'true') != 'false']]
    return hashlib.sha256(json.dumps(normalize(root), sort_keys=True).encode()).hexdigest()


def candidates(xml, package, forbidden):
    actions, seen = [], set()
    for node in ET.fromstring(xml).iter('node'):
        if node.get('package') != package or node.get('clickable') != 'true' or node.get('enabled', 'true') != 'true':
            continue
        if node.get('visible-to-user', 'true') == 'false' or node.get('password') == 'true':
            continue
        text = ' '.join(node.get(k, '') for k in ('text','content-desc','resource-id'))
        if any(v.casefold() in text.casefold() for v in forbidden if v):
            continue
        selector = {}
        for xml_key, key in [('resource-id','resource_id'),('text','text'),('content-desc','description')]:
            if node.get(xml_key):
                selector[key] = node.get(xml_key)
                break
        if selector:
            action = {'action':'click', 'selector':selector, 'value':'', 'timeout':3}
            key = json.dumps(action, sort_keys=True)
            if key not in seen:
                seen.add(key)
                actions.append(action)
    return actions


class GraphExplorer:
    def __init__(self, seed=42, mode='dfs'):
        self.rng, self.mode = random.Random(seed), mode
        self.pending, self.edges, self.order = {}, {}, []

    def observe(self, previous, action, current):
        if previous and action:
            self.edges.setdefault(previous, []).append((current, action))

    def choose(self, state, actions):
        if self.mode == 'random':
            return self.rng.choice(actions + [{'action':'back'}])
        if state not in self.pending:
            self.pending[state] = list(actions)
            self.order.append(state)
        if self.mode == 'dfs' and self.pending[state]:
            return self.pending[state].pop()
        # Route only along observed edges. BFS prioritizes the earliest discovered frontier;
        # DFS revisits the newest reachable frontier. Unknown paths use Android back.
        routes, queue = {state:[]}, deque([state])
        while queue:
            src = queue.popleft()
            for dst, action in self.edges.get(src, []):
                if dst not in routes:
                    routes[dst] = routes[src] + [action]
                    queue.append(dst)
        ordered = self.order if self.mode == 'bfs' else reversed(self.order)
        for target in ordered:
            if self.pending[target] and target in routes:
                if routes[target]:
                    return routes[target][0]
                return self.pending[target].pop(0)
        return {'action':'back'}


ALGORITHMS = {name: (lambda seed, mode=name: GraphExplorer(seed, mode)) for name in ('random','dfs','bfs')}
