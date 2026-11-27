"""YavoyStore Cloud: WSGI application, PostgreSQL in production."""

import os
import json
import re
import time
import secrets
import hashlib
import hmac
import base64
import sqlite3
import math
import datetime
import importlib
from pathlib import Path
from urllib.parse import parse_qs
from http.cookies import SimpleCookie
from contextlib import contextmanager
from html import escape

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / 'frontend'
STATIC_ASSETS = {
    '/static/styles.css': 'text/css; charset=utf-8',
    '/static/app.js': 'text/javascript; charset=utf-8',
    '/static/login.css': 'text/css; charset=utf-8',
}

if __name__ == '__main__':
    env_file = ROOT / '.env'
    if env_file.is_file():
        for line in env_file.read_text(encoding='utf-8-sig').splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            name, separator, value = line.partition('=')
            if separator and name.strip():
                os.environ.setdefault(name.strip(), value.strip())

DATABASE_URL = os.getenv('DATABASE_URL', '')
LOCAL = os.getenv('LOCAL_DEV') == '1'
SECRET = os.getenv('SESSION_SECRET', '').encode()

if len(SECRET) < 32:
    raise RuntimeError('SESSION_SECRET debe tener al menos 32 caracteres')
if not DATABASE_URL and not LOCAL:
    raise RuntimeError('DATABASE_URL es obligatorio en producción')

USERS = {}
for role in ('ADMIN', 'ACCOUNTANT'):
    user = os.getenv(role + '_USER', '').strip().lower()
    password = os.getenv(role + '_PASSWORD', '')
    if user or password:
        if not user or len(password) < 12:
            raise RuntimeError(role + ': usuario y contraseña de mínimo 12 caracteres')
        if user in USERS:
            raise RuntimeError('Usuarios duplicados')
        salt = secrets.token_bytes(16)
        USERS[user] = (
            role.lower(),
            salt,
            hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1),
        )
if not any(v[0] == 'admin' for v in USERS.values()):
    raise RuntimeError('Configura ADMIN_USER y ADMIN_PASSWORD')

SEED = [
    ('CREMA', 220),
    ('ENZIMA', 191),
    ('Memoria', 200),
    ('CAFE', 460),
    ('ANTENA', 480),
    ('TESTOSTERONA', 300),
    ('MUCLESTEST', 314),
    ('VT PDRN', 410),
    ('lLIP', 190),
    ('VITAMINA', 355),
]


def fresh():
    return {
        'version': 1,
        'products': [
            dict(
                id='p' + str(i),
                name=n,
                sku=f'YV-{i + 1:03}',
                cost=c,
                price=0,
                min=10,
                stock=None,
            )
            for i, (n, c) in enumerate(SEED)
        ],
        'moves': [],
        'finance': [],
    }


@contextmanager
def connection():
    if DATABASE_URL:
        psycopg = importlib.import_module('psycopg')
        con = psycopg.connect(DATABASE_URL)
    else:
        con = sqlite3.connect(
            os.getenv('SQLITE_PATH', str(ROOT / 'local.db')),
            timeout=15,
        )
    try:
        yield con
        con.commit()
    except:
        con.rollback()
        raise
    finally:
        con.close()


def execute(con, sql, args=()):
    return con.execute(sql if DATABASE_URL else sql.replace('%s', '?'), args)


def init():
    with connection() as c:
        execute(
            c,
            'CREATE TABLE IF NOT EXISTS business_state (id INTEGER PRIMARY '
            'KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL)',
        )
        execute(
            c,
            'CREATE TABLE IF NOT EXISTS audit_log (event_id TEXT PRIMARY KEY, '
            'at_time TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, '
            'revision INTEGER NOT NULL)',
        )
        execute(
            c,
            'CREATE TABLE IF NOT EXISTS login_attempts (bucket TEXT PRIMARY '
            'KEY, count INTEGER NOT NULL, expires BIGINT NOT NULL)',
        )
        execute(
            c,
            'INSERT INTO business_state (id,revision,payload) VALUES (1,0,%s) '
            'ON CONFLICT(id) DO NOTHING',
            (json.dumps(fresh()),),
        )


init()


def token(data):
    s = base64.urlsafe_b64encode(
        json.dumps(data, separators=(',', ':')).encode(),
    ).decode()
    return s + '.' + hmac.new(SECRET, s.encode(), hashlib.sha256).hexdigest()


def session(env):
    try:
        c = SimpleCookie(env.get('HTTP_COOKIE', ''))
        s, sig = c['yavoy_session'].value.split('.')
        if not hmac.compare_digest(
            sig,
            hmac.new(SECRET, s.encode(), hashlib.sha256).hexdigest(),
        ):
            return None
        d = json.loads(base64.urlsafe_b64decode(s))
        u = USERS.get(d['user'])
        if (
            d['exp'] > time.time()
            and u
            and u[0] == d['role']
            and d.get('credential') == credential(d['user'])
        ):
            return d
    except (KeyError, ValueError, TypeError):
        pass
    return None


def credential(user):
    # Stable across workers, invalidates sessions when credentials change.
    role = USERS[user][0].upper()
    return hmac.new(
        SECRET,
        os.getenv(role + '_PASSWORD', '').encode(),
        hashlib.sha256,
    ).hexdigest()


def cookie(value, age):
    return (
        f'yavoy_session={value}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}'
        + ('' if LOCAL else '; Secure')
    )


def valid_id(x):
    return isinstance(x, str) and bool(re.fullmatch(r'[\w-]{1,100}', x, re.ASCII))


def number(x):
    return type(x) in (int, float) and math.isfinite(x) and 0 <= x <= 1e12


def integer(x):
    return type(x) is int and 0 <= x <= 1000000000


def date(x):
    try:
        return isinstance(x, str) and datetime.date.fromisoformat(x).isoformat() == x
    except ValueError:
        return False


def string(x, n=180):
    return isinstance(x, str) and len(x) <= n


def require(test):
    if not test:
        raise ValueError('Datos inválidos o inventario insuficiente.')


def validate(d):
    require(
        isinstance(d, dict)
        and d.get('version') == 1
        and all(isinstance(d.get(k), list) for k in ('products', 'moves', 'finance'))
    )
    ids = set()
    skus = set()
    balances = {}
    trans = {}
    refs = set()
    seen = set()
    for p in d['products']:
        require(
            valid_id(p['id'])
            and p['id'] not in ids
            and string(p['name'], 100)
            and p['name'].strip()
            and string(p['sku'], 60)
            and p['sku'].strip()
            and p['sku'].casefold() not in skus
            and number(p['cost'])
            and number(p['price'])
            and integer(p['min'])
            and (p['stock'] is None or integer(p['stock']))
        )
        ids.add(p['id'])
        skus.add(p['sku'].casefold())
        balances[p['id']] = p['stock']
        trans[p['id']] = 0
    for m in d['moves']:
        k = m['kind']
        p = m['product']
        q = m['qty']
        require(
            valid_id(m['id'])
            and m['id'] not in seen
            and p in ids
            and k in (
                'delivery',
                'entry',
                'dispatch',
                'received',
                'return',
                'loss',
                'damage',
                'loss_transit',
                'damage_transit',
            )
            and integer(q)
            and q > 0
            and number(m['cost'])
            and number(m['price'])
            and date(m['date'])
            and string(m['note'])
            and type(m['void']) is bool
        )
        seen.add(m['id'])
        delta = (
            q
            if k in ('entry', 'return')
            else 0 if k in ('received', 'loss_transit', 'damage_transit') else -q
        )
        require(m['delta'] == delta)
        if not m['void']:
            require(balances[p] is not None)
            balances[p] += delta
            trans[p] += (
                q
                if k == 'dispatch'
                else (
                    -q
                    if k in ('received', 'return', 'loss_transit', 'damage_transit')
                    else 0
                )
            )
            ref = (p, k, m['note'])
            require(not m['note'] or ref not in refs)
            refs.add(ref)
    require(
        all(v is None or v >= 0 for v in balances.values())
        and all(v >= 0 for v in trans.values())
    )
    for f in d['finance']:
        require(
            valid_id(f['id'])
            and f['id'] not in seen
            and f['type'] in ('deposit', 'ads', 'operating', 'shipping', 'other')
            and f['currency'] in ('DOP', 'USD')
            and number(f['amount'])
            and f['amount'] > 0
            and number(f['rate'])
            and f['rate'] > 0
            and (f['currency'] != 'DOP' or f['rate'] == 1)
            and number(f['dop'])
            and abs(f['dop'] - f['amount'] * f['rate']) <= 0.005001
            and date(f['date'])
            and string(f['note'])
            and type(f['void']) is bool
        )
        seen.add(f['id'])
        ref = ('finance', f['type'], f['note'])
        require(f['void'] or not f['note'] or ref not in refs)
        if not f['void']:
            refs.add(ref)


def permission(old, new, role):
    if role == 'admin':
        return True
    # Accounting staff may add entries only; cannot edit products, history or restore.
    if old['products'] != new['products']:
        return False
    for key in ('moves', 'finance'):
        if (
            new[key][: len(old[key])] != old[key]
            or any(x['void'] for x in new[key][len(old[key]) :])
        ):
            return False
    products = {p['id']: p for p in old['products']}
    return all(
        m['cost'] == products[m['product']]['cost']
        and m['price'] == products[m['product']]['price']
        for m in new['moves'][len(old['moves']) :]
    )


def respond(start, status, body, ctype='application/json; charset=utf-8', headers=()):
    if not isinstance(body, bytes):
        body = (
            json.dumps(body, ensure_ascii=False).encode()
            if ctype.startswith('application/json')
            else body.encode()
        )
    start(
        status,
        [
            ('Content-Type', ctype),
            ('Content-Length', str(len(body))),
            ('Cache-Control', 'no-store'),
            ('X-Content-Type-Options', 'nosniff'),
            ('X-Frame-Options', 'DENY'),
            ('Referrer-Policy', 'no-referrer'),
            (
                'Content-Security-Policy',
                "default-src 'self'; script-src 'self'; "
                "style-src 'self'; img-src 'self' data:; "
                "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
                "form-action 'self'",
            ),
            *headers,
        ],
    )
    return [body]


def login_page(error=''):
    template = (FRONTEND / 'login.html').read_text(encoding='utf-8')
    return template.replace('{{error}}', escape(error))


def read_body(env, limit):
    n = int(env.get('CONTENT_LENGTH') or 0)
    require(0 <= n <= limit)
    return env['wsgi.input'].read(n)


def application(env, start):
    path = env.get('PATH_INFO', '/')
    method = env['REQUEST_METHOD']
    sess = session(env)

    def out(status, body, ctype='application/json; charset=utf-8', headers=()):
        return respond(start, status, body, ctype, headers)

    def redirect(path, headers=()):
        return out('303 See Other', '', 'text/plain', [('Location', path), *headers])

    try:
        if method == 'GET' and path in STATIC_ASSETS:
            return out(
                '200 OK',
                (FRONTEND / path.removeprefix('/static/')).read_bytes(),
                STATIC_ASSETS[path],
            )
        if path == '/health' and method == 'GET':
            with connection() as c:
                execute(c, 'SELECT 1').fetchone()
            return out('200 OK', {'ok': True})
        if path == '/login' and method == 'GET':
            return (
                redirect('/')
                if sess
                else out('200 OK', login_page(), 'text/html; charset=utf-8')
            )
        if path == '/login' and method == 'POST':
            fields = parse_qs(read_body(env, 8192).decode())
            user = fields.get('user', [''])[0].strip().lower()
            password = fields.get('password', [''])[0]
            now = int(time.time())
            bucket = hashlib.sha256(user.encode()).hexdigest()
            with connection() as c:
                execute(c, 'DELETE FROM login_attempts WHERE expires < %s', (now,))
                execute(
                    c,
                    'INSERT INTO login_attempts(bucket,count,expires) VALUES '
                    '(%s,1,%s) ON CONFLICT(bucket) DO UPDATE SET '
                    'count=login_attempts.count+1',
                    (bucket, now + 900),
                )
                count = execute(
                    c,
                    'SELECT count FROM login_attempts WHERE bucket=%s',
                    (bucket,),
                ).fetchone()[0]
            if count > 10:
                return out(
                    '429 Too Many Requests',
                    login_page('Demasiados intentos. Intenta en 15 minutos.'),
                    'text/html; charset=utf-8',
                )
            u = USERS.get(user)
            salt = u[1] if u else b'0' * 16
            digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
            if not u or not hmac.compare_digest(u[2], digest):
                return out(
                    '401 Unauthorized',
                    login_page('Credenciales incorrectas.'),
                    'text/html; charset=utf-8',
                )
            with connection() as c:
                execute(c, 'DELETE FROM login_attempts WHERE bucket=%s', (bucket,))
            data = {
                'user': user,
                'role': u[0],
                'exp': now + 43200,
                'csrf': secrets.token_urlsafe(32),
                'credential': credential(user),
            }
            return redirect('/', [('Set-Cookie', cookie(token(data), 43200))])
        if not sess:
            return (
                out('401 Unauthorized', {'error': 'Sesión vencida.'})
                if path.startswith('/api/')
                else redirect('/login')
            )
        if path == '/' and method == 'GET':
            return out(
                '200 OK',
                (FRONTEND / 'index.html').read_bytes(),
                'text/html; charset=utf-8',
            )
        if path == '/api/state' and method == 'GET':
            with connection() as c:
                r, p = execute(
                    c,
                    'SELECT revision,payload FROM business_state WHERE id=1',
                ).fetchone()
            return out(
                '200 OK',
                {
                    'revision': r,
                    'data': json.loads(p),
                    'user': sess['user'],
                    'role': sess['role'],
                    'csrf': sess['csrf'],
                },
            )
        if path == '/api/audit' and method == 'GET':
            if sess['role'] != 'admin':
                return out('403 Forbidden', {'error': 'Solo administrador.'})
            with connection() as c:
                rows = execute(
                    c,
                    'SELECT at_time,actor,action,revision FROM audit_log ORDER '
                    'BY revision DESC LIMIT 200',
                ).fetchall()
            return out('200 OK', {'events': rows})
        if (
            method in ('POST', 'PUT')
            and not hmac.compare_digest(env.get('HTTP_X_CSRF_TOKEN', ''), sess['csrf'])
        ):
            return out('403 Forbidden', {'error': 'Solicitud no autorizada.'})
        if path == '/api/logout' and method == 'POST':
            return out('200 OK', {'ok': True}, headers=[('Set-Cookie', cookie('', 0))])
        if path == '/api/state' and method == 'PUT':
            payload = json.loads(read_body(env, 20_000_000))
            new = payload['data']
            revision = payload['revision']
            validate(new)
            require(type(revision) is int and revision >= 0)
            with connection() as c:
                r, p = execute(
                    c,
                    'SELECT revision,payload FROM business_state WHERE id=1',
                ).fetchone()
                old = json.loads(p)
                if r != revision:
                    return out(
                        '409 Conflict',
                        {
                            'error': (
                                'Otro usuario guardó cambios. Actualiza la página '
                                'y repite la operación.'
                            ),
                        },
                    )
                if not permission(old, new, sess['role']):
                    return out(
                        '403 Forbidden',
                        {'error': 'Tu rol no permite modificar estos datos.'},
                    )
                n = execute(
                    c,
                    'UPDATE business_state SET revision=revision+1,payload=%s '
                    'WHERE id=1 AND revision=%s',
                    (json.dumps(new, ensure_ascii=False, allow_nan=False), revision),
                ).rowcount
                if n != 1:
                    return out(
                        '409 Conflict',
                        {'error': 'Cambios simultáneos. Actualiza la página.'},
                    )
                execute(
                    c,
                    'INSERT INTO audit_log VALUES (%s,%s,%s,%s,%s)',
                    (
                        secrets.token_hex(16),
                        datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        sess['user'],
                        'Actualización de datos',
                        revision + 1,
                    ),
                )
            return out('200 OK', {'revision': revision + 1})
        return out('404 Not Found', {'error': 'No encontrado.'})
    except (ValueError, KeyError, TypeError, OverflowError):
        return out(
            '400 Bad Request',
            {'error': 'Datos inválidos o inventario insuficiente.'},
        )
    except Exception:
        import traceback

        traceback.print_exc()
        return out(
            '500 Internal Server Error',
            {'error': 'Error del servidor. No se confirmó el guardado.'},
        )


def main():
    from wsgiref.simple_server import make_server

    if not LOCAL:
        raise RuntimeError('Usa gunicorn en producción')
    with make_server(
        '127.0.0.1',
        int(os.getenv('PORT', '8000')),
        application,
    ) as server:
        print(
            f'YavoyStore disponible en http://127.0.0.1:{server.server_port}',
            flush=True,
        )
        server.serve_forever()


if __name__ == '__main__':
    main()
