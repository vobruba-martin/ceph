#!/usr/bin/env python3
"""Serve a production build of the Ceph Dashboard with a mocked API.

TEMPORARY - do not merge. Used to measure the OSD list without a cluster,
see ../README.md.

Usage: mock_api.py <dist dir, e.g. frontend/dist/browser> <port> [OSD count]

The OSDs are generated from the unit test fixture of the OSD list. There is
no login: api/auth/check answers with a logged-in user, so the dashboard skips
the login form.
"""
import copy, json, os, random, sys, urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

DIST, PORT = sys.argv[1], int(sys.argv[2])
COUNT = int(sys.argv[3]) if len(sys.argv) > 3 else 444
HERE = os.path.dirname(os.path.abspath(__file__))
TiB = 1024 ** 4
SCOPES = ['hosts', 'config-opt', 'pool', 'osd', 'monitor', 'rbd-image', 'iscsi', 'nvme-of',
          'rbd-mirroring', 'rgw', 'cephfs', 'cephfs-mirror', 'manager', 'log', 'user',
          'grafana', 'prometheus', 'nfs-ganesha', 'smb']
PERMISSIONS = {s: ['read', 'create', 'update', 'delete'] for s in SCOPES}

def make_osds(n):
    fixture = os.path.join(HERE, '../../ceph/cluster/osd/osd-list/fixtures/osd_list_response.json')
    with open(fixture) as f:
        base = json.load(f)
    rnd = random.Random(42)
    osds = []
    for i in range(n):
        o = copy.deepcopy(base[i % len(base)])
        host = 'ceph-node-%02d' % (i // 37)
        o['id'] = o['osd'] = i
        o['uuid'] = '00000000-0000-4000-8000-%012d' % i
        o['host'] = dict(o.get('host') or {}, name=host, id=-(i // 37) - 2)
        if isinstance(o.get('tree'), dict):
            o['tree'] = dict(o['tree'], id=i, name='osd.%d' % i)
        # usage 5-99 %, a few above the nearfull (85 %) and full (95 %) ratios
        ratio = rnd.choice([rnd.uniform(0.05, 0.8)] * 8 + [rnd.uniform(0.85, 0.95), rnd.uniform(0.95, 0.99)])
        st = o['stats']
        st['stat_bytes'] = 4 * TiB
        st['stat_bytes_used'] = int(4 * TiB * ratio)
        st['numpg'] = rnd.randint(80, 250)
        for k in ('op_w', 'op_r', 'op_in_bytes', 'op_out_bytes'):
            st[k] = round(rnd.uniform(0, 5e6 if 'bytes' in k else 300), 1)
        hist = o.get('stats_history') or {}
        for k, points in hist.items():
            hist[k] = [[p[0], round(rnd.uniform(0, 5e6 if 'bytes' in k else 300), 1)] for p in points]
        osds.append(o)
    return osds

OSDS = make_osds(COUNT)
UNKNOWN = set()

def summary():
    return {'health_status': 'HEALTH_OK', 'mgr_id': 'x', 'mgr_host': 'http://127.0.0.1:%d/' % PORT,
            'have_mon_connection': True, 'executing_tasks': [], 'finished_tasks': [],
            'version': 'ceph version 21.0.0-0-mock (0) tentacle (dev)',
            'rbd_mirroring': {'warnings': 0, 'errors': 0}}

ROUTES = {
    'api/auth': lambda q: {'token': 'mock', 'username': 'admin', 'permissions': PERMISSIONS,
                           'pwdExpirationDate': None, 'sso': False, 'pwdUpdateRequired': False},
    'api/auth/check': lambda q: {'username': 'admin', 'permissions': PERMISSIONS, 'sso': False,
                                 'pwdUpdateRequired': False, 'pwdExpirationDate': None},
    'api/summary': lambda q: summary(),
    'api/feature_toggles': lambda q: {k: True for k in ('rbd', 'mirroring', 'iscsi', 'cephfs', 'rgw', 'nfs', 'dashboard', 'nvmeof')},
    'ui-api/langs': lambda q: ['en-US'],
    'ui-api/motd': lambda q: None,
    'api/osd/settings': lambda q: {'nearfull_ratio': 0.85, 'full_ratio': 0.95},
    'api/osd/flags': lambda q: ['sortbitwise', 'recovery_deletes', 'purged_snapdirs', 'pglog_hardlimit'],
    'api/orchestrator/status': lambda q: {'available': False, 'message': 'mock', 'features': {}},
    'api/multi-cluster/get_config': lambda q: {},
    'api/multi-cluster/check_token_status': lambda q: {},
    'api/health/get_telemetry_status': lambda q: False,
    'ui-api/prometheus/alertmanager-api-host': lambda q: '',
    'ui-api/prometheus/prometheus-api-host': lambda q: '',
    'ui-api/login/custom_banner': lambda q: '',
    'ui-api/logging/js-error': lambda q: None,
    'api/health/snapshot': lambda q: {
        'fsid': '00000000-0000-4000-8000-000000000000',
        'health': {'status': 'HEALTH_OK', 'checks': {}, 'mutes': []},
        'monmap': {'num_mons': 3}, 'osdmap': {'in': COUNT, 'up': COUNT, 'num_osds': COUNT},
        'pgmap': {'pgs_by_state': [{'state_name': 'active+clean', 'count': 4096}], 'num_pools': 8,
                  'bytes_used': 0, 'bytes_total': 0, 'num_pgs': 4096},
        'mgrmap': {'num_active': 1, 'num_standbys': 1}, 'fsmap': {'num_active': 0, 'num_standbys': 0},
        'num_hosts': (COUNT + 36) // 37, 'num_rgw_gateways': 0, 'num_iscsi_gateways': {'up': 0, 'down': 0}},
}

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=DIST, **kw)

    def log_message(self, *a):
        pass

    def api_path(self):
        p = urllib.parse.urlparse(self.path)
        path = p.path.lstrip('/')
        if path.startswith('en-US/'):
            path = path[len('en-US/'):]
        if path.startswith('api/') or path.startswith('ui-api/'):
            return path.rstrip('/'), urllib.parse.parse_qs(p.query)
        return None, None

    def reply(self, body, headers=None):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/vnd.ceph.api.v1.0+json')
        self.send_header('Content-Length', str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def handle_api(self, path, q):
        if path == 'api/osd':
            offset, limit = int(q.get('offset', ['0'])[0]), int(q.get('limit', ['10'])[0])
            sort = q.get('sort', ['+id'])[0]
            rows = sorted(OSDS, key=lambda o: o['id'], reverse=sort.startswith('-'))
            return self.reply(rows[offset:offset + limit],
                              {'X-Total-Count': str(len(OSDS))})
        if path in ROUTES:
            return self.reply(ROUTES[path](q))
        if path not in UNKNOWN:
            UNKNOWN.add(path)
            print('unknown endpoint, answered with {}:', self.command, path, file=sys.stderr)
        return self.reply({})

    def do_GET(self):
        path, q = self.api_path()
        if path is None:
            return super().do_GET()
        self.handle_api(path, q)

    def do_POST(self):
        length = int(self.headers.get('Content-Length') or 0)
        if length:
            self.rfile.read(length)
        path, q = self.api_path()
        if path is None:
            self.send_error(404)
            return
        self.handle_api(path, q)

    do_PUT = do_POST

ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
