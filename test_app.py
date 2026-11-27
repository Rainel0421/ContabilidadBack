"""Local integration tests; do not run against production."""

import os
import tempfile
import unittest
import json
import io
import urllib.parse
import copy
from wsgiref.util import setup_testing_defaults

TMP = tempfile.TemporaryDirectory()
os.environ.update(
    LOCAL_DEV='1',
    DATABASE_URL='',
    SQLITE_PATH=TMP.name + '/test.db',
    SESSION_SECRET='test-secret-not-for-production-123456',
    ADMIN_USER='admin',
    ADMIN_PASSWORD='test-admin-password',
    ACCOUNTANT_USER='staff',
    ACCOUNTANT_PASSWORD='test-staff-password',
)

import app


class TestCloud(unittest.TestCase):
    def call(self, path, method='GET', body=None, cookie='', csrf=''):
        env = {}
        setup_testing_defaults(env)
        env.update(
            PATH_INFO=path,
            REQUEST_METHOD=method,
            HTTP_COOKIE=cookie,
            HTTP_X_CSRF_TOKEN=csrf,
        )
        raw = (
            body
            if isinstance(body, bytes)
            else json.dumps(body).encode() if body is not None else b''
        )
        env.update(CONTENT_LENGTH=str(len(raw)), **{'wsgi.input': io.BytesIO(raw)})
        response = {}

        def start(status, headers):
            response.update(status=int(status.split()[0]), headers=dict(headers))

        data = b''.join(app.application(env, start))
        response['body'] = (
            json.loads(data)
            if response['headers']['Content-Type'].startswith('application/json')
            else data
        )
        return response

    def login(self, user, password):
        r = self.call(
            '/login',
            'POST',
            urllib.parse.urlencode(dict(user=user, password=password)).encode(),
        )
        self.assertEqual(r['status'], 303)
        return r['headers']['Set-Cookie'].split(';')[0]

    def test_workflow(self):
        self.assertEqual(self.call('/api/state')['status'], 401)
        self.assertEqual(self.call('/health')['status'], 200)
        self.assertEqual(
            self.call('/login', 'POST', b'user=admin&password=bad')['status'],
            401,
        )
        admin = self.login('admin', 'test-admin-password')
        staff = self.login('staff', 'test-staff-password')
        self.assertEqual(self.call('/', cookie=admin)['status'], 200)

        r = self.call('/api/state', cookie=admin)['body']
        d = r['data']
        d['products'][0]['stock'] = 100
        d['products'][0]['price'] = 2200
        self.assertEqual(self.call('/api/state', 'PUT', r, admin)['status'], 403)
        self.assertEqual(
            self.call('/api/state', 'PUT', r, admin, r['csrf'])['status'],
            200,
        )

        r = self.call('/api/state', cookie=staff)['body']
        d = r['data']
        d['moves'].append(
            dict(
                id='m1',
                product='p0',
                kind='dispatch',
                qty=30,
                delta=-30,
                date='2026-11-24',
                note='dispatch-1',
                cost=220,
                price=2200,
                void=False,
            ),
        )
        d['moves'].append(
            dict(
                id='m2',
                product='p0',
                kind='received',
                qty=25,
                delta=0,
                date='2026-11-24',
                note='received-1',
                cost=220,
                price=2200,
                void=False,
            ),
        )
        d['moves'].append(
            dict(
                id='m3',
                product='p0',
                kind='return',
                qty=5,
                delta=5,
                date='2026-11-24',
                note='return-1',
                cost=220,
                price=2200,
                void=False,
            ),
        )
        d['finance'].append(
            dict(
                id='f1',
                type='deposit',
                amount=55000,
                currency='DOP',
                rate=1,
                dop=55000,
                note='deposit-1',
                date='2026-11-24',
                void=False,
            ),
        )
        self.assertEqual(
            self.call('/api/state', 'PUT', r, staff, r['csrf'])['status'],
            200,
        )
        self.assertEqual(
            self.call('/api/state', 'PUT', r, staff, r['csrf'])['status'],
            409,
        )

        r = self.call('/api/state', cookie=admin)['body']
        self.assertEqual(
            (
                r['data']['products'][0]['stock']
                + sum((m['delta'] for m in r['data']['moves']))
            ),
            75,
        )

        r = self.call('/api/state', cookie=staff)['body']

        bad = copy.deepcopy(r)
        bad['data']['products'][0]['cost'] = 1
        self.assertEqual(
            self.call('/api/state', 'PUT', bad, staff, r['csrf'])['status'],
            403,
        )

        bad = copy.deepcopy(r)
        bad['data']['moves'][0]['note'] = 'changed'
        self.assertEqual(
            self.call('/api/state', 'PUT', bad, staff, r['csrf'])['status'],
            403,
        )

        bad = copy.deepcopy(r)
        bad['data']['moves'].append(
            dict(
                id='m4',
                product='p0',
                kind='delivery',
                qty=76,
                delta=-76,
                date='2026-11-24',
                note='overflow',
                cost=220,
                price=2200,
                void=False,
            ),
        )
        self.assertEqual(
            self.call('/api/state', 'PUT', bad, staff, r['csrf'])['status'],
            400,
        )
        self.assertEqual(self.call('/api/audit', cookie=staff)['status'], 403)
        self.assertEqual(
            len(self.call('/api/audit', cookie=admin)['body']['events']),
            2,
        )

        r = self.call('/api/state', cookie=staff)['body']
        d = r['data']
        for mid, k, q, delta in [
            ('m4', 'damage', 5, -5),
            ('m5', 'loss', 10, -10),
            ('m6', 'dispatch', 10, -10),
            ('m7', 'damage_transit', 3, 0),
            ('m8', 'loss_transit', 7, 0),
        ]:
            d['moves'].append(
                dict(
                    id=mid,
                    product='p0',
                    kind=k,
                    qty=q,
                    delta=delta,
                    date='2026-11-24',
                    note=mid,
                    cost=220,
                    price=2200,
                    void=False,
                ),
            )
        self.assertEqual(
            self.call('/api/state', 'PUT', r, staff, r['csrf'])['status'],
            200,
        )

        r = self.call('/api/state', cookie=admin)['body']
        self.assertEqual(
            (
                r['data']['products'][0]['stock']
                + sum((m['delta'] for m in r['data']['moves']))
            ),
            50,
        )

        bad = copy.deepcopy(r)
        bad['data']['moves'].append(
            dict(
                id='m9',
                product='p0',
                kind='loss_transit',
                qty=1,
                delta=0,
                date='2026-11-24',
                note='extra',
                cost=220,
                price=2200,
                void=False,
            ),
        )
        self.assertEqual(
            self.call('/api/state', 'PUT', bad, admin, r['csrf'])['status'],
            400,
        )

        bad = copy.deepcopy(r)
        bad['data']['moves'].append(
            dict(
                id='m9',
                product='p0',
                kind='damage',
                qty=51,
                delta=-51,
                date='2026-11-24',
                note='extra',
                cost=220,
                price=2200,
                void=False,
            ),
        )
        self.assertEqual(
            self.call('/api/state', 'PUT', bad, admin, r['csrf'])['status'],
            400,
        )
        r['data']['moves'][3]['void'] = True
        self.assertEqual(
            self.call('/api/state', 'PUT', r, admin, r['csrf'])['status'],
            200,
        )

        r = self.call('/api/state', cookie=staff)['body']
        self.assertEqual(
            self.call('/api/logout', 'POST', cookie=staff, csrf=r['csrf'])['status'],
            200,
        )


if __name__ == '__main__':
    unittest.main()
