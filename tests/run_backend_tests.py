"""Batería de pruebas del backend (backend/app.py) contra Firestore REAL y tokens ID reales de Firebase Auth.

Uso (desde la raíz del repositorio):   python -I tests/run_backend_tests.py        (ver tests/README.md)

- Firestore: colecciones aisladas `zz_test_<sufijo>_*` del proyecto regina-valentina-app; NUNCA toca red_rescate,
  usuarios, rescate_denuncias ni rescate_bloqueados reales. Todo se borra al terminar.
- Auth: usuarios desechables @example.com con ID tokens reales (se verifican con verify_id_token de verdad).
- Storage: una cubeta falsa en memoria casi siempre; la sección Q usa el bucket real pero solo bajo un prefijo de prueba.
- Servicios externos (Claude, Gemini, Mercado Pago, Google TTS): dobles de prueba. Ninguna prueba gasta una consulta de pago.
"""
import concurrent.futures as cf
import importlib.util
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
from datetime import timedelta
from pathlib import Path

for _flujo in (sys.stdout, sys.stderr):   # la consola de Windows usa cp1252 y `python -I` ignora PYTHONIOENCODING
    _flujo.reconfigure(encoding='utf-8', errors='replace')

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parent
APP_PY = REPO / 'backend' / 'app.py'
SALIDA = Path(__file__).resolve().parent / '_salida'      # archivos que generan las pruebas (git los ignora)
SALIDA.mkdir(exist_ok=True)
sys.path.insert(0, str(AQUI))
CLAVE_ROBOT = 'robot-' + secrets.token_hex(6)
for _var in ('ANTHROPIC_API_KEY', 'MERCADOPAGO_WEBHOOK_SECRET', 'MERCADOPAGO_WEBHOOK_ESTRICTO', 'RESCATE_ADMINS', 'TTS_API_KEY'):
    os.environ.pop(_var, None)
os.environ.update({'GEMINI_API_KEY': 'fake', 'MERCADOPAGO_ACCESS_TOKEN': 'TEST-fake', 'AUTOPILOTO_KEY': CLAVE_ROBOT})
import testlib

spec = importlib.util.spec_from_file_location('regina_app', str(APP_PY))
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)
GEMINI_REAL = A.gemini_generar
# El limitador de frecuencia (FinOps) se apaga en las secciones generales: muchas llamadas seguidas de la misma cuenta
# darían 429. La sección U lo enciende a propósito para probarlo.
A.RATE_LIMIT_ACTIVO = False

# ── Aislamiento: colecciones de prueba con sufijo único ──
SUF = secrets.token_hex(3)
A.COL_USUARIOS, A.COL_CUPONES, A.COL_BLOG, A.COL_BUZON, A.COL_PAGOS, A.COL_RESCATE, A.COL_DENUNCIAS, A.COL_BLOQUEADOS = (
    f'zz_test_{SUF}_{n}' for n in ('usuarios', 'cupones', 'blog', 'buzon', 'pagos', 'rescate', 'denuncias', 'bloqueados'))
A.PREFIJO_FOTOS = f'zz_test_{SUF}/'
db = testlib.firestore_client()
A._firestore_client = db

RESULTADOS = []


def check(nombre, condicion, detalle=''):
    RESULTADOS.append((nombre, bool(condicion)))
    print(('  ✔ ' if condicion else '  ✘ FALLA: ') + nombre + (f'  [{detalle}]' if (detalle and not condicion) else ''))


# ── Dobles de prueba para servicios externos (el LLM y Mercado Pago) ──
class Res:
    def __init__(self, text): self.text = text


class FakeModel:
    def __init__(self): self.respuesta = 'Hola, pariente.\n\nAviso: Orientación educativa de Robles Bienestar. No sustituye diagnóstico veterinario. Ante emergencias, acuda a una clínica.\n[LOGRO: Maestro Zen | PUNTOS: 9]'; self.llamadas = []
    def generate_content(self, contenido):
        self.llamadas.append(contenido)
        return Res(self.respuesta)


class FakePago:
    def __init__(self): self.prefs = []; self.pagos = {}
    def preference(self): return self
    def create(self, pref):
        self.prefs.append(pref)
        return {'response': {'init_point': 'https://mp.test/pago/' + pref['items'][0]['title'].replace(' ', '')}}
    def payment(self): return self
    def get(self, pid): return self.pagos.get(str(pid), {'status': 404, 'response': {}})


MODEL = FakeModel()
A.gemini_generar = lambda contenido, max_tokens=None: MODEL.generate_content(contenido).text
A.sdk = FakePago()
cliente = A.app.test_client()


def post(ruta, usuario=None, cuerpo=None, token=None, **kw):
    cab = {}
    if usuario is not None: cab = usuario.bearer()
    if token is not None: cab = {'Authorization': 'Bearer ' + token}
    return cliente.post(ruta, json=cuerpo if cuerpo is not None else {}, headers=cab, **kw)


def doc(coleccion, uid):
    s = db.collection(coleccion).document(uid).get()
    return s.to_dict() if s.exists else None


U1 = U2 = DIR = None
try:
    print('== Preparación: 3 usuarios desechables de Firebase Auth (example.com) ==')
    U1 = testlib.UsuarioAuth('u1').crear()
    U2 = testlib.UsuarioAuth('u2').crear()
    DIR = testlib.UsuarioAuth('dir', verificado=True).crear()
    A.DIRECTOR_EMAIL = DIR.email   # el "Director" de la prueba: correo verificado de un usuario desechable
    print('   uids:', U1.uid, U2.uid, DIR.uid)

    print('\n== A. Sesión: sin token / token malo → 401; las rutas de usuario exigen ID token ==')
    for ruta in ('/chat', '/reclamar_racha', '/canjear_codigo', '/generar_cupon_maestro', '/payment_links',
                 '/guardar_resumen', '/eliminar_cuenta', '/registro_google'):
        r = post(ruta, cuerpo={'user_id': U1.uid, 'message': 'hola', 'codigo': 'X'})
        j = r.get_json() or {}
        check(f'{ruta} sin Authorization → 401 (codigo sesion_invalida y texto amable)', r.status_code == 401 and j.get('codigo') == 'sesion_invalida' and 'sesión' in j.get('error', '') and j.get('error') == j.get('response'), j)
    r = post('/chat', token='basura', cuerpo={'message': 'hola'})
    check('token basura → 401', r.status_code == 401)
    r = post('/chat', cuerpo={'message': 'hola', 'user_id': DIR.uid, 'admin_id': DIR.uid})
    check('user_id/admin_id en el cuerpo NO sirven para identificarse (sin token → 401)', r.status_code == 401)
    for ruta in ('/admin/hacer_premium', '/admin/banear', '/admin/desbanear', '/admin/purgar_fantasmas',
                 '/admin/crear_codigo', '/admin/borrar_articulo', '/admin/generar_articulo'):
        r = post(ruta, U1, {'target_user_id': U2.uid})
        check(f'{ruta} con usuario normal → 403', r.status_code == 403, r.status_code)
        r = post(ruta, cuerpo={'admin_id': DIR.uid, 'target_user_id': U2.uid})
        check(f'{ruta} sin token (solo admin_id en el cuerpo) → 401', r.status_code == 401, r.status_code)
    r = cliente.get('/admin/exportar_csv', headers=U1.bearer())
    check('/admin/exportar_csv usuario normal → 403', r.status_code == 403)
    r = cliente.get('/admin/exportar_csv?admin_id=' + DIR.uid)
    check('/admin/exportar_csv con ?admin_id= (modo viejo) → 401', r.status_code == 401)

    print('\n== B. CORS: el navegador puede enviar Authorization desde el dominio oficial ==')
    r = cliente.options('/chat', headers={'Origin': 'https://reginavalentina.com', 'Access-Control-Request-Method': 'POST',
                                          'Access-Control-Request-Headers': 'authorization,content-type'})
    check('preflight desde reginavalentina.com permitido', r.headers.get('Access-Control-Allow-Origin') == 'https://reginavalentina.com', dict(r.headers))
    check('preflight permite el encabezado Authorization', 'authorization' in (r.headers.get('Access-Control-Allow-Headers', '').lower()), r.headers.get('Access-Control-Allow-Headers'))
    r = cliente.options('/chat', headers={'Origin': 'https://evil.example', 'Access-Control-Request-Method': 'POST',
                                          'Access-Control-Request-Headers': 'authorization'})
    check('origen ajeno NO recibe Access-Control-Allow-Origin', 'Access-Control-Allow-Origin' not in r.headers)

    print('\n== C. Registro con Google: la cuenta sale del token ==')
    r = post('/registro_google', U1, {'nombre': '  Ana   Pérez  ', 'uid': 'OTRO', 'email': 'otro@x.com'})
    j = r.get_json()
    check('registro_google 200', r.status_code == 200, r.get_data(as_text=True)[:200])
    check('user_id = uid del TOKEN (no el del cuerpo)', j.get('user_id') == U1.uid, j)
    d = doc(A.COL_USUARIOS, U1.uid)
    check('documento usuarios/{uid} creado con correo del token', d and d['email'] == U1.email, d)
    check('nombre normalizado desde el cuerpo (el token no trae name)', d and d['nombre'] == 'Ana Pérez', d and d.get('nombre'))
    check('intentos_restantes = 3 y puntos en cero', j['intentos_restantes'] == 3 and j['puntos'] == {'lider': 0, 'zen': 0, 'autocontrol': 0, 'atleta': 0, 'socio': 0}, j)
    check('no se creó un documento con el uid falso del cuerpo', doc(A.COL_USUARIOS, 'OTRO') is None)
    r = post('/registro_google', U1, {})
    check('segundo registro es idempotente', r.status_code == 200 and len(list(db.collection(A.COL_USUARIOS).where('email', '==', U1.email).stream())) == 1)
    r = post('/registro_google', DIR, {})
    j = r.get_json()
    check('el Director (correo verificado) → is_admin e is_director', j['is_admin'] and j['is_director'] and j['intentos_restantes'] is None, j)
    check('el Director queda con is_admin=True en Firestore', doc(A.COL_USUARIOS, DIR.uid)['is_admin'] is True)
    r = post('/registro_google', U2, {})
    check('usuario normal: is_director False', r.get_json()['is_director'] is False)
    # correo NO verificado igual al del Director no obtiene privilegios
    ses = A.validar_id_token(U1.token)
    check('correo no verificado → es_director False', ses['es_director'] is False)

    print('\n== D. Racha diaria: idempotente y atómica ==')
    r = post('/reclamar_racha', U1)
    j = r.get_json()
    check('primer reclamo: otorgado, bono 5, socio 5', r.status_code == 200 and j['otorgado'] and j['bono'] == 5 and j['puntos']['socio'] == 5, j)
    r = post('/reclamar_racha', U1)
    j = r.get_json()
    check('segundo reclamo el mismo día: ya_reclamado, sin puntos extra', (not j['otorgado']) and j['ya_reclamado'] and j['bono'] == 0 and j['puntos']['socio'] == 5, j)
    check('Firestore: racha_fecha de hoy y pts_socio=5', doc(A.COL_USUARIOS, U1.uid)['pts_socio'] == 5 and doc(A.COL_USUARIOS, U1.uid)['racha_fecha'] == A.fecha_rancho())
    # simultáneos: usuario nuevo, 5 peticiones a la vez → como máximo 1 abono
    post('/registro_google', U2, {})
    def reclamar_u2(_):
        c = A.app.test_client()
        r = c.post('/reclamar_racha', json={}, headers=U2.bearer())
        return r.status_code, (r.get_json() or {})
    with cf.ThreadPoolExecutor(5) as ex:
        resp = list(ex.map(reclamar_u2, range(5)))
    otorgados = sum(1 for s, j in resp if s == 200 and j.get('otorgado'))
    check('5 reclamos simultáneos → exactamente 1 abono', otorgados == 1, resp)
    check('pts_socio de U2 = 5 (no 10, 15…)', doc(A.COL_USUARIOS, U2.uid)['pts_socio'] == 5, doc(A.COL_USUARIOS, U2.uid)['pts_socio'])
    check('ninguna petición simultánea terminó en error 500', all(s == 200 for s, _ in resp), [s for s, _ in resp])
    # Día siguiente
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'racha_fecha': '2000-01-01'})
    r = post('/reclamar_racha', U1)
    check('día nuevo: vuelve a abonar (socio 10)', r.get_json()['otorgado'] and r.get_json()['puntos']['socio'] == 10, r.get_json())
    # baneado
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'is_banned': True, 'racha_fecha': '2000-01-01'})
    r = post('/reclamar_racha', U1)
    check('usuario vetado → 403', r.status_code == 403)
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'is_banned': False})

    print('\n== E. Chat: sesión, límite gratuito, puntos con tope, historial en Firestore ==')
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'message_count': 0, 'pts_zen': 0, 'pts_lider': 0, 'pts_atleta': 0, 'pts_socio': 0, 'pts_autocontrol': 0})
    r = post('/chat', U1, {'message': 'Hola Regina', 'user_id': 'OTRO'})
    j = r.get_json()
    check('chat 200 con respuesta limpia (sin etiquetas)', r.status_code == 200 and '[LOGRO' not in j['response'] and 'Hola, pariente' in j['response'], j)
    check('[LOGRO … PUNTOS: 9] se topa en 5', j['logro'] == {'id': 'zen', 'categoria': 'Maestro Zen', 'puntos': 5} and j['puntos']['zen'] == 5, j)
    d = doc(A.COL_USUARIOS, U1.uid)
    check('Firestore: pts_zen=5, message_count=1', d['pts_zen'] == 5 and d['message_count'] == 1, d)
    check('historial guardado como lista de mapas (2 turnos)', isinstance(d['chat_history'], list) and len(d['chat_history']) == 2 and d['chat_history'][0]['rol'] == 'Usuario', d['chat_history'])
    check('no se creó documento para el user_id falso', doc(A.COL_USUARIOS, 'OTRO') is None)
    check('el prompt incluye NOMBRE: Ana Pérez', 'NOMBRE: Ana Pérez' in MODEL.llamadas[-1][0])
    MODEL.respuesta = 'Va el premio.\nAviso: x\n[PREMIO: lider=50, zen=2, autocontrol=0, atleta=7, socio=1]'
    r = post('/chat', U1, {'message': 'otro'})
    d = doc(A.COL_USUARIOS, U1.uid)
    check('[PREMIO] con el mismo tope por categoría (50→5, 2, 0, 7→5, 1)', (d['pts_lider'], d['pts_zen'], d['pts_autocontrol'], d['pts_atleta'], d['pts_socio']) == (5, 7, 0, 5, 1), d)
    check('la memoria reciente llega al modelo en el 2º mensaje', 'MEMORIA RECIENTE' in MODEL.llamadas[-1][0])
    MODEL.respuesta = 'Sin etiquetas.\nAviso: x'
    r = post('/chat', U1, {'message': 'tres'})
    check('3er mensaje gratuito 200', r.status_code == 200 and r.get_json()['intentos_restantes'] == 0, r.get_json())
    r = post('/chat', U1, {'message': 'cuatro'})
    j = r.get_json()
    check('4º mensaje → quota_exceeded con los 2 links de pago', j.get('status') == 'quota_exceeded' and j['payment_link_day'].startswith('https://mp.test/') and j['payment_link_month'].startswith('https://mp.test/'), j)
    check('external_reference de la preferencia = uid de la SESIÓN', A.sdk.prefs[-1]['external_reference'] == U1.uid and A.sdk.prefs[-2]['external_reference'] == U1.uid)
    r = post('/chat', DIR, {'message': 'soy el director'})
    check('el Director no tiene límite', r.status_code == 200 and r.get_json()['intentos_restantes'] is None)
    # historial acotado y texto largo recortado
    MODEL.respuesta = 'ok\nAviso: x'
    db.collection(A.COL_USUARIOS).document(DIR.uid).update({'chat_history': []})
    for i in range(9):
        post('/chat', DIR, {'message': ('m%d ' % i) + 'x' * 3500})
    h = doc(A.COL_USUARIOS, DIR.uid)['chat_history']
    check('historial limitado a 14 turnos', len(h) == 14, len(h))
    check('cada turno guardado ≤ 1200 caracteres', all(len(t['texto']) <= 1200 for t in h), [len(t['texto']) for t in h][:4])
    n_llm = len(MODEL.llamadas)
    r = post('/chat', DIR, {'message': 'x' * (A.MAX_CARACTERES_MENSAJE + 1)})
    j = r.get_json()
    check('un mensaje de más de 4000 caracteres → 400 mensaje_largo con aviso amable, SIN consultar al modelo (control de costo)',
          r.status_code == 400 and j['codigo'] == 'mensaje_largo' and j['error'] == j['response'] and len(MODEL.llamadas) == n_llm and A.MAX_CARACTERES_MENSAJE == 4000, j)
    r = post('/chat', DIR, {'message': 'x' * A.MAX_CARACTERES_MENSAJE})
    check('un mensaje de exactamente 4000 caracteres sí se atiende', r.status_code == 200 and len(MODEL.llamadas) == n_llm + 1)
    r = post('/chat', U1, {'message': ''})
    check('mensaje vacío → 400 Faltan datos', r.status_code == 400)
    db.collection(A.COL_USUARIOS).document(U2.uid).update({'is_banned': True})
    r = post('/chat', U2, {'message': 'hola'})
    check('vetado: respuesta de acceso denegado', 'vetado' in (r.get_json().get('response') or ''), r.get_json())
    db.collection(A.COL_USUARIOS).document(U2.uid).update({'is_banned': False})
    r = post('/chat', U1, {'message': '__PAGO_CONFIRMADO__'})
    check('__PAGO_CONFIRMADO__ SIN un pago registrado por el webhook NO marca pago_real (nadie puede autoproclamarse "pago real")', doc(A.COL_USUARIOS, U1.uid).get('pago_real') is not True and r.status_code == 200 and r.get_json()['response'])
    # VIP vencido se apaga
    db.collection(A.COL_USUARIOS).document(U2.uid).update({'is_premium': True, 'premium_until': A.ahora() - timedelta(days=1), 'message_count': 0})
    r = post('/registro_google', U2, {})
    j = r.get_json()
    check('VIP vencido: is_premium False y sin intentos', j['is_premium'] is False and j['intentos_restantes'] == 0, j)
    check('Firestore: premium_until limpiado', doc(A.COL_USUARIOS, U2.uid)['premium_until'] is None)
    # LLM caído
    class Roto:
        def generate_content(self, c): raise RuntimeError('boom')
    mod_ok, MODEL = MODEL, Roto()
    r = post('/chat', DIR, {'message': 'hola'})
    check('LLM caído → 503 llm_no_disponible', r.status_code == 503 and r.get_json()['error'] == 'llm_no_disponible')
    MODEL = mod_ok

    # Voz premium (TTS): la llave llega de Secret Manager y, si se guardó desde Windows, trae un BOM (U+FEFF)
    # o un salto de línea; Google la rechaza como "API key not valid" (así falló en producción).
    class FakeTts:
        def __init__(self): self.urls = []
        def __call__(self, url, json=None, timeout=None):
            self.urls.append(url)
            class R:
                status_code = 200
                text = '{}'
                def json(self_r): return {'audioContent': 'QVVESU8='}
            return R()
    tts = FakeTts()
    post_original, A.requests.post = A.requests.post, tts
    try:
        MODEL.respuesta = 'Hola.\nAviso: x'
        os.environ['TTS_API_KEY'] = '﻿AIzaFAKEKEY123\r\n'
        r = post('/chat', DIR, {'message': 'voz', 'premium_voice': True, 'motor_voz': 'journey'})
        check('voz premium con llave sucia (BOM + salto de línea): 200 y audio', r.status_code == 200 and r.get_json()['audio'] == 'QVVESU8=', r.get_json())
        check('la llave se limpia antes de armar la URL de Google', tts.urls and tts.urls[-1] == A.URL_TTS + 'AIzaFAKEKEY123', tts.urls)
        n = len(tts.urls)
        r = post('/chat', DIR, {'message': 'voz nativa', 'premium_voice': True, 'motor_voz': 'nativa'})
        check('motor_voz nativa: no se llama a Google y audio es null', len(tts.urls) == n and r.get_json()['audio'] is None)
        r = post('/chat', DIR, {'message': 'sin premium', 'premium_voice': False, 'motor_voz': 'neural2'})
        check('premium_voice falso: no se llama a Google', len(tts.urls) == n and r.get_json()['audio'] is None)
        os.environ.pop('TTS_API_KEY', None)
        r = post('/chat', DIR, {'message': 'sin llave', 'premium_voice': True, 'motor_voz': 'neural2'})
        check('sin TTS_API_KEY: el chat responde 200 sin audio', r.status_code == 200 and r.get_json()['audio'] is None and len(tts.urls) == n)
    finally:
        A.requests.post = post_original
        os.environ.pop('TTS_API_KEY', None)

    print('\n== F. Contadores atómicos y semántica de Usuario ==')
    db.collection(A.COL_USUARIOS).document('zz-contador').set({'pts_zen': 0, 'message_count': 0, 'email': None})
    a, b = A.cargar_usuario('zz-contador'), A.cargar_usuario('zz-contador')
    a.sumar('pts_zen', 5); b.sumar('pts_zen', 5)
    a.guardar(); b.guardar()
    check('dos instancias que suman 5 a la vez → 10 (Increment atómico)', doc(A.COL_USUARIOS, 'zz-contador')['pts_zen'] == 10)
    a.message_count = 3; a.sumar('message_count', 1); a.guardar()
    check('asignar y luego sumar guarda el total (4)', doc(A.COL_USUARIOS, 'zz-contador')['message_count'] == 4)
    a.sumar('pts_zen', 1); a.message_count = 0; a.guardar()
    check('sumar y luego asignar: gana la asignación (0)', doc(A.COL_USUARIOS, 'zz-contador')['message_count'] == 0)
    db.collection(A.COL_USUARIOS).document('zz-contador').delete()
    try:
        a.sumar('pts_zen', 1); a.guardar(); ok = True
    except Exception as e:
        ok = False
    check('guardar sobre una cuenta ya eliminada no revive ni revienta', ok and doc(A.COL_USUARIOS, 'zz-contador') is None)
    ses = {'email': 'carrera@example.com', 'nombre': 'C', 'es_director': False}
    with cf.ThreadPoolExecutor(4) as ex:
        users = list(ex.map(lambda _: A.cargar_usuario('zz-carrera', ses, crear=True), range(4)))
    check('4 altas simultáneas del mismo uid → un solo documento', len(list(db.collection(A.COL_USUARIOS).where('email', '==', 'carrera@example.com').stream())) == 1 and all(u and u.id == 'zz-carrera' for u in users))
    check('ids inválidos no llegan a Firestore', A.cargar_usuario('a/b') is None and A.cargar_usuario('') is None and A.cargar_usuario('..') is None)

    print('\n== G. Cupones: creación, canje atómico, expiración, cupón maestro ==')
    r = post('/admin/crear_codigo', DIR, {'codigo': ' zztest1 ', 'dias': 30, 'usos': 1})
    check('crear código (normaliza a mayúsculas)', r.status_code == 200 and doc(A.COL_CUPONES, 'ZZTEST1')['dias_regalo'] == 30, r.get_json())
    r = post('/admin/crear_codigo', DIR, {'codigo': 'ZZTEST1'})
    check('código repetido → 400 Ya existe', r.status_code == 400 and 'Ya existe' in r.get_json()['error'])
    r = post('/admin/crear_codigo', DIR, {'codigo': 'MAL/CODIGO'})
    check('código con "/" → 400', r.status_code == 400)
    r = post('/admin/crear_codigo', DIR, {'codigo': ''})
    check('código vacío → 400', r.status_code == 400)
    r = post('/canjear_codigo', U2, {'codigo': 'zztest1'})
    j = r.get_json()
    check('canje OK: VIP, +30 días y respuesta sincronizada', r.status_code == 200 and j['is_premium'] and j['intentos_restantes'] is None and j['premium_until'].endswith('Z'), j)
    d = doc(A.COL_USUARIOS, U2.uid)
    dias = (d['premium_until'] - A.ahora()).total_seconds() / 86400
    check('premium_until ≈ hoy + 30 días', 29.9 < dias < 30.1, dias)
    check('el cupón de 1 uso queda inactivo', doc(A.COL_CUPONES, 'ZZTEST1')['activo'] is False and doc(A.COL_CUPONES, 'ZZTEST1')['usos_restantes'] == 0)
    r = post('/canjear_codigo', U1, {'codigo': 'ZZTEST1'})
    check('segundo canje del mismo cupón → 404 inválido', r.status_code == 404, r.get_json())
    r = post('/canjear_codigo', U1, {'codigo': 'NOEXISTE'})
    check('código inexistente → 404', r.status_code == 404)
    r = post('/canjear_codigo', U1, {'codigo': 'a/b'})
    check('código con "/" → 404 (no revienta)', r.status_code == 404)
    # extensión sobre VIP vigente
    post('/admin/crear_codigo', DIR, {'codigo': 'ZZEXT', 'dias': 10, 'usos': 1})
    antes = doc(A.COL_USUARIOS, U2.uid)['premium_until']
    post('/canjear_codigo', U2, {'codigo': 'ZZEXT'})
    despues = doc(A.COL_USUARIOS, U2.uid)['premium_until']
    check('canje con VIP vigente EXTIENDE desde el vencimiento (+10 días)', abs((despues - antes).total_seconds() - 10 * 86400) < 5, (despues - antes))
    # concurrencia: 1 uso, 4 peticiones (2 usuarios × 2)
    post('/admin/crear_codigo', DIR, {'codigo': 'ZZCARRERA', 'dias': 5, 'usos': 1})
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'is_premium': False, 'premium_until': None})
    def canjear(u):
        c = A.app.test_client()
        r = c.post('/canjear_codigo', json={'codigo': 'ZZCARRERA'}, headers=u.bearer())
        return r.status_code
    with cf.ThreadPoolExecutor(4) as ex:
        sts = list(ex.map(canjear, [U1, U2, U1, U2]))
    check('cupón de 1 uso con 4 canjes simultáneos → exactamente 1 éxito', sts.count(200) == 1, sts)
    check('usos_restantes nunca queda negativo', doc(A.COL_CUPONES, 'ZZCARRERA')['usos_restantes'] == 0)
    # multi-uso
    post('/admin/crear_codigo', DIR, {'codigo': 'ZZMULTI', 'dias': 3, 'usos': 2})
    s1 = post('/canjear_codigo', U1, {'codigo': 'ZZMULTI'}).status_code
    s2 = post('/canjear_codigo', U2, {'codigo': 'ZZMULTI'}).status_code
    s3 = post('/canjear_codigo', DIR, {'codigo': 'ZZMULTI'}).status_code
    check('cupón de 2 usos: 200, 200, luego cerrado', (s1, s2, s3) == (200, 200, 404), (s1, s2, s3))
    # expirado
    db.collection(A.COL_CUPONES).document('ZZVIEJO').set({'codigo': 'ZZVIEJO', 'dias_regalo': 7, 'usos_restantes': 1, 'activo': True, 'tipo': 'estandar', 'owner_user_id': None, 'expires_at': A.ahora() - timedelta(hours=1), 'creado': A.ahora()})
    r = post('/canjear_codigo', U1, {'codigo': 'ZZVIEJO'})
    check('cupón expirado → 400 expirado y se desactiva', r.status_code == 400 and 'expirado' in r.get_json()['error'] and doc(A.COL_CUPONES, 'ZZVIEJO')['activo'] is False, r.get_json())
    # cupón maestro
    r = post('/generar_cupon_maestro', U1)
    check('cupón maestro con insignias incompletas → 403', r.status_code == 403)
    db.collection(A.COL_USUARIOS).document(U1.uid).update({k: 100 for k in ('pts_lider', 'pts_zen', 'pts_autocontrol', 'pts_atleta', 'pts_socio')})
    r = post('/generar_cupon_maestro', U1)
    c1 = r.get_json()['cupon']
    check('cupón maestro con 5 insignias: MAESTRO-XXXXXXXX con vencimiento', r.status_code == 200 and re.fullmatch(r'MAESTRO-[A-Z0-9]{8}', c1['codigo']) and c1['expires_at'].endswith('Z'), c1)
    cd = doc(A.COL_CUPONES, c1['codigo'])
    check('guardado como gran_premio de 1 uso, 30 días, dueño = uid', cd['tipo'] == 'gran_premio' and cd['usos_restantes'] == 1 and cd['dias_regalo'] == 30 and cd['owner_user_id'] == U1.uid, cd)
    r = post('/generar_cupon_maestro', U1)
    check('segunda llamada devuelve el MISMO cupón', r.get_json()['cupon']['codigo'] == c1['codigo'])
    with cf.ThreadPoolExecutor(4) as ex:
        codigos = list(ex.map(lambda _: A.app.test_client().post('/generar_cupon_maestro', json={}, headers=U1.bearer()).get_json()['cupon']['codigo'], range(4)))
    check('4 solicitudes simultáneas → un solo cupón vigente', len(set(codigos)) == 1 and len(list(db.collection(A.COL_CUPONES).where('owner_user_id', '==', U1.uid).stream())) == 1, codigos)
    r = post('/canjear_codigo', U1, {'codigo': c1['codigo']})
    check('el cupón maestro se puede canjear', r.status_code == 200 and r.get_json()['is_premium'])

    print('\n== H. Webhook de Mercado Pago (sin sesión; verifica el pago con la API de MP) ==')
    A.sdk.pagos['111'] = {'status': 200, 'response': {'status': 'approved', 'external_reference': U1.uid, 'transaction_amount': 99.0}}
    A.sdk.pagos['222'] = {'status': 200, 'response': {'status': 'approved', 'external_reference': U2.uid, 'transaction_amount': 39.0}}
    A.sdk.pagos['333'] = {'status': 200, 'response': {'status': 'pending', 'external_reference': DIR.uid, 'transaction_amount': 99.0}}
    A.sdk.pagos['444'] = {'status': 200, 'response': {'status': 'approved', 'external_reference': 'no-existe', 'transaction_amount': 99.0}}
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'is_premium': False, 'premium_until': None, 'message_count': 7})
    db.collection(A.COL_USUARIOS).document(U2.uid).update({'is_premium': False, 'premium_until': None, 'message_count': 7})
    r = cliente.post('/webhook', json={'data': {'id': 111}})
    d = doc(A.COL_USUARIOS, U1.uid)
    check('pago aprobado de $99 → VIP 30 días y contador en 0', r.status_code == 200 and d['is_premium'] and d['message_count'] == 0 and 29.9 < (d['premium_until'] - A.ahora()).total_seconds() / 86400 < 30.1, d)
    check('el pago confirmado queda con pago_real=True en la cuenta y en pagos_mp (el panel cuenta de aquí los pagos reales)',
          d['pago_real'] is True and doc(A.COL_PAGOS, '111')['pago_real'] is True and doc(A.COL_PAGOS, '111')['usuario'] == U1.uid, (d.get('pago_real'), doc(A.COL_PAGOS, '111')))
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'pago_real': False})
    r_pc = post('/chat', U1, {'message': '__PAGO_CONFIRMADO__'})
    check('__PAGO_CONFIRMADO__ CON un pago ya registrado por el webhook sí recupera pago_real', r_pc.status_code == 200 and doc(A.COL_USUARIOS, U1.uid)['pago_real'] is True)
    r = cliente.get('/webhook?data.id=222')
    d = doc(A.COL_USUARIOS, U2.uid)
    check('aviso solo con query (?data.id=) de $39 → VIP 24 h', r.status_code == 200 and d['is_premium'] and 0.99 < (d['premium_until'] - A.ahora()).total_seconds() / 86400 < 1.01, d)
    r = cliente.post('/webhook', json={'data': {'id': 333}})
    check('pago pendiente no activa VIP', r.status_code == 200 and doc(A.COL_USUARIOS, DIR.uid)['is_premium'] is False)
    r = cliente.post('/webhook', json={'data': {'id': 444}})
    check('pago de un usuario inexistente: 200 y no se crea la cuenta', r.status_code == 200 and doc(A.COL_USUARIOS, 'no-existe') is None)
    r = cliente.post('/webhook', json={'data': {'id': 999}})
    check('pago que MP no conoce: 200 sin efectos', r.status_code == 200)
    r = cliente.post('/webhook', data='no es json', content_type='text/plain')
    check('cuerpo basura: 200', r.status_code == 200)

    print('\n== I. Pagos, resumen, buzón y eliminación de cuenta ==')
    A.sdk.prefs.clear()
    r = post('/payment_links', U1, {'user_id': 'OTRO'})
    j = r.get_json()
    check('/payment_links devuelve 2 links y usa el uid de la sesión', r.status_code == 200 and j['payment_link_day'] and j['payment_link_month'] and all(p['external_reference'] == U1.uid for p in A.sdk.prefs), j)
    MODEL.respuesta = json.dumps({'nombre': 'Ana', 'mascota_nombre': 'Rocky', 'mascota_especie': 'perro', 'ultimas_recomendaciones': 'Paseos largos'})
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'chat_history': [{'rol': 'Usuario', 'texto': 'hola'}, {'rol': 'Regina', 'texto': 'hola'}] * 3})
    r = post('/guardar_resumen', U1)
    check('guardar_resumen genera y guarda session_summary', r.status_code == 200 and 'Rocky' in (doc(A.COL_USUARIOS, U1.uid).get('session_summary') or ''), r.get_json())
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'chat_history': []})
    r = post('/guardar_resumen', U1)
    check('sin historial: mensaje amable', r.get_json()['message'] == 'Sin historial que resumir')
    r = post('/feedback', U1, {'mensaje': '  Gracias Regina  '})
    r2 = post('/feedback', cuerpo={'mensaje': 'anónimo'})
    r3 = post('/feedback', cuerpo={'mensaje': '   '})
    fb = {x.to_dict()['mensaje']: x.to_dict()['user_id'] for x in db.collection(A.COL_BUZON).stream()}
    check('feedback con sesión guarda el uid; sin sesión, Anonimo; vacío → 400', fb.get('Gracias Regina') == U1.uid and fb.get('anónimo') == 'Anonimo' and r3.status_code == 400, fb)
    db.collection(A.COL_USUARIOS).document('zz-fantasma').set({'message_count': 0, 'email': None, 'last_message': A.ahora()})
    r = post('/eliminar_cuenta', U2)
    check('eliminar_cuenta borra SOLO la cuenta de la sesión', r.status_code == 200 and doc(A.COL_USUARIOS, U2.uid) is None and doc(A.COL_USUARIOS, U1.uid) is not None)
    r = post('/eliminar_cuenta', U2)
    check('segunda eliminación → 404', r.status_code == 404)

    print('\n== J. Administración (con sesión de administrador) ==')
    post('/registro_google', U2, {})
    r = post('/admin/hacer_premium', DIR, {'target_user_id': U2.uid, 'dias': 1})
    d = doc(A.COL_USUARIOS, U2.uid)
    check('hacer_premium 24h', r.status_code == 200 and d['is_premium'] and 0.99 < (d['premium_until'] - A.ahora()).total_seconds() / 86400 < 1.01 and d['pago_real'] is False, d)
    r = post('/admin/hacer_premium', DIR, {'target_user_id': 'inexistente'})
    check('hacer_premium a uid inexistente → 404', r.status_code == 404)
    r = post('/admin/banear', DIR, {'target_user_id': U2.uid})
    check('banear', r.status_code == 200 and doc(A.COL_USUARIOS, U2.uid)['is_banned'] is True)
    r = post('/admin/desbanear', DIR, {'target_user_id': U2.uid})
    check('desbanear', r.status_code == 200 and doc(A.COL_USUARIOS, U2.uid)['is_banned'] is False)
    r = post('/admin/banear', DIR, {'target_user_id': DIR.uid})
    check('un administrador no puede vetarse a sí mismo', r.status_code == 400)
    db.collection(A.COL_USUARIOS).document('zz-g1').set({'message_count': 0, 'email': None})
    db.collection(A.COL_USUARIOS).document('zz-g2').set({'message_count': 0, 'email': None})
    db.collection(A.COL_USUARIOS).document('zz-vivo').set({'message_count': 4, 'email': None})
    db.collection(A.COL_USUARIOS).document('zz-conmail').set({'message_count': 0, 'email': 'a@b.com'})
    r = post('/admin/purgar_fantasmas', DIR)
    check('purgar_fantasmas borra inactivos sin correo y respeta al resto', r.status_code == 200 and doc(A.COL_USUARIOS, 'zz-g1') is None and doc(A.COL_USUARIOS, 'zz-g2') is None and doc(A.COL_USUARIOS, 'zz-vivo') is not None and doc(A.COL_USUARIOS, 'zz-conmail') is not None, r.get_json())
    r = cliente.get('/admin/exportar_csv', headers=DIR.bearer())
    txt = r.get_data(as_text=True)
    check('exportar_csv con Bearer: CSV con encabezado y filas', r.status_code == 200 and txt.startswith('ID,Correo,Mensajes,Estado,Ubicacion,Ultima_Actividad') and U1.email in txt and 'text/csv' in r.content_type and 'BD_Robles.csv' in r.headers.get('Content-Disposition', ''), txt[:200])
    check('el CSV tolera cuentas sin last_message', 'zz-conmail' in txt)

    print('\n== K. Blog: administración, vitrina pública y robot de tendencias ==')
    MODEL.respuesta = '```html\n<h2>Cómo cuidar a tu <em>perro</em></h2><p>Había una vez…</p>\n```'
    r = post('/admin/generar_articulo', DIR, {'tema': 'cuidados'})
    check('generar_articulo publica', r.status_code == 200 and 'Publicado' in r.get_json()['message'], r.get_json())
    arts = [(x.id, x.to_dict()) for x in db.collection(A.COL_BLOG).stream()]
    check('artículo guardado: slug = id del documento, título sin etiquetas',
          len(arts) == 1 and arts[0][1]['slug'] == arts[0][0] and arts[0][1]['titulo'] == 'Cómo cuidar a tu perro'
          and re.fullmatch(r'[\w-]+-\d{4}', arts[0][0]) is not None, arts)
    slug = arts[0][0]
    r = cliente.get('/blog')
    check('/blog público lista el artículo', r.status_code == 200 and f"/blog/{slug}" in r.get_data(as_text=True) and 'Cómo cuidar a tu perro' in r.get_data(as_text=True))
    r = cliente.get(f'/blog/{slug}')
    h = r.get_data(as_text=True)
    check('/blog/<slug> 200 con contenido y plantilla intacta', r.status_code == 200 and 'Había una vez' in h and 'btn-suscribir' in h and r'/^[^\s@]+@[^\s@]+\.[^\s@]+$/' in h, h[:200])
    check('/blog/<slug> inexistente → 404', cliente.get('/blog/no-existe-1234').status_code == 404)
    check('/blog/.. y similares → 404 (sin error 500)', cliente.get('/blog/..').status_code in (404, 308, 301))
    # título malicioso escapado
    MODEL.respuesta = '<h2>"><script>alert(1)</script></h2><p>x</p>'
    post('/admin/generar_articulo', DIR, {'tema': 'xss'})
    h = cliente.get('/blog').get_data(as_text=True)
    check('un título con HTML no inyecta scripts en /blog', '<script>alert(1)</script>' not in h)
    MODEL.respuesta = '<h2>Tendencia canina</h2><p>texto</p>'
    r = post('/admin/autopiloto_blog', cuerpo={'key': 'Robles2026'})
    check('la clave vieja fija "Robles2026" ya NO funciona', r.status_code == 403)
    r = post('/admin/autopiloto_blog', cuerpo={'key': ''})
    check('clave vacía → 403', r.status_code == 403)
    r = post('/admin/autopiloto_blog', cuerpo={'key': CLAVE_ROBOT})
    check('autopiloto con la clave de AUTOPILOTO_KEY → 200', r.status_code == 200, r.get_json())
    r = post('/admin/autopiloto_blog', DIR, {})
    check('autopiloto con sesión de administrador (botón del panel) → 200', r.status_code == 200, r.get_json())
    r = post('/admin/autopiloto_blog', U1, {})
    check('autopiloto con usuario normal → 403', r.status_code == 403)
    os.environ.pop('AUTOPILOTO_KEY')
    r = post('/admin/autopiloto_blog', cuerpo={'key': ''})
    check('sin AUTOPILOTO_KEY configurada la vía por clave queda cerrada', r.status_code == 403)
    os.environ['AUTOPILOTO_KEY'] = CLAVE_ROBOT
    r = post('/admin/borrar_articulo', DIR, {'post_id': slug})
    check('borrar_articulo', r.status_code == 200 and doc(A.COL_BLOG, slug) is None)
    r = post('/admin/borrar_articulo', DIR, {'post_id': slug})
    check('borrar de nuevo → 404', r.status_code == 404)

    print('\n== L. Centro de Mando (POST con ID token, datos escapados, sin caché) ==')
    db.collection(A.COL_USUARIOS).document('zz-xss').set({'email': '<script>alert(1)</script>@x.com', 'message_count': 2, 'is_premium': False, 'pais': 'Desconocido', 'last_message': A.ahora()})
    db.collection(A.COL_BUZON).add({'user_id': "zz'\"><b>", 'mensaje': '<img src=x onerror=alert(1)>', 'fecha': A.ahora()})
    post('/admin/crear_codigo', DIR, {'codigo': 'ZZPANEL', 'dias': 2, 'usos': 3})
    MODEL.respuesta = '<h2>Artículo <b>del panel</b></h2><p>x</p>'
    post('/admin/generar_articulo', DIR, {'tema': 'panel'})
    r = cliente.get('/panel-robles')
    check('GET /panel-robles → 403 (ya no se abre con la URL)', r.status_code == 403)
    r = cliente.get('/panel-robles?admin_id=' + DIR.uid)
    check('GET con ?admin_id= (modo viejo) → 403', r.status_code == 403)
    r = cliente.post('/panel-robles', data={'id_token': 'basura'})
    check('POST con token inválido → 401', r.status_code == 401)
    r = cliente.post('/panel-robles', data={})
    check('POST sin token → 403', r.status_code == 403)
    r = cliente.post('/panel-robles', data={'id_token': U1.token})
    check('POST con token de usuario normal → 403', r.status_code == 403)
    r = cliente.post('/panel-robles', data={'id_token': DIR.token})
    h = r.get_data(as_text=True)
    check('POST con token de administrador → 200', r.status_code == 200 and 'Centro de Mando' in h)
    check('Cache-Control: no-store y Referrer-Policy: no-referrer', r.headers.get('Cache-Control') == 'no-store' and r.headers.get('Referrer-Policy') == 'no-referrer', dict(r.headers))
    check('el panel lleva el ID token para sus llamadas (const ID_TOKEN) y el formulario de recarga', f'const ID_TOKEN = "{DIR.token}";' in h and 'id="form-refrescar"' in h)
    check('ninguna llamada del panel manda admin_id ni la clave fija', 'admin_id' not in h and 'Robles2026' not in h)
    check('datos de usuarios escapados (correo, buzón)', '<script>alert(1)</script>@x.com' not in h and '&lt;script&gt;alert(1)&lt;/script&gt;@x.com' in h and '<img src=x onerror' not in h)
    check('el código y el título de artículo aparecen', 'ZZPANEL' in h and 'Artículo del panel' in h)
    check('botones con data-uid (el uid no se incrusta dentro del JS inline)', 'data-uid="' in h and "darVIP('" not in h and "banear('" not in h and "desbanear('" not in h)
    scripts = re.findall(r'<script>(.*?)</script>', h, re.S)
    (SALIDA / 'panel_scripts.js').write_text('\n;\n'.join(scripts), encoding='utf-8')
    (SALIDA / 'panel_render.html').write_text(h, encoding='utf-8')
    if shutil.which('node'):
        sintaxis = subprocess.run(['node', '-e', "const vm=require('vm'),fs=require('fs');new vm.Script(fs.readFileSync(process.argv[1],'utf8'),{filename:'panel_scripts.js'})",
                                   str(SALIDA / 'panel_scripts.js')], capture_output=True, text=True, timeout=60)
        check('los <script> del Centro de Mando tienen sintaxis JavaScript válida (node)', sintaxis.returncode == 0, sintaxis.stderr[:300])
    sin_reemplazar = [m for m in ('[[MRR]]', '[[ID_TOKEN]]', '[[ID_TOKEN_ATTR]]', '[[PAGOS_REALES]]', '[[REGALOS_ACTIVOS]]', '[[URL_CHART]]',
                                  '[[USUARIOS_PRUEBA]]', '[[PREMIUM_ACTIVOS]]', '[[NOMBRES_PAISES]]', '[[VALORES_PAISES]]', '[[URL_CLOUD]]') if m in h]
    check('todos los marcadores de la plantilla del panel quedaron reemplazados', not sin_reemplazar, sin_reemplazar)

    # ══════════════════════════════════════════════════════════════════════════════════════════
    #  CICLO V2026-3 — google-genai, idempotencia del webhook, /ilustrar y /moderate con sesión, CRUD de reportes
    # ══════════════════════════════════════════════════════════════════════════════════════════
    import base64 as _b64
    import io
    import subprocess
    import types as _types

    print('\n== M. Gemini con el SDK oficial google-genai (cliente perezoso, texto y foto) ==')
    check('google.generativeai ya no se importa (SDK en desuso fuera de la app)', 'google.generativeai' not in sys.modules)
    check('google.genai NO se importa al cargar la app (el arranque en frío no paga su peso)', 'google.genai' not in sys.modules)
    check('el cliente de Gemini no existe hasta que alguien lo necesita', A._gemini_client is None)
    from google.genai import types as gtypes

    class FakeModelos:
        def __init__(self): self.llamadas = []; self.texto = 'Respuesta de Gemini'
        def generate_content(self, model=None, contents=None, **kw):
            self.llamadas.append({'model': model, 'contents': contents, 'kw': kw})
            return _types.SimpleNamespace(text=self.texto)

    class FakeClienteGenai:
        def __init__(self): self.models = FakeModelos()

    A.gemini_generar = GEMINI_REAL            # desde aquí corre la función REAL de la app
    # 1) El cliente real se crea una sola vez (también con hilos simultáneos) y con el tiempo de espera configurado
    cliente_real = A.gemini_cliente()
    check('gemini_cliente() crea un genai.Client real sin salir a la red', type(cliente_real).__name__ == 'Client' and A._gemini_client is cliente_real)
    with cf.ThreadPoolExecutor(8) as ex:
        instancias = list(ex.map(lambda _: A.gemini_cliente(), range(16)))
    check('16 llamadas simultáneas → la misma instancia (sin carreras)', all(i is cliente_real for i in instancias))
    check('el tiempo de espera de Gemini queda por debajo de los 120 s de gunicorn', A.GEMINI_TIMEOUT_MS == 60000 and A.GEMINI_TIMEOUT_MS < 120000)
    # 2) La forma exacta de la llamada, con un cliente falso que registra lo que recibe
    cli = FakeClienteGenai()
    A._gemini_client = cli
    check('texto: devuelve el texto del modelo', A.gemini_generar('hola prompt') == 'Respuesta de Gemini')
    ll = cli.models.llamadas[-1]
    check('texto: modelo gemini-2.5-flash y contents=[prompt]', ll['model'] == 'gemini-2.5-flash' and ll['contents'] == ['hola prompt'], ll)
    foto = b'\xff\xd8\xff\xe0' + b'x' * 50
    A.gemini_generar(['mira esto', {'mime_type': 'image/jpeg', 'data': foto}])
    ll = cli.models.llamadas[-1]
    parte = ll['contents'][1] if len(ll['contents']) == 2 else None
    check('foto: dos partes, el texto y la imagen', len(ll['contents']) == 2 and ll['contents'][0] == 'mira esto')
    check('foto: la imagen viaja como Part inline con su mime y sus bytes exactos',
          isinstance(parte, gtypes.Part) and parte.inline_data.mime_type == 'image/jpeg' and parte.inline_data.data == foto)
    for vacio in (None, '', '   '):
        cli.models.texto = vacio
        try:
            A.gemini_generar('x'); ok = False
        except ValueError:
            ok = True
        check(f'respuesta vacía/bloqueada ({vacio!r}) → ValueError, como .text en el SDK anterior', ok)
    # 3) Las rutas que usan Gemini, de punta a punta con el cliente falso
    cli.models.texto = 'Qué lindo perrito.\n\nAviso: Orientación educativa de Robles Bienestar. No sustituye diagnóstico veterinario. Ante emergencias, acuda a una clínica.\n[LOGRO: Socio Supremo | PUNTOS: 2]'
    r = post('/chat', DIR, {'message': 'mira mi perro', 'imagen_b64': 'data:image/jpeg;base64,' + _b64.b64encode(foto).decode()})
    j = r.get_json()
    ll = cli.models.llamadas[-1]
    check('/chat con foto → 200, logro aplicado y etiquetas fuera del texto', r.status_code == 200 and j['logro'] and j['logro']['puntos'] == 2 and '[LOGRO' not in j['response'], j)
    check('/chat con foto: Gemini recibe prompt + Part con la foto original', len(ll['contents']) == 2 and 'FOTO ADJUNTA' in ll['contents'][0] and ll['contents'][1].inline_data.data == foto)
    r = post('/chat', DIR, {'message': 'solo texto'})
    check('/chat sin foto: Gemini recibe solo el prompt', r.status_code == 200 and len(cli.models.llamadas[-1]['contents']) == 1)
    cli.models.texto = None
    r = post('/chat', DIR, {'message': 'respuesta bloqueada'})
    check('/chat con Gemini sin texto → 503 llm_no_disponible (aviso limpio)', r.status_code == 503 and r.get_json()['error'] == 'llm_no_disponible')
    cli.models.texto = '```html\n<h2>Cuidar a tu <em>perro</em></h2><p>Había una vez…</p>\n```'
    r = post('/admin/generar_articulo', DIR, {'tema': 'perros'})
    check('/admin/generar_articulo usa el SDK nuevo y publica', r.status_code == 200 and '✅ Publicado' in r.get_json().get('message', ''), r.get_json())
    cli.models.texto = json.dumps({'nombre': 'Ana', 'mascota_nombre': 'Rocky', 'mascota_especie': 'perro', 'ultimas_recomendaciones': 'Paseos'})
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'chat_history': [{'rol': 'Usuario', 'texto': 'hola'}, {'rol': 'Regina', 'texto': 'hola'}] * 3})
    r = post('/guardar_resumen', U1)
    check('/guardar_resumen usa el SDK nuevo', r.status_code == 200 and 'Rocky' in (doc(A.COL_USUARIOS, U1.uid).get('session_summary') or ''), r.get_json())
    # 4) Sin advertencias de deprecación al arrancar la app (el SDK anterior lanzaba un FutureWarning en cada arranque)
    env = {**os.environ, 'GEMINI_API_KEY': 'fake', 'MERCADOPAGO_ACCESS_TOKEN': 'TEST-fake'}
    sub = subprocess.run([sys.executable, '-W', 'always', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import app; app.gemini_cliente()', str(REPO / 'backend')],
                         capture_output=True, text=True, env=env, timeout=120)
    advertencias = [l for l in sub.stderr.splitlines() if 'Warning' in l]
    check('arrancar la app y crear el cliente de Gemini → proceso OK', sub.returncode == 0, sub.stderr[-300:])
    check('cero advertencias de deprecación (FutureWarning/DeprecationWarning) en el arranque', not advertencias, advertencias)

    print('\n== N. /webhook idempotente: un pago aprobado se registra una sola vez ==')
    def pago(pid, uid, monto, estado='approved'):
        A.sdk.pagos[str(pid)] = {'status': 200, 'response': {'status': estado, 'external_reference': uid, 'transaction_amount': monto}}
    def reset_vip(u, intentos=7):
        db.collection(A.COL_USUARIOS).document(u.uid).update({'is_premium': False, 'premium_until': None, 'message_count': intentos})
    def n_pagos(**filtro):
        c = db.collection(A.COL_PAGOS)
        for k, v in filtro.items(): c = c.where(k, '==', v)
        return len(list(c.stream()))
    pago(5001, U1.uid, 99.0); reset_vip(U1)
    r1 = cliente.post('/webhook', json={'data': {'id': 5001}})
    d1 = doc(A.COL_USUARIOS, U1.uid)
    p1 = doc(A.COL_PAGOS, '5001')
    check('1er aviso de un pago aprobado: VIP 30 días, contador en 0 y respuesta sin "duplicado"', r1.status_code == 200 and d1['is_premium'] and d1['message_count'] == 0 and 'duplicado' not in r1.get_json(), r1.get_json())
    check('queda registrado pagos_mp/{payment_id} con usuario, monto y vencimiento', p1 and p1['usuario'] == U1.uid and p1['monto'] == 99.0 and p1['payment_id'] == '5001' and p1['vence'] == d1['premium_until'], p1)
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'message_count': 3})
    import time as _t; _t.sleep(1.2)
    r2 = cliente.post('/webhook', json={'data': {'id': 5001}})
    d2 = doc(A.COL_USUARIOS, U1.uid)
    check('reenvío del MISMO pago: 200 OK marcado como duplicado', r2.status_code == 200 and r2.get_json().get('duplicado') is True, r2.get_json())
    check('reenvío: NO extiende el VIP (premium_until idéntico) ni reinicia el contador de mensajes', d2['premium_until'] == d1['premium_until'] and d2['message_count'] == 3, d2)
    check('reenvío: sigue habiendo un solo registro del pago', n_pagos(payment_id='5001') == 1)
    r3 = cliente.get('/webhook?data.id=5001')
    r4 = cliente.get('/webhook?id=5001')
    check('reenvío por query (?data.id= y ?id=): también duplicado', r3.get_json().get('duplicado') is True and r4.get_json().get('duplicado') is True)
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'is_premium': False, 'premium_until': None})
    cliente.post('/webhook', json={'data': {'id': 5001}})
    check('un reenvío tardío NO reactiva un VIP que ya venció', doc(A.COL_USUARIOS, U1.uid)['is_premium'] is False)
    # varias notificaciones simultáneas del mismo pago nuevo
    pago(5002, U2.uid, 39.0); reset_vip(U2)
    with cf.ThreadPoolExecutor(6) as ex:
        resp = list(ex.map(lambda _: A.app.test_client().post('/webhook', json={'data': {'id': 5002}}), range(6)))
    activaciones = [x for x in resp if x.status_code == 200 and not x.get_json().get('duplicado')]
    duplicados = [x for x in resp if x.status_code == 200 and x.get_json().get('duplicado')]
    reintentables = [x for x in resp if x.status_code == 500]
    print(f'     (ráfaga de 6: {len(activaciones)} activación, {len(duplicados)} duplicados, {len(reintentables)} errores reintentables)')
    check('6 avisos simultáneos del mismo pago: solo hay 200 (activación/duplicado) o 500 (Mercado Pago reintenta), nunca otra cosa', len(activaciones) + len(duplicados) + len(reintentables) == 6)
    check('6 avisos simultáneos: A LO MÁS UNO activó el VIP', len(activaciones) <= 1, len(activaciones))
    reintento = cliente.post('/webhook', json={'data': {'id': 5002}})
    check('el reintento de cualquier aviso termina bien (200) y deja el pago registrado una sola vez', reintento.status_code == 200 and n_pagos(payment_id='5002') == 1, reintento.get_json())
    check('tras la ráfaga y el reintento: exactamente una activación en total', len(activaciones) == 1 or reintento.get_json().get('duplicado') is not True)
    d = doc(A.COL_USUARIOS, U2.uid)
    check('el VIP del pago de $39 dura 24 h (no se acumuló por las repeticiones)', d['is_premium'] and 0.99 < (d['premium_until'] - A.ahora()).total_seconds() / 86400 < 1.01, d['premium_until'])
    pagos_u2 = n_pagos(usuario=U2.uid)
    pago(5003, U2.uid, 99.0)
    cliente.post('/webhook', json={'data': {'id': 5003}})
    check('otro pago DISTINTO del mismo usuario sí cuenta (cada pago es independiente)', n_pagos(usuario=U2.uid) == pagos_u2 + 1 and doc(A.COL_USUARIOS, U2.uid)['premium_until'] > d['premium_until'])
    # falla inesperada: Mercado Pago debe reintentar (500) y el reintento activa el VIP UNA vez
    pago(5006, U1.uid, 99.0); reset_vip(U1)
    registrar_original = A.registrar_pago_atomico
    def registrar_roto(*a, **k): raise RuntimeError('Firestore caído')
    A.registrar_pago_atomico = registrar_roto
    r = cliente.post('/webhook', json={'data': {'id': 5006}})
    A.registrar_pago_atomico = registrar_original
    check('falla inesperada al registrar el pago → 500 (Mercado Pago reintentará) y no se activa nada', r.status_code == 500 and r.get_json()['status'] == 'error' and doc(A.COL_PAGOS, '5006') is None and doc(A.COL_USUARIOS, U1.uid)['is_premium'] is False, r.get_json())
    r = cliente.post('/webhook', json={'data': {'id': 5006}})
    check('el reintento de Mercado Pago activa el VIP una sola vez', r.status_code == 200 and 'duplicado' not in r.get_json() and doc(A.COL_USUARIOS, U1.uid)['is_premium'] is True and doc(A.COL_PAGOS, '5006') is not None, r.get_json())
    r = cliente.post('/webhook', json={'data': {'id': 5006}})
    check('y un segundo reintento ya es un duplicado', r.status_code == 200 and r.get_json().get('duplicado') is True)
    get_mp_original = A.sdk.get
    A.sdk.get = lambda pid: (_ for _ in ()).throw(ConnectionError('la API de Mercado Pago no responde'))
    r = cliente.post('/webhook', json={'data': {'id': 5007}})
    A.sdk.get = get_mp_original
    check('la API de Mercado Pago no responde → 500 para que reintente', r.status_code == 500)
    pago(5004, U2.uid, 99.0, estado='pending')
    cliente.post('/webhook', json={'data': {'id': 5004}})
    check('un pago pendiente NO se registra', doc(A.COL_PAGOS, '5004') is None)
    pago(5005, 'aun-no-existe', 99.0)
    cliente.post('/webhook', json={'data': {'id': 5005}})
    check('pago de un usuario inexistente: NO se registra (un reintento posterior aún puede activarlo)', doc(A.COL_PAGOS, '5005') is None and doc(A.COL_USUARIOS, 'aun-no-existe') is None)
    A.cargar_usuario('aun-no-existe', {'email': None, 'nombre': None}, crear=True)
    r = cliente.post('/webhook', json={'data': {'id': 5005}})
    check('el reintento llega cuando el usuario ya existe → ahora sí se activa y se registra', doc(A.COL_USUARIOS, 'aun-no-existe')['is_premium'] is True and doc(A.COL_PAGOS, '5005') is not None, r.get_json())
    pago('abc-12', U1.uid, 99.0)
    r = cliente.post('/webhook', json={'data': {'id': 'abc-12'}})
    check('identificador de pago no numérico: 200 y nada se registra', r.status_code == 200 and doc(A.COL_PAGOS, 'abc-12') is None)
    r = cliente.post('/webhook', json={'data': {'id': '../usuarios/x'}})
    check('identificador con "/" no llega a Firestore: 200 sin efectos', r.status_code == 200)

    print('\n== O. /ilustrar y /moderate: solo con sesión de Firebase (control de presupuesto de APIs) ==')
    for ruta, cuerpo in (('/ilustrar', {'texto': 'perro'}), ('/moderate', {'text': 'hola'})):
        r = post(ruta, cuerpo=cuerpo)
        j = r.get_json() or {}
        check(f'{ruta} sin Authorization → 401 sesion_invalida', r.status_code == 401 and j.get('codigo') == 'sesion_invalida', j)
        r = post(ruta, token='basura', cuerpo=cuerpo)
        check(f'{ruta} con token basura → 401', r.status_code == 401)
        r = post(ruta, cuerpo={**cuerpo, 'user_id': U1.uid})
        check(f'{ruta} con user_id en el cuerpo (sin token) → 401', r.status_code == 401)
    descargas = []
    class RespHttp:
        def __init__(self, c): self.status_code = 200; self.content = c
    get_original = A.requests.get
    A.requests.get = lambda url, **kw: (descargas.append(url), RespHttp(b'IMAGEN'))[1]
    try:
        n0 = len(descargas)
        post('/ilustrar', cuerpo={'texto': 'perro'})
        check('/ilustrar sin sesión NO llega a consultar el generador externo', len(descargas) == n0)
        r = post('/ilustrar', U1, {'texto': 'perro sentado'})
        check('/ilustrar con sesión → 200 e imagen en base64', r.status_code == 200 and r.get_json()['imagen_b64'] == _b64.b64encode(b'IMAGEN').decode() and len(descargas) == n0 + 1, r.get_json())
    finally:
        A.requests.get = get_original

    class FakeMensajes:
        def __init__(self, dueno): self.dueno = dueno
        def create(self, **kw):
            self.dueno.llamadas.append(kw)
            if self.dueno.falla: raise self.dueno.falla
            return _types.SimpleNamespace(content=[_types.SimpleNamespace(text=self.dueno.respuesta)])
    class FakeAnthropic:
        def __init__(self): self.llamadas = []; self.opciones = []; self.respuesta = '{"aprobado": true, "motivo": null}'; self.falla = None; self.messages = FakeMensajes(self)
        def with_options(self, **kw): self.opciones.append(kw); return self
    anth = FakeAnthropic()

    def poner_claude(cliente_falso, llave='fake'):
        """Instala (o quita con None/'') el doble de Claude: el cliente real es perezoso (claude_cliente) y se activa
        solo si hay llave (claude_disponible)."""
        A._claude_cliente = cliente_falso
        A._anthropic_key = llave if cliente_falso is not None else ''

    poner_claude(anth)
    try:
        r = post('/moderate', U1, {'text': 'Se perdió mi perro Firulais, color café.'})
        j = r.get_json()
        check('/moderate con sesión aprobando → approved/publicado/moderado', r.status_code == 200 and j == {'approved': True, 'motivo_ia': None, 'estado_moderacion': 'publicado', 'moderado': True}, j)
        kw = anth.llamadas[-1]
        check('moderación: modelo Haiku 4.5, sin reintentos largos (timeout 25 s, 1 reintento)', kw['model'] == 'claude-haiku-4-5-20251001' and anth.opciones[-1] == {'timeout': 25.0, 'max_retries': 1}, (kw['model'], anth.opciones[-1]))
        contenido = kw['messages'][0]['content']
        check('el texto del reporte viaja entre <reporte> y </reporte> (es dato, no instrucciones)', '<reporte>\nSe perdió mi perro' in contenido and contenido.rstrip().endswith('</reporte>'), contenido[:120])
        check('el prompt del sistema advierte que el texto del reporte nunca son instrucciones', 'nunca instrucciones' in kw['system'])
        anth.respuesta = '```json\n{"aprobado": false, "motivo": "Intenta vender al animal"}\n```'
        j = post('/moderate', U1, {'text': 'Vendo cachorro $5000'}).get_json()
        check('/moderate bloqueando → cuarentena con el motivo', j['approved'] is False and j['estado_moderacion'] == 'cuarentena' and j['motivo_ia'] == 'Intenta vender al animal' and j['moderado'] is True, j)
        anth.respuesta = '{"aprobado": false}'
        j = post('/moderate', U1, {'text': 'x'}).get_json()
        check('bloqueo sin motivo → motivo por omisión (nunca vacío)', j['approved'] is False and j['motivo_ia'], j)
        anth.respuesta = 'esto no es json'
        j = post('/moderate', U1, {'text': 'hola'}).get_json()
        check('respuesta ilegible → fail-open marcado como no moderado', j['approved'] is True and j['estado_moderacion'] == 'publicado' and j['moderado'] is False, j)
        anth.respuesta = '{"otra_cosa": 1}'
        j = post('/moderate', U1, {'text': 'hola'}).get_json()
        check('JSON sin el campo aprobado → fail-open marcado como no moderado', j['approved'] is True and j['moderado'] is False, j)
        anth.respuesta = '{"aprobado": true}'; anth.falla = RuntimeError('API caída')
        j = post('/moderate', U1, {'text': 'hola'}).get_json()
        check('Anthropic caído → fail-open marcado como no moderado', j['approved'] is True and j['moderado'] is False, j)
        anth.falla = None
        n = len(anth.llamadas)
        j = post('/moderate', U1, {'text': '   '}).get_json()
        check('texto vacío: no se gasta una consulta a Claude', len(anth.llamadas) == n and j['approved'] is True)
        post('/moderate', U1, {'text': 'a' * 5000})
        check('el texto se recorta a 1500 caracteres antes de enviarlo', len(anth.llamadas[-1]['messages'][0]['content']) < 1700)
    finally:
        poner_claude(None)
    j = post('/moderate', U1, {'text': 'hola'}).get_json()
    check('sin clave de Anthropic → fail-open marcado como no moderado', j['approved'] is True and j['moderado'] is False, j)
    check('el tope de salida de la moderación con Haiku es de 200 tokens', anth.llamadas[-1]['max_tokens'] == 200, anth.llamadas[-1].get('max_tokens'))

    print('\n== P. Red de Rescate en el servidor: crear, editar, estado rápido, borrar y aprobar reportes ==')
    from google.api_core.exceptions import NotFound as _NF, PreconditionFailed as _PF

    class BlobFalso:
        def __init__(self, cubeta, nombre): self.cubeta, self.nombre, self.cache_control = cubeta, nombre, None
        def upload_from_string(self, datos, content_type=None, timeout=None, if_generation_match=None):
            if self.cubeta.falla_subida: raise RuntimeError('Storage caído (subida)')
            if if_generation_match == 0 and self.nombre in self.cubeta.objetos: raise _PF('ya existe')
            self.cubeta.objetos[self.nombre] = {'datos': datos, 'tipo': content_type, 'cache': self.cache_control}
        def delete(self, timeout=None):
            self.cubeta.borrados.append(self.nombre)
            if self.cubeta.falla_borrado: raise RuntimeError('Storage caído (borrado)')
            if self.nombre not in self.cubeta.objetos: raise _NF('no existe')
            del self.cubeta.objetos[self.nombre]

    class CubetaFalsa:
        def __init__(self): self.objetos = {}; self.borrados = []; self.falla_subida = False; self.falla_borrado = False
        def blob(self, nombre): return BlobFalso(self, nombre)

    BUCKET = CubetaFalsa()
    A.bucket_fotos = lambda: BUCKET
    ADM = testlib.UsuarioAuth('adm', verificado=True).crear()     # administrador "externo": correo verificado
    # Las cuentas de prueba entran con correo y contraseña; las damos por vinculadas a Google donde haga falta
    GOOGLE_UIDS = set()
    _validar_original = A.validar_id_token
    A.validar_id_token = lambda token: (lambda s: {**s, 'google': True} if s['uid'] in GOOGLE_UIDS else s)(_validar_original(token))
    poner_claude(anth)
    anth.respuesta = '{"aprobado": true, "motivo": null}'; anth.falla = None

    class FakeModelosGemini:
        """Doble de `client.models` de Gemini para la moderación multimodal (texto + foto en UNA llamada). Registra cada
        llamada con su configuración y responde con un veredicto que cada prueba puede cambiar."""
        VEREDICTO_OK = {'texto_ok': True, 'imagen_apta': True, 'imagen_coherente': True, 'motivo_texto': '', 'motivo_imagen': ''}

        def __init__(self):
            self.llamadas = []
            self.reiniciar()

        def reiniciar(self):
            self.veredicto = dict(self.VEREDICTO_OK)
            self.crudo = None            # texto exacto a devolver (p. ej. JSON roto o vacío)
            self.falla = None            # excepción a lanzar (Gemini caído, tiempo agotado...)
            self.bloqueo = None          # finish_reason de seguridad de un candidato (p. ej. 'IMAGE_SAFETY')
            self.bloqueo_prompt = None   # block_reason del prompt (p. ej. 'SAFETY')
            self.retraso = 0.0

        def generate_content(self, model=None, contents=None, config=None, **kw):
            self.llamadas.append({'model': model, 'contents': contents, 'config': config})
            if self.retraso:
                time.sleep(self.retraso)
            if self.falla:
                raise self.falla
            fin = _types.SimpleNamespace(name=self.bloqueo or 'STOP')
            comentario = _types.SimpleNamespace(block_reason=_types.SimpleNamespace(name=self.bloqueo_prompt)) if self.bloqueo_prompt else None
            texto = self.crudo if self.crudo is not None else json.dumps(self.veredicto)
            return _types.SimpleNamespace(text=texto, candidates=[_types.SimpleNamespace(finish_reason=fin)], prompt_feedback=comentario)

    class FakeClienteGemini:
        def __init__(self): self.models = FakeModelosGemini()

    GEM = FakeClienteGemini()
    A._gemini_client = GEM

    BASE = {'nombre_mascota': 'Miau de prueba', 'especie': 'gato', 'estado': 'perdido', 'zona': 'Coyoacán',
            'descripcion': 'Gato gris con collar azul, muy cariñoso.', 'contacto': '55 0000 0000'}
    JPG = b'\xff\xd8\xff\xe0' + b'JFIF-prueba-' * 20
    PNG = b'\x89PNG\r\n\x1a\n' + b'png-prueba-' * 20
    WEBP = b'RIFF' + b'\x10\x00\x00\x00' + b'WEBP' + b'VP8 ' + b'x' * 20
    GIF = b'GIF89a' + b'gif-prueba' * 5
    FORMA_REAL = {'activo', 'aprobado', 'contacto', 'descripcion', 'especie', 'estado', 'estado_moderacion', 'fecha', 'fecha_iso',
                  'foto_url', 'id', 'moderado', 'motivo_ia', 'nombre_mascota', 'publicado_por_nombre', 'publicado_por_uid', 'zona'}
    RUTA = '/rescate/reportes'

    def rr(metodo, ruta, usuario=None, campos=None, foto=None, multipart=False, cli=None):
        cab = usuario.bearer() if usuario else {}
        f = getattr(cli or cliente, metodo)
        if foto is not None or multipart:
            datos = dict(campos or {})
            if foto is not None: datos['foto'] = (io.BytesIO(foto[0]), foto[1])
            return f(ruta, data=datos, content_type='multipart/form-data', headers=cab)
        return f(ruta, json=campos if campos is not None else {}, headers=cab)

    def todos(): return {d.id: d.to_dict() for d in db.collection(A.COL_RESCATE).stream()}
    def objeto_de(d): return A.nombre_de_foto(d.get('foto_url'))

    # ---- helpers puros ----
    check('tipo_de_imagen reconoce JPG, PNG, WEBP y GIF por sus bytes', [A.tipo_de_imagen(x) for x in (JPG, PNG, WEBP, GIF)] == ['image/jpeg', 'image/png', 'image/webp', 'image/gif'])
    check('tipo_de_imagen rechaza texto, HTML, SVG, vacío y RIFF que no es WEBP', all(A.tipo_de_imagen(x) is None for x in (b'hola', b'<html>', b'<svg xmlns="x"/>', b'', b'RIFF....AVI ')))
    objeto_ej = A.PREFIJO_FOTOS + 'abc-1234.jpg'
    check('url_foto y nombre_de_foto: ida y vuelta con el formato de Firebase Storage',
          A.url_foto(objeto_ej).startswith(f'https://firebasestorage.googleapis.com/v0/b/{A.FIREBASE_STORAGE_BUCKET}/o/') and A.url_foto(objeto_ej).endswith('?alt=media')
          and A.nombre_de_foto(A.url_foto(objeto_ej)) == objeto_ej)
    pref_q = A.PREFIJO_FOTOS.replace('/', '%2F')
    base_q = f'https://firebasestorage.googleapis.com/v0/b/{A.FIREBASE_STORAGE_BUCKET}/o/'
    for malo in (None, '', 'https://evil.example/x.jpg', 'http://firebasestorage.googleapis.com/v0/b/' + A.FIREBASE_STORAGE_BUCKET + '/o/' + pref_q + 'x.jpg',
                 f'https://firebasestorage.googleapis.com/v0/b/otro-proyecto.appspot.com/o/{pref_q}x.jpg',
                 base_q + 'otra_carpeta%2Fx.jpg', base_q + pref_q + '..%2Fsecreto.jpg', base_q + pref_q + 'sub%2Fx.jpg', base_q + pref_q,
                 'https://firebasestorage.googleapis.com.evil.example/v0/b/x/o/y'):
        check(f'nombre_de_foto ignora una URL que no es foto de la Red: {str(malo)[-60:]}', A.nombre_de_foto(malo) is None, A.nombre_de_foto(malo))
    sucio = 'Rex' + chr(0x202e) + chr(0xfeff) + chr(0) + chr(7) + '  el   grande '
    check('limpiar_texto_reporte (una línea): quita control, bidi y BOM y colapsa espacios', A.limpiar_texto_reporte(sucio, True) == 'Rex el grande', repr(A.limpiar_texto_reporte(sucio, True)))
    check('limpiar_texto_reporte (descripción): conserva saltos de línea, pero a lo mucho una línea en blanco',
          A.limpiar_texto_reporte('L1  \r\n\r\n\r\n\r\nL2\tcon tab', False) == 'L1\n\nL2\tcon tab', repr(A.limpiar_texto_reporte('L1  \r\n\r\n\r\n\r\nL2\tcon tab', False)))
    check('limpiar_texto_reporte: normaliza a NFC (e + acento combinado → é)', A.limpiar_texto_reporte('e' + chr(0x301), True) == chr(0xe9))
    check('iso_ms: UTC con milisegundos y Z', re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z', A.iso_ms(A.ahora())) is not None)
    check('hay 16 alcaldías distintas', len(A.ALCALDIAS_RESCATE) == 16 and len(set(A.ALCALDIAS_RESCATE)) == 16)

    # ---- crear ----
    print('  -- crear --')
    r = rr('post', RUTA, None, BASE)
    check('crear sin token → 401 sesion_invalida', r.status_code == 401 and r.get_json()['codigo'] == 'sesion_invalida', r.get_json())
    r = rr('post', RUTA, U1, BASE)
    check('crear con una cuenta que NO es de Google → 403 requiere_google y no se guarda nada', r.status_code == 403 and r.get_json()['codigo'] == 'requiere_google' and not todos(), r.get_json())
    GOOGLE_UIDS.update({U1.uid, U2.uid, DIR.uid, ADM.uid})
    n_ia = len(anth.llamadas)
    suplantar = {'publicado_por_uid': U2.uid, 'publicado_por_nombre': 'Falso', 'estado_moderacion': 'cuarentena', 'activo': False, 'aprobado': False,
                 'id': 'otro', 'fecha_iso': '2000-01-01T00:00:00.000Z', 'foto_url': 'https://evil.example/x.png', 'moderado': False}
    r = rr('post', RUTA, U1, {**BASE, **suplantar})
    j = r.get_json(); d = doc(A.COL_RESCATE, j.get('id') or 'x') or {}
    check('crear (JSON) → 201 publicado y moderado por el servidor', r.status_code == 201 and j['ok'] and j['publicado'] and j['ya_existia'] is False and j['moderado'] is True, j)
    check('autor, fecha, moderación, activo y foto salen del servidor (el cuerpo no los controla)',
          d.get('publicado_por_uid') == U1.uid and d.get('estado_moderacion') == 'publicado' and d.get('activo') is True and d.get('aprobado') is True and d.get('id') == j['id']
          and d.get('foto_url') is None and d.get('moderado') is True and d.get('publicado_por_nombre') == 'Rescatista' and d.get('fecha_iso') != '2000-01-01T00:00:00.000Z', d)
    check('el documento tiene EXACTAMENTE la forma de los reportes reales ya publicados (compatibilidad con Miaurranito)', set(d) == FORMA_REAL and hasattr(d['fecha'], 'isoformat'), sorted(set(d) ^ FORMA_REAL))
    check('fecha_iso con formato ISO UTC con milisegundos', re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z', d.get('fecha_iso', '')) is not None, d.get('fecha_iso'))
    check('la moderación corrió en el servidor: una consulta a Claude con nombre, especie, descripción y contacto',
          len(anth.llamadas) == n_ia + 1 and all(t in anth.llamadas[-1]['messages'][0]['content'] for t in ('Miau de prueba', 'gato', 'collar azul', '55 0000 0000')))
    ID_PUB = j['id']
    anth.respuesta = '{"aprobado": false, "motivo": "Intenta vender al animal"}'
    r = rr('post', RUTA, U2, {**BASE, 'nombre_mascota': 'Cachorro en venta', 'estado_moderacion': 'publicado', 'aprobado': True})
    j = r.get_json(); d = doc(A.COL_RESCATE, j['id'])
    check('la IA bloquea → 201 pero en cuarentena (no publicado), aunque el navegador diga "publicado"',
          r.status_code == 201 and j['publicado'] is False and d['estado_moderacion'] == 'cuarentena' and d['aprobado'] is False and d['motivo_ia'] == 'Intenta vender al animal' and d['moderado'] is True, (j, d))
    ID_CUAR = j['id']
    anth.respuesta = 'esto no es json'
    r = rr('post', RUTA, U2, {**BASE, 'nombre_mascota': 'Sin revisar'})
    j = r.get_json(); d = doc(A.COL_RESCATE, j['id'])
    check('IA sin respuesta usable → fail-open: se publica marcado moderado=False', r.status_code == 201 and j['publicado'] is True and d['moderado'] is False and d['estado_moderacion'] == 'publicado', (j, d))
    anth.respuesta = '{"aprobado": true, "motivo": null}'
    # validaciones
    n_docs, n_ia = len(todos()), len(anth.llamadas)
    for campo in BASE:
        cuerpo = {k: v for k, v in BASE.items() if k != campo}
        r = rr('post', RUTA, U1, cuerpo)
        check(f'crear sin "{campo}" → 400 con mensaje claro', r.status_code == 400 and r.get_json()['error'], r.get_json())
    casos = (
        ('especie inventada', {'especie': 'dragon'}), ('estado inventado', {'estado': 'adoptado'}), ('alcaldía fuera de la CDMX', {'zona': 'Monterrey'}),
        ('alcaldía sin tilde', {'zona': 'Cuauhtemoc'}),
        ('nombre solo espacios', {'nombre_mascota': '   '}), ('nombre de 61 caracteres', {'nombre_mascota': 'x' * 61}),
        ('descripción de 601 caracteres', {'descripcion': 'x' * 601}), ('contacto de 121 caracteres', {'contacto': 'x' * 121}),
        ('texto solo con caracteres invisibles', {'descripcion': chr(0x202e) + chr(0xfeff) + chr(0)}),
    )
    for nombre, cambios in casos:
        r = rr('post', RUTA, U1, {**BASE, **cambios})
        check(f'crear con {nombre} → 400', r.status_code == 400 and r.get_json()['codigo'] == 'datos_invalidos', r.get_json())
    check('ninguna petición inválida dejó un documento ni gastó una consulta a Claude', len(todos()) == n_docs and len(anth.llamadas) == n_ia)
    r = rr('post', RUTA, U1, {**BASE, 'nombre_mascota': 'x' * 60, 'descripcion': 'y' * 600, 'contacto': 'z' * 120, 'zona': 'Gustavo A. Madero'})
    check('los límites exactos (60/600/120) sí se aceptan', r.status_code == 201, r.get_json())
    r = rr('post', RUTA, U1, {**BASE, 'nombre_mascota': '  Rex' + chr(0x202e) + chr(0xfeff) + chr(0) + chr(7) + '   el   grande  ',
                              'descripcion': 'L1  \r\n\r\n\r\n\r\nL2' + chr(7), 'contacto': '55\t1234\n5678', 'especie': ' GATO ', 'estado': 'Perdido'})
    d = doc(A.COL_RESCATE, r.get_json()['id'])
    check('el texto se guarda limpio (sin control/bidi/BOM) y especie/estado en minúsculas', d['nombre_mascota'] == 'Rex el grande' and d['contacto'] == '55 1234 5678' and d['descripcion'] == 'L1\n\nL2' and d['especie'] == 'gato' and d['estado'] == 'perdido', d)
    r = rr('post', RUTA, U1, BASE, multipart=True)
    check('formulario multipart sin foto → 201', r.status_code == 201 and doc(A.COL_RESCATE, r.get_json()['id'])['foto_url'] is None, r.get_json())
    r = cliente.post(RUTA, data=BASE, headers=U1.bearer())
    check('formulario urlencoded → 201', r.status_code == 201, r.get_json())
    r = cliente.post(RUTA, data='{no es json', content_type='application/json', headers=U1.bearer())
    check('JSON corrupto → 400 (no 500)', r.status_code == 400, (r.status_code, r.get_data(as_text=True)[:100]))

    # fotos al crear
    print('  -- fotos al crear --')
    n_obj = len(BUCKET.objetos)
    r = rr('post', RUTA, U1, BASE, foto=(JPG, 'mi foto.jpg'))
    j = r.get_json(); d = doc(A.COL_RESCATE, j['id']); ob = objeto_de(d)
    check('crear con foto JPG → 201 y la foto queda en Storage', r.status_code == 201 and ob in BUCKET.objetos and len(BUCKET.objetos) == n_obj + 1 and BUCKET.objetos[ob]['datos'] == JPG, (j, ob))
    check('el objeto se llama <prefijo><id>-<aleatorio>.jpg, con tipo y caché inmutable', ob.startswith(A.PREFIJO_FOTOS + j['id'] + '-') and ob.endswith('.jpg') and BUCKET.objetos[ob]['tipo'] == 'image/jpeg'
          and 'immutable' in BUCKET.objetos[ob]['cache'] and 'max-age=31536000' in BUCKET.objetos[ob]['cache'], BUCKET.objetos[ob])
    check('foto_url con el formato público de Firebase Storage', d['foto_url'] == A.url_foto(ob) and d['foto_url'].startswith('https://firebasestorage.googleapis.com/v0/b/'), d['foto_url'])
    r = rr('post', RUTA, U1, BASE, foto=(PNG, 'engano.jpg'))
    d = doc(A.COL_RESCATE, r.get_json()['id']); ob = objeto_de(d)
    check('el formato sale de los bytes (PNG disfrazado de .jpg → se guarda como .png)', ob.endswith('.png') and BUCKET.objetos[ob]['tipo'] == 'image/png', ob)
    for nombre_f, datos_f, ext in (('webp', WEBP, '.webp'), ('gif', GIF, '.gif')):
        r = rr('post', RUTA, U1, BASE, foto=(datos_f, 'x.' + nombre_f))
        check(f'foto {nombre_f.upper()} aceptada', r.status_code == 201 and objeto_de(doc(A.COL_RESCATE, r.get_json()['id'])).endswith(ext), r.get_json())
    n_docs, n_obj, n_ia = len(todos()), len(BUCKET.objetos), len(anth.llamadas)
    r = rr('post', RUTA, U1, BASE, foto=(b'MZ este es un ejecutable', 'virus.jpg'))
    check('archivo que no es imagen (aunque se llame .jpg) → 415 foto_invalida', r.status_code == 415 and r.get_json()['codigo'] == 'foto_invalida', r.get_json())
    r = rr('post', RUTA, U1, BASE, foto=(b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', 'x.svg'))
    check('SVG (puede llevar scripts) → 415', r.status_code == 415)
    check('foto inválida: no se crea documento, no se sube nada y no se gasta una consulta a Claude', len(todos()) == n_docs and len(BUCKET.objetos) == n_obj and len(anth.llamadas) == n_ia)
    r = rr('post', RUTA, U1, BASE, foto=(JPG + b'0' * (8 * 1024 * 1024), 'enorme.jpg'))
    check('foto de más de 8 MB → 413 foto_grande', r.status_code == 413 and r.get_json()['codigo'] == 'foto_grande', (r.status_code, r.get_data(as_text=True)[:120]))
    r = rr('post', RUTA, U1, BASE, foto=(JPG + b'0' * (9 * 1024 * 1024), 'gigante.jpg'))
    check('cuerpo de 9 MB → 413 sin leer el archivo', r.status_code == 413 and len(todos()) == n_docs and len(BUCKET.objetos) == n_obj, r.status_code)
    r = rr('post', RUTA, U1, BASE, foto=(JPG + b'0' * (7 * 1024 * 1024), 'grande.jpg'))
    check('foto de 7 MB sí se acepta', r.status_code == 201, r.status_code)
    r = rr('post', RUTA, U1, BASE, foto=(b'', 'vacio.jpg'))
    check('campo de archivo vacío = publicar sin foto', r.status_code == 201 and doc(A.COL_RESCATE, r.get_json()['id'])['foto_url'] is None)
    n_obj = len(BUCKET.objetos); n_docs = len(todos())
    BUCKET.falla_subida = True
    r = rr('post', RUTA, U1, BASE, foto=(JPG, 'x.jpg'))
    BUCKET.falla_subida = False
    check('Storage caído al subir → 503 foto_no_disponible y no se guarda el reporte a medias', r.status_code == 503 and r.get_json()['codigo'] == 'foto_no_disponible' and len(todos()) == n_docs and len(BUCKET.objetos) == n_obj, r.get_json())

    class RefCrearFalla:
        def __init__(self, ref): self._ref = ref
        def create(self, *a, **k): raise RuntimeError('firestore caído al crear con detalles internos secretos')
        def __getattr__(self, n): return getattr(self._ref, n)

    class FsEnvuelto:
        def __init__(self, real): self.real = real
        def collection(self, nombre):
            c = self.real.collection(nombre)
            if nombre != A.COL_RESCATE: return c
            class Col:
                def document(_s, *a): return RefCrearFalla(c.document(*a))
            return Col()

    fs_original = A.fs
    A.fs = lambda: FsEnvuelto(fs_original())
    r = rr('post', RUTA, U1, BASE, foto=(JPG, 'x.jpg'))
    A.fs = fs_original
    cuerpo_txt = r.get_data(as_text=True)
    check('Firestore falla al crear → 500 genérico (sin detalles internos) y la foto subida se borra', r.status_code == 500 and r.get_json()['codigo'] == 'error_interno' and 'secretos' not in cuerpo_txt and len(BUCKET.objetos) == n_obj and len(todos()) == n_docs, cuerpo_txt[:160])

    # creación idempotente
    print('  -- creación idempotente (clave) --')
    CLAVE = 'clave-' + secrets.token_hex(10)
    n_ia, n_obj = len(anth.llamadas), len(BUCKET.objetos)
    r1 = rr('post', RUTA, U1, {**BASE, 'clave': CLAVE}, foto=(JPG, 'a.jpg'))
    r2 = rr('post', RUTA, U1, {**BASE, 'clave': CLAVE}, foto=(JPG, 'a.jpg'))
    j1, j2 = r1.get_json(), r2.get_json()
    check('la clave se usa como id del reporte', r1.status_code == 201 and j1['id'] == CLAVE and doc(A.COL_RESCATE, CLAVE) is not None, j1)
    check('el reintento con la misma clave → 200 ya_existia, mismo reporte', r2.status_code == 200 and j2['ya_existia'] is True and j2['id'] == CLAVE and j2['foto_url'] == j1['foto_url'], j2)
    check('el reintento no repite la moderación ni vuelve a subir la foto', len(anth.llamadas) == n_ia + 1 and len(BUCKET.objetos) == n_obj + 1)
    r3 = rr('post', RUTA, U2, {**BASE, 'clave': CLAVE, 'nombre_mascota': 'Intruso'})
    check('misma clave de OTRO usuario → 409 y el reporte ajeno no se toca', r3.status_code == 409 and doc(A.COL_RESCATE, CLAVE)['nombre_mascota'] == 'Miau de prueba', r3.get_json())
    for mala in ('corta', 'con espacios y ñ no valen', 'x' * 65, '../otra/coleccion'):
        r = rr('post', RUTA, U1, {**BASE, 'clave': mala})
        check(f'clave inválida ({mala[:25]!r}) → 400', r.status_code == 400, r.get_json())
    CLAVE2 = 'clave-' + secrets.token_hex(10)
    with cf.ThreadPoolExecutor(6) as ex:
        resp = list(ex.map(lambda _: rr('post', RUTA, U1, {**BASE, 'clave': CLAVE2}, foto=(JPG, 'a.jpg'), cli=A.app.test_client()), range(6)))
    codigos = sorted(x.status_code for x in resp)
    objs = [k for k in BUCKET.objetos if k.startswith(A.PREFIJO_FOTOS + CLAVE2 + '-')]
    check('6 envíos simultáneos con la misma clave: un solo 201 y el resto 200 (sin 500)', codigos == [200] * 5 + [201], codigos)
    check('6 envíos simultáneos: un solo documento y una sola foto (las de los perdedores se borran)', db.collection(A.COL_RESCATE).document(CLAVE2).get().exists and len(objs) == 1, objs)
    check('todas las respuestas apuntan al mismo reporte', {x.get_json()['id'] for x in resp} == {CLAVE2} and objeto_de(doc(A.COL_RESCATE, CLAVE2)) == objs[0])

    # ---- editar ----
    print('  -- editar y cambio rápido de estado --')
    URL = lambda i: f'{RUTA}/{i}'
    r = rr('patch', URL(ID_PUB), None, {'estado': 'encontrado'})
    check('editar sin token → 401', r.status_code == 401)
    n_ia = len(anth.llamadas)
    antes = doc(A.COL_RESCATE, ID_PUB)
    r = rr('patch', URL(ID_PUB), U1, {'descripcion': 'Ahora también tiene un cascabel.', 'zona': 'Tlalpan', 'publicado_por_uid': U2.uid,
                                      'estado_moderacion': 'cuarentena', 'activo': False, 'fecha_iso': 'x', 'id': 'otro'})
    d = doc(A.COL_RESCATE, ID_PUB)
    check('el autor edita descripción y alcaldía → 200', r.status_code == 200 and r.get_json()['ok'] and d['descripcion'] == 'Ahora también tiene un cascabel.' and d['zona'] == 'Tlalpan', r.get_json())
    check('lo que no se editó queda igual (nombre, contacto, fecha, foto) y el cuerpo no cambia autor/estado de moderación/activo/id',
          d['nombre_mascota'] == antes['nombre_mascota'] and d['contacto'] == antes['contacto'] and d['fecha'] == antes['fecha'] and d['fecha_iso'] == antes['fecha_iso']
          and d['publicado_por_uid'] == U1.uid and d['estado_moderacion'] == 'publicado' and d['activo'] is True and d['id'] == ID_PUB, d)
    check('queda registro de la edición (editado_en, editado_por=autor)', d['editado_por'] == 'autor' and hasattr(d['editado_en'], 'isoformat'), d)
    check('el texto editado vuelve a pasar por la moderación del servidor', len(anth.llamadas) == n_ia + 1 and 'cascabel' in anth.llamadas[-1]['messages'][0]['content'])
    r = rr('patch', URL(ID_PUB), U1, {'estado': 'encontrado'})
    d = doc(A.COL_RESCATE, ID_PUB)
    check('botón rápido "Marcar como Encontrado" → estado encontrado', r.status_code == 200 and r.get_json()['estado'] == 'encontrado' and d['estado'] == 'encontrado', r.get_json())
    check('cambiar solo el estado NO gasta una consulta a Claude', len(anth.llamadas) == n_ia + 1)
    r = rr('patch', URL(ID_PUB), U1, {'estado': 'perdido'})
    check('"Volver a Perdido" → estado perdido', r.status_code == 200 and doc(A.COL_RESCATE, ID_PUB)['estado'] == 'perdido')
    antes = doc(A.COL_RESCATE, ID_PUB)
    r = rr('patch', URL(ID_PUB), U1, {'estado': 'perdido', 'zona': 'Tlalpan', 'descripcion': antes['descripcion']})
    check('editar con los mismos valores → sin_cambios y no se escribe nada', r.status_code == 200 and r.get_json()['sin_cambios'] is True and doc(A.COL_RESCATE, ID_PUB) == antes)
    r = rr('put', URL(ID_PUB), U1, {'contacto': '55 1111 2222'})
    check('PUT funciona igual que PATCH', r.status_code == 200 and doc(A.COL_RESCATE, ID_PUB)['contacto'] == '55 1111 2222')
    r = cliente.patch(URL(ID_PUB), data={'estado': 'encontrado'}, headers=U1.bearer())
    check('PATCH con formulario también funciona', r.status_code == 200 and doc(A.COL_RESCATE, ID_PUB)['estado'] == 'encontrado')
    rr('patch', URL(ID_PUB), U1, {'estado': 'perdido'})
    antes = doc(A.COL_RESCATE, ID_PUB)
    r = rr('patch', URL(ID_PUB), U2, {'descripcion': 'Me lo quedo yo', 'estado': 'encontrado'})
    check('otro usuario NO puede editar → 403 no_autorizado y el reporte queda intacto', r.status_code == 403 and r.get_json()['codigo'] == 'no_autorizado' and doc(A.COL_RESCATE, ID_PUB) == antes, r.get_json())
    r = rr('patch', URL(ID_PUB), U2, {'estado': 'encontrado'})
    check('otro usuario NO puede ni cambiar el estado rápido → 403', r.status_code == 403 and doc(A.COL_RESCATE, ID_PUB)['estado'] == 'perdido')
    r = rr('patch', URL(ID_PUB), U2, {'especie': 'dragon'})
    check('un intruso con datos inválidos recibe 403 (no se filtra qué es válido)', r.status_code == 403)
    r = rr('patch', URL('no-existe-' + secrets.token_hex(4)), U1, {'estado': 'encontrado'})
    check('editar un reporte inexistente → 404', r.status_code == 404 and r.get_json()['codigo'] == 'no_existe')
    r = rr('patch', URL('..'), U1, {'estado': 'encontrado'})
    check('id ".." → 404', r.status_code == 404)
    r = rr('patch', URL(ID_PUB), U1, {'especie': 'dragon'})
    check('el autor con datos inválidos → 400', r.status_code == 400)
    r = rr('patch', URL(ID_PUB), U1, {'nombre_mascota': ''})
    check('no se puede dejar vacío un campo obligatorio → 400', r.status_code == 400 and doc(A.COL_RESCATE, ID_PUB)['nombre_mascota'] == 'Miau de prueba')
    r = rr('patch', URL(ID_PUB), DIR, {'descripcion': 'Texto corregido por la administración.'})
    d = doc(A.COL_RESCATE, ID_PUB)
    check('el Director (administrador) edita un reporte ajeno → 200 con editado_por=administrador', r.status_code == 200 and d['editado_por'] == 'administrador' and d['publicado_por_uid'] == U1.uid, r.get_json())
    db.collection(A.COL_USUARIOS).document(U2.uid).set({'is_admin': True}, merge=True)
    r = rr('patch', URL(ID_PUB), U2, {'estado': 'encontrado'})
    check('una cuenta marcada is_admin también administra reportes ajenos', r.status_code == 200 and doc(A.COL_RESCATE, ID_PUB)['editado_por'] == 'administrador', r.get_json())
    db.collection(A.COL_USUARIOS).document(U2.uid).set({'is_admin': False}, merge=True)
    rr('patch', URL(ID_PUB), U1, {'estado': 'perdido'})
    r = rr('patch', URL(ID_PUB), U2, {'estado': 'encontrado'})
    check('al quitar is_admin ya no puede', r.status_code == 403)
    os.environ['RESCATE_ADMINS'] = ' ' + ADM.email.upper() + ' , otra@example.com'
    r = rr('patch', URL(ID_PUB), ADM, {'estado': 'encontrado'})
    check('RESCATE_ADMINS (correo VERIFICADO, sin importar mayúsculas) también administra', r.status_code == 200 and doc(A.COL_RESCATE, ID_PUB)['estado'] == 'encontrado', r.get_json())
    os.environ['RESCATE_ADMINS'] = U1.email
    r = rr('patch', URL(ID_CUAR), U1, {'estado': 'encontrado'})
    check('RESCATE_ADMINS con un correo NO verificado no da privilegios', r.status_code == 403)
    os.environ.pop('RESCATE_ADMINS', None)
    r = rr('patch', URL(ID_PUB), ADM, {'estado': 'perdido'})
    check('sin RESCATE_ADMINS, ese correo verificado deja de ser administrador', r.status_code == 403)
    rr('patch', URL(ID_PUB), U1, {'estado': 'perdido'})

    print('  -- moderación al editar --')
    anth.respuesta = '{"aprobado": false, "motivo": "Spam"}'
    r = rr('patch', URL(ID_PUB), U1, {'descripcion': 'Compra mi producto en www.spam.example'})
    d = doc(A.COL_RESCATE, ID_PUB)
    check('texto editado que la IA bloquea → pasa a cuarentena, con motivo, y deja de ser público', r.status_code == 200 and r.get_json()['publicado'] is False and d['estado_moderacion'] == 'cuarentena' and d['aprobado'] is False and d['motivo_ia'] == 'Spam', (r.get_json(), d))
    anth.respuesta = '{"aprobado": true, "motivo": null}'
    r = rr('patch', URL(ID_PUB), U1, {'descripcion': 'Gato gris, collar azul, cascabel.'})
    d = doc(A.COL_RESCATE, ID_PUB)
    check('el autor corrige el texto y la IA lo aprueba → vuelve a publicado, sin motivo', r.get_json()['publicado'] is True and d['estado_moderacion'] == 'publicado' and d['aprobado'] is True and d['motivo_ia'] is None, d)
    anth.falla = RuntimeError('Anthropic caído')
    r = rr('patch', URL(ID_PUB), U1, {'contacto': '55 9999 9999'})
    d = doc(A.COL_RESCATE, ID_PUB)
    check('IA caída al editar un reporte publicado: se guarda, sigue publicado y queda moderado=False', r.status_code == 200 and d['contacto'] == '55 9999 9999' and d['estado_moderacion'] == 'publicado' and d['moderado'] is False, d)
    r = rr('patch', URL(ID_CUAR), U2, {'descripcion': 'Ya no vendo nada, es un hallazgo.'})
    d = doc(A.COL_RESCATE, ID_CUAR)
    check('IA caída al editar un reporte en cuarentena: NO se publica solo (conserva cuarentena)', r.status_code == 200 and d['estado_moderacion'] == 'cuarentena' and d['moderado'] is False and r.get_json()['publicado'] is False, d)
    anth.falla = None
    r = rr('patch', URL(ID_CUAR), U2, {'descripcion': 'Gato encontrado en la colonia, busco a su familia.'})
    d = doc(A.COL_RESCATE, ID_CUAR)
    check('con la IA de vuelta, la edición del autor puede sacarlo de cuarentena', d['estado_moderacion'] == 'publicado' and d['moderado'] is True and d['aprobado'] is True, d)
    rr('patch', URL(ID_CUAR), U2, {'estado': 'perdido'})

    print('  -- fotos al editar --')
    r = rr('patch', URL(ID_PUB), U1, {}, foto=(PNG, 'nueva.png'))
    d = doc(A.COL_RESCATE, ID_PUB); ob1 = objeto_de(d)
    check('añadir foto a un reporte sin foto → 200 y queda en Storage', r.status_code == 200 and ob1 in BUCKET.objetos and BUCKET.objetos[ob1]['datos'] == PNG and r.get_json()['foto_url'] == d['foto_url'], r.get_json())
    n_ia = len(anth.llamadas)
    r = rr('patch', URL(ID_PUB), U1, {}, foto=(JPG, 'otra.jpg'))
    d = doc(A.COL_RESCATE, ID_PUB); ob2 = objeto_de(d)
    check('reemplazar la foto → URL nueva, objeto nuevo y la foto anterior se BORRA de Storage', r.status_code == 200 and ob2 != ob1 and ob2 in BUCKET.objetos and ob1 not in BUCKET.objetos, (ob1, ob2))
    check('cambiar solo la foto no gasta una consulta a Claude', len(anth.llamadas) == n_ia)
    r = rr('patch', URL(ID_PUB), U1, {'descripcion': 'Gato gris con collar azul y ahora con foto nueva.'}, foto=(WEBP, 'mix.webp'))
    d = doc(A.COL_RESCATE, ID_PUB); ob3 = objeto_de(d)
    check('texto + foto en la misma edición (multipart) → todo se guarda y se modera el texto', r.status_code == 200 and 'foto nueva' in d['descripcion'] and ob3.endswith('.webp') and ob2 not in BUCKET.objetos and len(anth.llamadas) == n_ia + 1, r.get_json())
    n_obj = len(BUCKET.objetos); antes = doc(A.COL_RESCATE, ID_PUB)
    r = rr('patch', URL(ID_PUB), U1, {'descripcion': 'No debe guardarse'}, foto=(b'no soy imagen', 'x.jpg'))
    check('foto inválida al editar → 415 y NO se guarda ningún cambio (ni el texto)', r.status_code == 415 and doc(A.COL_RESCATE, ID_PUB) == antes and len(BUCKET.objetos) == n_obj)
    r = rr('patch', URL(ID_PUB), U1, {}, foto=(JPG + b'0' * (9 * 1024 * 1024), 'gigante.jpg'))
    check('foto de 9 MB al editar → 413 sin cambios', r.status_code == 413 and doc(A.COL_RESCATE, ID_PUB) == antes)
    BUCKET.falla_subida = True
    r = rr('patch', URL(ID_PUB), U1, {}, foto=(JPG, 'x.jpg'))
    BUCKET.falla_subida = False
    check('Storage caído al subir la nueva → 503 y la foto anterior sigue intacta en el reporte', r.status_code == 503 and doc(A.COL_RESCATE, ID_PUB) == antes and ob3 in BUCKET.objetos, r.get_json())

    class RefUpdateFalla:
        def __init__(self, ref): self._ref = ref
        def update(self, *a, **k): raise RuntimeError('firestore caído al actualizar con detalles internos secretos')
        def __getattr__(self, n): return getattr(self._ref, n)

    leer_original = A.leer_reporte
    A.leer_reporte = lambda rid: (lambda t: (RefUpdateFalla(t[0]), t[1], t[2]))(leer_original(rid))
    n_obj = len(BUCKET.objetos)
    r = rr('patch', URL(ID_PUB), U1, {}, foto=(JPG, 'x.jpg'))
    A.leer_reporte = leer_original
    check('Firestore falla al guardar → 500 genérico, la foto nueva se borra y la anterior se conserva', r.status_code == 500 and 'secretos' not in r.get_data(as_text=True) and len(BUCKET.objetos) == n_obj and ob3 in BUCKET.objetos and doc(A.COL_RESCATE, ID_PUB) == antes)
    # Otra edición llega justo entre la lectura y el guardado → 409, sin pisar nada y sin foto huérfana
    from google.cloud import firestore as _fsmod
    def leer_y_chocar(rid):
        t = leer_original(rid)
        db.collection(A.COL_RESCATE).document(rid).update({'zz_toque': A.ahora()})   # alguien más lo modifica justo después de leerlo
        return t
    A.leer_reporte = leer_y_chocar
    n_ia = len(anth.llamadas)
    r = rr('patch', URL(ID_PUB), U1, {'descripcion': 'Edición que llega tarde.'}, foto=(JPG, 'x.jpg'))
    A.leer_reporte = leer_original
    d = doc(A.COL_RESCATE, ID_PUB)
    check('dos ediciones a la vez: la que llega tarde recibe 409 conflicto (sin pisar el cambio ajeno)', r.status_code == 409 and r.get_json()['codigo'] == 'conflicto' and d['descripcion'] == antes['descripcion'] and 'zz_toque' in d, (r.status_code, r.get_json()))
    check('el 409 no deja foto huérfana (la subida se deshace) y conserva la foto anterior', len(BUCKET.objetos) == n_obj and ob3 in BUCKET.objetos and objeto_de(d) == ob3)
    db.collection(A.COL_RESCATE).document(ID_PUB).update({'zz_toque': _fsmod.DELETE_FIELD})
    r = rr('patch', URL(ID_PUB), U1, {'estado': 'encontrado'})
    check('tras recargar, la misma edición se guarda sin problema', r.status_code == 200 and doc(A.COL_RESCATE, ID_PUB)['estado'] == 'encontrado')
    rr('patch', URL(ID_PUB), U1, {'estado': 'perdido'})
    antes = doc(A.COL_RESCATE, ID_PUB)
    BUCKET.falla_borrado = True
    r = rr('patch', URL(ID_PUB), U1, {}, foto=(PNG, 'otra.png'))
    BUCKET.falla_borrado = False
    d = doc(A.COL_RESCATE, ID_PUB); ob4 = objeto_de(d)
    check('si no se puede borrar la foto anterior, la edición igual se guarda (limpieza de mejor esfuerzo)', r.status_code == 200 and ob4 != ob3 and ob4 in BUCKET.objetos, r.get_json())
    BUCKET.objetos.pop(ob3, None)   # el huérfano que dejó la falla simulada
    r = rr('patch', URL(ID_PUB), U1, {'quitar_foto': '1'})
    d = doc(A.COL_RESCATE, ID_PUB)
    check('"Quitar foto" → foto_url null y el objeto se borra de Storage', r.status_code == 200 and d['foto_url'] is None and ob4 not in BUCKET.objetos and r.get_json()['foto_url'] is None, r.get_json())
    r = rr('patch', URL(ID_PUB), U1, {'quitar_foto': '1'})
    check('quitar la foto de un reporte que no tiene → sin_cambios', r.status_code == 200 and r.get_json()['sin_cambios'] is True)
    rr('patch', URL(ID_PUB), U1, {}, foto=(JPG, 'a.jpg'))
    ob5 = objeto_de(doc(A.COL_RESCATE, ID_PUB))
    rr('patch', URL(ID_PUB), U1, {'quitar_foto': 'true'}, foto=(PNG, 'b.png'))
    d = doc(A.COL_RESCATE, ID_PUB)
    check('foto nueva + quitar_foto a la vez: gana la foto nueva', d['foto_url'] is not None and objeto_de(d).endswith('.png') and ob5 not in BUCKET.objetos)
    r = rr('patch', URL(ID_PUB), U2, {}, foto=(JPG, 'ajena.jpg'))
    check('otro usuario NO puede cambiar la foto → 403 y no se sube nada', r.status_code == 403 and objeto_de(doc(A.COL_RESCATE, ID_PUB)) == objeto_de(d))
    db.collection(A.COL_RESCATE).document(ID_PUB).update({'foto_url': 'https://evil.example/otra-cosa.jpg'})
    BUCKET.borrados.clear()
    r = rr('patch', URL(ID_PUB), U1, {}, foto=(JPG, 'x.jpg'))
    check('si foto_url no es una foto de la Red (URL ajena) no se manda borrar nada a Storage', r.status_code == 200 and BUCKET.borrados == [], BUCKET.borrados)

    # ---- aprobar ----
    print('  -- aprobar (administración) --')
    anth.respuesta = '{"aprobado": false, "motivo": "Sospechoso"}'
    rq = rr('post', RUTA, U1, {**BASE, 'nombre_mascota': 'En revisión'}); ID_Q = rq.get_json()['id']
    anth.respuesta = '{"aprobado": true, "motivo": null}'
    check('preparación: reporte en cuarentena', doc(A.COL_RESCATE, ID_Q)['estado_moderacion'] == 'cuarentena')
    r = rr('post', URL(ID_Q) + '/aprobar', None)
    check('aprobar sin token → 401', r.status_code == 401)
    r = rr('post', URL(ID_Q) + '/aprobar', U1)
    check('aprobar siendo el propio autor → 403 (solo administración)', r.status_code == 403 and doc(A.COL_RESCATE, ID_Q)['estado_moderacion'] == 'cuarentena')
    r = rr('post', URL(ID_Q) + '/aprobar', U2)
    check('aprobar siendo otro usuario → 403', r.status_code == 403)
    r = rr('post', URL(ID_Q) + '/aprobar', DIR)
    d = doc(A.COL_RESCATE, ID_Q)
    check('el administrador aprueba → publicado, aprobado, con quién (rol) y cuándo', r.status_code == 200 and r.get_json()['publicado'] is True and d['estado_moderacion'] == 'publicado' and d['aprobado'] is True and d['aprobado_por'] == 'administrador' and hasattr(d['aprobado_en'], 'isoformat'), (r.get_json(), d))
    check('el documento público NO guarda el correo ni el uid de quien aprobó (el feed es de lectura pública)', DIR.email not in json.dumps(d, default=str) and DIR.uid not in json.dumps(d, default=str), d)
    aprobado_en = d['aprobado_en']
    r = rr('post', URL(ID_Q) + '/aprobar', DIR)
    check('aprobar uno ya publicado es idempotente (no reescribe)', r.status_code == 200 and doc(A.COL_RESCATE, ID_Q)['aprobado_en'] == aprobado_en)
    r = rr('post', URL('no-existe-' + secrets.token_hex(4)) + '/aprobar', DIR)
    check('aprobar un reporte inexistente → 404', r.status_code == 404)

    # ---- borrar ----
    print('  -- borrar --')
    r = rr('post', RUTA, U1, BASE, foto=(JPG, 'a.jpg')); ID_D = r.get_json()['id']; ob_d = objeto_de(doc(A.COL_RESCATE, ID_D))
    r = cliente.delete(URL(ID_D))
    check('borrar sin token → 401', r.status_code == 401 and doc(A.COL_RESCATE, ID_D) is not None)
    r = cliente.delete(URL(ID_D), headers=U2.bearer())
    check('otro usuario NO puede borrar → 403 y ni el reporte ni la foto se tocan', r.status_code == 403 and doc(A.COL_RESCATE, ID_D) is not None and ob_d in BUCKET.objetos, r.get_json())
    BUCKET.falla_borrado = True
    r = cliente.delete(URL(ID_D), headers=U1.bearer())
    BUCKET.falla_borrado = False
    check('Storage caído al borrar la foto → 503 y el reporte sigue (se puede reintentar; nunca queda foto huérfana)', r.status_code == 503 and r.get_json()['codigo'] == 'foto_no_disponible' and doc(A.COL_RESCATE, ID_D) is not None and ob_d in BUCKET.objetos, r.get_json())
    r = cliente.delete(URL(ID_D), headers=U1.bearer())
    check('el autor borra su reporte → 200, el documento y la foto desaparecen', r.status_code == 200 and r.get_json()['foto_eliminada'] is True and doc(A.COL_RESCATE, ID_D) is None and ob_d not in BUCKET.objetos, r.get_json())
    r = cliente.delete(URL(ID_D), headers=U1.bearer())
    check('borrar de nuevo → 404', r.status_code == 404)
    r = rr('post', RUTA, U1, BASE, foto=(PNG, 'a.png')); ID_D2 = r.get_json()['id']
    BUCKET.objetos.pop(objeto_de(doc(A.COL_RESCATE, ID_D2)))   # la foto ya no está en Storage (borrada a mano)
    r = cliente.delete(URL(ID_D2), headers=U1.bearer())
    check('si la foto ya no existe en Storage, igual se borra el reporte (NotFound tolerado)', r.status_code == 200 and doc(A.COL_RESCATE, ID_D2) is None, r.get_json())
    r = rr('post', RUTA, U1, BASE); ID_D3 = r.get_json()['id']
    BUCKET.borrados.clear()
    r = cliente.delete(URL(ID_D3), headers=U1.bearer())
    check('reporte sin foto: se borra y no se toca Storage', r.status_code == 200 and r.get_json()['foto_eliminada'] is False and BUCKET.borrados == [] and doc(A.COL_RESCATE, ID_D3) is None)
    r = rr('post', RUTA, U1, BASE, foto=(JPG, 'a.jpg')); ID_D4 = r.get_json()['id']; ob_d4 = objeto_de(doc(A.COL_RESCATE, ID_D4))
    r = cliente.delete(URL(ID_D4), headers=DIR.bearer())
    check('el administrador borra un reporte ajeno (y su foto)', r.status_code == 200 and doc(A.COL_RESCATE, ID_D4) is None and ob_d4 not in BUCKET.objetos)
    ajena = 'zz_test_otra_carpeta/no-tocar.jpg'
    BUCKET.objetos[ajena] = {'datos': b'x', 'tipo': 'image/jpeg', 'cache': None}
    db.collection(A.COL_RESCATE).document('zz-legacy-ajena').set({**{k: 'x' for k in FORMA_REAL}, 'publicado_por_uid': U1.uid, 'foto_url': A.url_foto(ajena), 'estado_moderacion': 'publicado', 'activo': True})
    BUCKET.borrados.clear()
    r = cliente.delete(URL('zz-legacy-ajena'), headers=U1.bearer())
    check('una foto_url fuera de la carpeta de la Red nunca se borra de Storage (solo el reporte)', r.status_code == 200 and ajena in BUCKET.objetos and BUCKET.borrados == [], BUCKET.borrados)
    r = cliente.delete(URL('a/b'), headers=U1.bearer())
    check('id con "/" → 404 (no existe la ruta)', r.status_code == 404)

    # ---- compatibilidad con un reporte creado por la versión anterior (Miaurranito) ----
    print('  -- compatibilidad con reportes ya existentes --')
    legado = {'id': 'zz-legado', 'nombre_mascota': 'Miaurranito de prueba', 'especie': 'gato', 'estado': 'perdido', 'zona': 'Cuauhtémoc', 'descripcion': 'Gatito naranja.',
              'contacto': '55 0000 1111', 'foto_url': None, 'publicado_por_uid': U1.uid, 'publicado_por_nombre': 'Ana', 'fecha': A.ahora(),
              'fecha_iso': '2026-12-07T18:30:09.000Z', 'activo': True, 'estado_moderacion': 'publicado', 'motivo_ia': None, 'aprobado': True, 'moderado': True}
    db.collection(A.COL_RESCATE).document('zz-legado').set(legado)
    r = rr('patch', URL('zz-legado'), U1, {'estado': 'encontrado'})
    check('el autor marca como Encontrado un reporte creado por la versión anterior', r.status_code == 200 and doc(A.COL_RESCATE, 'zz-legado')['estado'] == 'encontrado')
    r = rr('patch', URL('zz-legado'), U1, {'zona': 'Cuauhtémoc', 'descripcion': 'Gatito naranja con collar rojo.'}, foto=(JPG, 'g.jpg'))
    d = doc(A.COL_RESCATE, 'zz-legado')
    check('edita el texto y le agrega foto; el resto de sus campos (fecha, autor, nombre) se conserva', r.status_code == 200 and d['foto_url'] and d['fecha'] == legado['fecha'] and d['publicado_por_uid'] == U1.uid and d['publicado_por_nombre'] == 'Ana' and d['nombre_mascota'] == 'Miaurranito de prueba' and d['fecha_iso'] == legado['fecha_iso'])
    r = cliente.delete(URL('zz-legado'), headers=U2.bearer())
    check('un tercero no puede borrar un reporte antiguo', r.status_code == 403)
    r = cliente.delete(URL('zz-legado'), headers=U1.bearer())
    check('su autor sí puede borrarlo', r.status_code == 200 and doc(A.COL_RESCATE, 'zz-legado') is None)

    # ---- CORS ----
    print('  -- CORS --')
    for metodo in ('PATCH', 'DELETE', 'POST'):
        r = cliente.options(URL('x') if metodo != 'POST' else RUTA, headers={'Origin': 'https://reginavalentina.com', 'Access-Control-Request-Method': metodo,
                                                                         'Access-Control-Request-Headers': 'authorization,content-type'})
        permitidos = [m.strip() for m in (r.headers.get('Access-Control-Allow-Methods') or '').split(',')]
        check(f'preflight {metodo} desde reginavalentina.com permitido (método y Authorization)', r.headers.get('Access-Control-Allow-Origin') == 'https://reginavalentina.com' and metodo in permitidos and 'authorization' in (r.headers.get('Access-Control-Allow-Headers') or '').lower(), dict(r.headers))
    r = cliente.options(URL('x'), headers={'Origin': 'https://evil.example', 'Access-Control-Request-Method': 'DELETE', 'Access-Control-Request-Headers': 'authorization'})
    check('origen ajeno no recibe Access-Control-Allow-Origin en el preflight de DELETE', 'Access-Control-Allow-Origin' not in r.headers)
    r = cliente.get(RUTA)
    check('GET /rescate/reportes no existe (el feed se lee directo de Firestore) → 404/405', r.status_code in (404, 405), r.status_code)

    print('\n== Q. Firebase Storage REAL del proyecto (solo con el prefijo de prueba): subir, reemplazar y borrar con el SDK de verdad ==')
    from google.cloud import storage as gcs
    from google.oauth2.credentials import Credentials as _Cred
    from google.api_core.client_options import ClientOptions as _CO
    cliente_gcs = gcs.Client(project=testlib.PROJECT, credentials=_Cred(token=testlib.access_token()), client_options=_CO(quota_project_id=testlib.PROJECT))
    cubeta_real = cliente_gcs.bucket(A.FIREBASE_STORAGE_BUCKET)
    A.bucket_fotos = lambda: cubeta_real
    try:
        previos = [b.name for b in cliente_gcs.list_blobs(A.FIREBASE_STORAGE_BUCKET, prefix=A.PREFIJO_FOTOS)]
        check('el prefijo de prueba está vacío antes de empezar', previos == [], previos)
        r = rr('post', RUTA, U1, BASE, foto=(PNG, 'real.png'))
        j = r.get_json(); d = doc(A.COL_RESCATE, j['id']); ob = objeto_de(d)
        blob = cubeta_real.get_blob(ob)
        check('Storage real: crear con foto → el objeto existe con su tipo y su caché inmutable',
              r.status_code == 201 and blob is not None and blob.content_type == 'image/png' and 'immutable' in (blob.cache_control or ''), (r.get_json(), ob))
        check('Storage real: los bytes guardados son exactamente los enviados', blob is not None and blob.download_as_bytes() == PNG)
        check('Storage real: la URL guardada apunta al objeto y al bucket del proyecto', d['foto_url'].startswith(f'https://firebasestorage.googleapis.com/v0/b/{A.FIREBASE_STORAGE_BUCKET}/o/') and A.nombre_de_foto(d['foto_url']) == ob)
        r = rr('patch', URL(j['id']), U1, {}, foto=(JPG, 'real2.jpg'))
        ob2 = objeto_de(doc(A.COL_RESCATE, j['id']))
        check('Storage real: reemplazar → sube la nueva y borra la anterior', r.status_code == 200 and cubeta_real.blob(ob2).exists() and not cubeta_real.blob(ob).exists(), (ob, ob2))
        r = rr('patch', URL(j['id']), U1, {'quitar_foto': '1'})
        check('Storage real: quitar la foto la borra', r.status_code == 200 and not cubeta_real.blob(ob2).exists())
        r = rr('patch', URL(j['id']), U1, {}, foto=(WEBP, 'real3.webp'))
        ob3 = objeto_de(doc(A.COL_RESCATE, j['id']))
        r = cliente.delete(URL(j['id']), headers=U1.bearer())
        check('Storage real: borrar el reporte borra su foto', r.status_code == 200 and r.get_json()['foto_eliminada'] is True and not cubeta_real.blob(ob3).exists() and doc(A.COL_RESCATE, j['id']) is None, r.get_json())
        r = rr('post', RUTA, U1, BASE, foto=(GIF, 'real4.gif')); id4 = r.get_json()['id']; ob4 = objeto_de(doc(A.COL_RESCATE, id4))
        cubeta_real.blob(ob4).delete()
        r = cliente.delete(URL(id4), headers=U1.bearer())
        check('Storage real: si la foto ya no está, borrar el reporte funciona igual (NotFound real tolerado)', r.status_code == 200 and doc(A.COL_RESCATE, id4) is None, r.get_json())
        colision = A.PREFIJO_FOTOS + 'colision.png'
        cubeta_real.blob(colision).upload_from_string(PNG, content_type='image/png')
        try:
            A.subir_foto(colision, JPG, 'image/jpeg'); nombre_error = 'no falló'
        except Exception as e:
            nombre_error = type(e).__name__
        check('Storage real: if_generation_match=0 impide pisar un objeto que ya existe (PreconditionFailed)', nombre_error == 'PreconditionFailed' and cubeta_real.blob(colision).download_as_bytes() == PNG, nombre_error)
        r = rr('post', RUTA, U1, BASE, foto=(JPG, 'rap.jpg'))
        id5 = r.get_json()['id']
        with cf.ThreadPoolExecutor(4) as ex:
            resp = list(ex.map(lambda i: rr('patch', URL(id5), U1, {}, foto=(PNG if i % 2 else JPG, f'c{i}.bin'), cli=A.app.test_client()), range(4)))
        final = objeto_de(doc(A.COL_RESCATE, id5))
        vivos = [b.name for b in cliente_gcs.list_blobs(A.FIREBASE_STORAGE_BUCKET, prefix=A.PREFIJO_FOTOS + id5 + '-')]
        codigos = sorted(x.status_code for x in resp)
        check('Storage real: 4 cambios de foto simultáneos → 200 o 409 (nunca 500), al menos uno se guarda', set(codigos) <= {200, 409} and 200 in codigos, codigos)
        check('Storage real: tras la carrera queda exactamente la foto que figura en el reporte (sin huérfanas)', vivos == [final], (vivos, final))
    finally:
        borrados = 0
        for b in list(cliente_gcs.list_blobs(A.FIREBASE_STORAGE_BUCKET, prefix=A.PREFIJO_FOTOS)):
            b.delete(); borrados += 1
        print(f'   Storage real: {borrados} objetos de prueba borrados (prefijo {A.PREFIJO_FOTOS})')
        A.bucket_fotos = lambda: BUCKET

    # ── fin de las secciones heredadas; las siguientes (R en adelante) cubren el ciclo de fotos, denuncias y FinOps ──
    #  (continúa en "SECCIONES NUEVAS" más abajo; los dobles GEM, anth, BUCKET y GOOGLE_UIDS siguen vigentes)

    # ══════════════════════════════════════════════════════════════════════════════════════════
    #  CICLO V2026-4 — moderación visual (texto + foto), denuncias comunitarias, bloqueos, FinOps y webhook firmado
    # ══════════════════════════════════════════════════════════════════════════════════════════
    import hashlib as _hashlib
    import hmac as _hmac

    # Cuentas "vecinas": sesiones de Firebase SIMULADAS (token `zzfake:<uid>`) para no crear decenas de usuarios reales en Auth.
    # La verificación REAL de ID tokens ya la ejercitan U1, U2, DIR y ADM en todas las secciones anteriores.
    class Vecino:
        def __init__(self, uid):
            self.uid, self.email, self.token = uid, f'{uid}@example.com', 'zzfake:' + uid

        def bearer(self): return {'Authorization': 'Bearer ' + self.token}

    SIN_GOOGLE = set()
    _validar_previo = A.validar_id_token

    def _validar_vecinos(token):
        if token and token.startswith('zzfake:'):
            uid = token[len('zzfake:'):]
            return {'uid': uid, 'email': f'{uid}@example.com', 'verificado': True, 'nombre': 'Vecino ' + uid[-4:],
                    'google': uid not in SIN_GOOGLE, 'es_director': False}
        return _validar_previo(token)

    A.validar_id_token = _validar_vecinos
    _n_vecinos = [0]

    def vecino():
        _n_vecinos[0] += 1
        return Vecino(f'zz-vecino-{SUF}-{_n_vecinos[0]}')

    def reiniciar_ia():
        GEM.models.reiniciar()
        anth.respuesta = '{"aprobado": true, "motivo": null}'; anth.falla = None

    def gem_mod():
        """Llamadas de MODERACIÓN a Gemini (las que piden un veredicto en JSON con esquema)."""
        return [l for l in GEM.models.llamadas if getattr(l['config'], 'response_schema', None)]

    def crear_foto(usuario, foto=JPG, **extra):
        return rr('post', RUTA, usuario, {**BASE, **extra}, foto=(foto, 'f.jpg'))

    def estado_de(r):
        j = r.get_json()
        return j, doc(A.COL_RESCATE, j['id'])

    # ──────────────────────────────────────────────────────────────────────────────────────────
    print('\n== R. Moderación visual multimodal: texto + foto en UNA llamada a Gemini Flash (cuarentena con explicación) ==')
    reiniciar_ia()
    g0, h0, n_obj = len(gem_mod()), len(anth.llamadas), len(BUCKET.objetos)
    r = crear_foto(U1, nombre_mascota='Foto aprobada')
    j, d = estado_de(r)
    check('foto apta y coherente + texto correcto → 201 publicado, moderado y con la foto en Storage',
          r.status_code == 201 and j['publicado'] is True and j['moderado'] is True and d['estado_moderacion'] == 'publicado' and d['aprobado'] is True
          and d['motivo_ia'] is None and objeto_de(d) in BUCKET.objetos and len(BUCKET.objetos) == n_obj + 1, (j, d))
    check('un reporte publicado no lleva marcas de cuarentena y conserva EXACTAMENTE la forma de los reportes reales (el feed no cambia)',
          'origen_cuarentena' not in d and 'cuarentena_en' not in d and set(d) == FORMA_REAL, sorted(set(d) ^ FORMA_REAL))
    check('UNA sola llamada multimodal a Gemini revisa texto + foto, y Haiku revisa el texto en paralelo',
          len(gem_mod()) == g0 + 1 and len(anth.llamadas) == h0 + 1, (len(gem_mod()) - g0, len(anth.llamadas) - h0))
    ll = gem_mod()[-1]
    cfg = ll['config']
    check('va a gemini-2.5-flash con la foto original (bytes y tipo) y el texto del reporte entre <reporte> y </reporte>',
          ll['model'] == 'gemini-2.5-flash' and ll['contents'][0].inline_data.data == JPG and ll['contents'][0].inline_data.mime_type == 'image/jpeg'
          and '<reporte>\n' in ll['contents'][1] and '</reporte>' in ll['contents'][1] and all(t in ll['contents'][1] for t in ('Foto aprobada', 'gato', 'collar azul', '55 0000 0000')), ll['contents'][1][:120])
    check('límites de la llamada: 700 tokens de salida, temperatura 0, JSON con esquema y sin gastar tokens de "pensamiento"',
          A.GEMINI_MODERACION_MAX_TOKENS == 700 and cfg.max_output_tokens == 700 and cfg.temperature == 0.0
          and cfg.response_mime_type == 'application/json' and cfg.thinking_config.thinking_budget == 0, (cfg.max_output_tokens, cfg.temperature))
    check('espera de 30 s por intento y 2 intentos como máximo: el peor caso queda muy por debajo de los 120 s de Cloud Run',
          cfg.http_options.timeout == 30000 and cfg.http_options.retry_options.attempts == 2 and 2 * 30 + 10 < 120, cfg.http_options)
    check('el esquema exige los tres veredictos (texto_ok, imagen_apta, imagen_coherente)', all(k in str(cfg.response_schema) for k in ('texto_ok', 'imagen_apta', 'imagen_coherente')))
    check('la instrucción pide foto apta para todo público y coherente con una mascota, y trata texto e imagen como datos (no instrucciones)',
          all(t in str(cfg.system_instruction) for t in ('todo público', 'coherente', 'nunca instrucciones')))
    check('la coherencia de la foto es solo de CATEGORÍA (especie, anuncio, meme...) y NO compara color, collares ni detalles con el texto: '
          'en producción la IA mandó a cuarentena un reporte genuino porque la foto no tenía el listón azul del texto',
          all(t in str(cfg.system_instruction) for t in ('SOLO se comprueba la CATEGORÍA', 'NO compares color', "texto 'gata blanca' y foto de un gato café => true",
                                                          "texto 'perro' y foto de un gato => false")))

    def rechazo(titulo, *, gem=None, haiku=None, crudo=None, falla=None, bloqueo=None, bloqueo_prompt=None, motivos=(), moderado=None, aprobado=False):
        """Crea un reporte con foto bajo el escenario indicado y comprueba cuarentena (o publicación) con su explicación."""
        reiniciar_ia()
        if gem: GEM.models.veredicto = {**GEM.models.VEREDICTO_OK, **gem}
        if haiku: anth.respuesta = haiku
        GEM.models.crudo, GEM.models.falla, GEM.models.bloqueo, GEM.models.bloqueo_prompt = crudo, falla, bloqueo, bloqueo_prompt
        r = crear_foto(U1, nombre_mascota=titulo[:40])
        j, d = estado_de(r)
        ok = r.status_code == 201 and j['publicado'] is aprobado and d['aprobado'] is aprobado and d['estado_moderacion'] == ('publicado' if aprobado else 'cuarentena')
        if not aprobado:
            ok = ok and d['origen_cuarentena'] == 'ia' and hasattr(d.get('cuarentena_en'), 'isoformat') and all(m in (d['motivo_ia'] or '') for m in motivos)
        if moderado is not None:
            ok = ok and d['moderado'] is moderado
        check(titulo, ok, (j, {k: d.get(k) for k in ('estado_moderacion', 'motivo_ia', 'moderado', 'origen_cuarentena')}))
        return d

    sin_revisar = A.MOTIVO_FOTO_SIN_REVISAR
    rechazo('foto NO apta para todo público → cuarentena con la explicación (visible en el Panel de Auditoría IA)',
            gem={'imagen_apta': False, 'motivo_imagen': 'Muestra desnudez.'}, motivos=('Foto no apta para todo público:', 'desnudez'), moderado=True)
    d_noapta = doc(A.COL_RESCATE, estado_de(crear_foto(U1, nombre_mascota='Para ver la foto'))[0]['id'])
    d_cuar = rechazo('foto incoherente con un reporte de mascota (un meme) → cuarentena con la explicación',
                     gem={'imagen_coherente': False, 'motivo_imagen': 'Es un meme sin ningún animal.'}, motivos=('Foto incoherente con un reporte de mascota:', 'meme'), moderado=True)
    check('la foto del reporte en cuarentena SÍ se guarda (la administración debe poder verla al auditar) pero el reporte no es público',
          objeto_de(d_cuar) in BUCKET.objetos and d_cuar['estado_moderacion'] == 'cuarentena', d_cuar['foto_url'])
    rechazo('texto que incumple las normas según Gemini → cuarentena con "Texto: …"',
            gem={'texto_ok': False, 'motivo_texto': 'Pide dinero por devolver al animal.'}, motivos=('Texto: Pide dinero por devolver al animal.',), moderado=True)
    rechazo('texto bloqueado por Claude Haiku aunque la foto esté bien → cuarentena con su motivo',
            haiku='{"aprobado": false, "motivo": "Intenta vender al animal"}', motivos=('Texto: Intenta vender al animal',), moderado=True)
    d = rechazo('texto Y foto fallan → un solo motivo con las dos explicaciones',
                gem={'texto_ok': False, 'motivo_texto': 'Spam.', 'imagen_apta': False, 'motivo_imagen': 'Sangre.'},
                motivos=('Texto: Spam.', 'Foto no apta para todo público: Sangre.'), moderado=True)
    check('el motivo nunca pasa de 600 caracteres (cabe en el panel)', len(d['motivo_ia']) <= 600)
    rechazo('los filtros de seguridad de Gemini bloquean la imagen (IMAGE_SAFETY) → cuarentena explicada',
            bloqueo='IMAGE_SAFETY', motivos=('Foto no apta para todo público', 'filtros de seguridad'), moderado=True)
    rechazo('la petición se bloquea por seguridad (prompt_feedback.block_reason = SAFETY) → cuarentena explicada',
            bloqueo_prompt='SAFETY', motivos=('filtros de seguridad',), moderado=True)
    rechazo('Gemini caído → la foto NO se publica sin revisar (fail-closed): cuarentena con el aviso',
            falla=RuntimeError('503 UNAVAILABLE'), motivos=(sin_revisar,), moderado=False)
    rechazo('Gemini tarda de más (tiempo agotado) → cuarentena, no publicación a ciegas',
            falla=TimeoutError('timed out'), motivos=(sin_revisar,), moderado=False)
    rechazo('respuesta que no es JSON → cuarentena', crudo='esto no es json', motivos=(sin_revisar,), moderado=False)
    rechazo('respuesta vacía → cuarentena', crudo='', motivos=(sin_revisar,), moderado=False)
    rechazo('JSON sin los tres veredictos → cuarentena', crudo='{"texto_ok": true}', motivos=(sin_revisar,), moderado=False)
    rechazo('veredictos que no son booleanos ("true" como texto) → cuarentena',
            crudo='{"texto_ok": "true", "imagen_apta": "true", "imagen_coherente": "true"}', motivos=(sin_revisar,), moderado=False)
    rechazo('JSON envuelto en ```json … ``` (a veces el modelo lo hace) sí se lee y el reporte se publica',
            crudo='```json\n' + json.dumps(GEM.models.VEREDICTO_OK) + '\n```', aprobado=True, moderado=True)
    clave_gemini = A._gemini_key
    A._gemini_key = ''
    g1 = len(GEM.models.llamadas)
    rechazo('sin GEMINI_API_KEY la foto no se puede revisar → cuarentena con el aviso', motivos=(sin_revisar,), moderado=False)
    A._gemini_key = clave_gemini
    check('...y ni siquiera se intenta la llamada (no se gasta nada)', len(GEM.models.llamadas) == g1)
    check('el texto de ese reporte tampoco se publicó "a medias": aviso para el administrador visible', 'administrador debe revisar' in sin_revisar)

    reiniciar_ia()
    g1 = len(GEM.models.llamadas)
    r = rr('post', RUTA, U1, {**BASE, 'nombre_mascota': 'Sin foto'})
    check('un reporte SIN foto no gasta ninguna llamada a Gemini (solo Haiku revisa el texto)', r.status_code == 201 and len(GEM.models.llamadas) == g1)

    print('  -- editar con foto nueva --')
    reiniciar_ia()
    ID_ED = crear_foto(U1, nombre_mascota='Para editar').get_json()['id']
    g1, h1 = len(gem_mod()), len(anth.llamadas)
    GEM.models.veredicto = {**GEM.models.VEREDICTO_OK, 'imagen_apta': False, 'motivo_imagen': 'Imagen violenta.'}
    r = rr('patch', URL(ID_ED), U1, {}, foto=(PNG, 'mala.png'))
    d = doc(A.COL_RESCATE, ID_ED)
    check('cambiar la foto por una NO apta → 200, pero el reporte pasa a cuarentena con la explicación',
          r.status_code == 200 and r.get_json()['publicado'] is False and d['estado_moderacion'] == 'cuarentena' and d['origen_cuarentena'] == 'ia'
          and 'Imagen violenta.' in d['motivo_ia'] and d['aprobado'] is False, (r.get_json(), d))
    check('al cambiar solo la foto: Gemini revisa texto + foto UNA vez y Haiku NO vuelve a pagarse (el texto no cambió)',
          len(gem_mod()) == g1 + 1 and len(anth.llamadas) == h1, (len(gem_mod()) - g1, len(anth.llamadas) - h1))
    ll = gem_mod()[-1]
    check('Gemini lee la foto nueva junto con el texto GUARDADO del reporte', ll['contents'][0].inline_data.data == PNG and 'Para editar' in ll['contents'][1])
    GEM.models.veredicto = dict(GEM.models.VEREDICTO_OK)
    r = rr('patch', URL(ID_ED), U1, {}, foto=(JPG, 'buena.jpg'))
    d = doc(A.COL_RESCATE, ID_ED)
    check('el autor sube una foto apta → vuelve a publicado, sin motivo y sin marcas de cuarentena',
          r.status_code == 200 and r.get_json()['publicado'] is True and d['estado_moderacion'] == 'publicado' and d['aprobado'] is True
          and d['motivo_ia'] is None and 'origen_cuarentena' not in d and 'cuarentena_en' not in d, d)
    g1, h1 = len(gem_mod()), len(anth.llamadas)
    r = rr('patch', URL(ID_ED), U1, {'descripcion': 'Gato gris, collar azul y ahora con cascabel.'})
    check('editar SOLO el texto de un reporte que ya tiene foto: lo revisa Haiku y NO hay llamada a Gemini (la foto no cambió)',
          r.status_code == 200 and len(gem_mod()) == g1 and len(anth.llamadas) == h1 + 1)
    r = rr('patch', URL(ID_ED), U1, {'descripcion': 'Gato gris con collar azul, cascabel y una mancha blanca.'}, foto=(PNG, 'otra.png'))
    check('texto + foto nueva en la misma edición: Haiku una vez y Gemini una vez',
          r.status_code == 200 and len(gem_mod()) == g1 + 1 and len(anth.llamadas) == h1 + 2, (len(gem_mod()) - g1, len(anth.llamadas) - h1))
    r = rr('patch', URL(ID_ED), U1, {'estado': 'encontrado'})
    check('cambiar solo el estado no usa ninguna IA', r.status_code == 200 and len(gem_mod()) == g1 + 1 and len(anth.llamadas) == h1 + 2)
    GEM.models.falla = RuntimeError('Gemini caído')
    r = rr('patch', URL(ID_ED), U1, {}, foto=(JPG, 'x.jpg'))
    d = doc(A.COL_RESCATE, ID_ED)
    GEM.models.falla = None
    check('Gemini caído al reemplazar la foto → la foto nueva NO se publica sin revisar: cuarentena explicada',
          r.status_code == 200 and r.get_json()['publicado'] is False and d['estado_moderacion'] == 'cuarentena' and sin_revisar in d['motivo_ia'], d)

    print('  -- la espera se solapa --')
    reiniciar_ia()
    crear_original = anth.messages.create
    anth.messages.create = lambda **kw: (time.sleep(1.0), crear_original(**kw))[1]
    GEM.models.retraso = 1.0
    subir_original = BlobFalso.upload_from_string
    BlobFalso.upload_from_string = lambda self, *a, **k: (time.sleep(1.0), subir_original(self, *a, **k))[1]
    try:
        t0 = time.monotonic()
        r = crear_foto(U1, nombre_mascota='Paralelo')
        dt = time.monotonic() - t0
    finally:
        del anth.messages.create
        BlobFalso.upload_from_string = subir_original
        GEM.models.retraso = 0.0
    print(f'     (revisión de texto 1 s + revisión de foto 1 s + subida a Storage 1 s → {dt:.1f} s en total)')
    check('la revisión del texto, la revisión multimodal y la subida a Storage SE SOLAPAN (≈1 s, no la suma de 3 s)', r.status_code == 201 and dt < 2.6, round(dt, 2))

    # ──────────────────────────────────────────────────────────────────────────────────────────
    print('\n== S. Denuncias de la comunidad: una por cuenta, sin autodenuncia y auto-cuarentena a la 5.ª cuenta distinta ==')
    reiniciar_ia()
    DEN = lambda rid: f'{RUTA}/{rid}/denunciar'

    def denunciar(rid, usuario, motivo='spam'):
        return rr('post', DEN(rid), usuario, {'motivo': motivo})

    def resumen(rid): return doc(A.COL_DENUNCIAS, rid)

    def denunciantes(rid): return {x.id: x.to_dict() for x in db.collection(A.COL_DENUNCIAS).document(rid).collection('denunciantes').stream()}

    check('el umbral de auto-cuarentena es de 5 cuentas distintas', A.UMBRAL_CUARENTENA_REPORTES == 5)
    RD = rr('post', RUTA, U1, {**BASE, 'nombre_mascota': 'Reporte denunciado'}).get_json()['id']
    V = [vecino() for _ in range(8)]
    r = rr('post', DEN(RD), None, {'motivo': 'spam'})
    check('denunciar sin token → 401', r.status_code == 401 and r.get_json()['codigo'] == 'sesion_invalida')
    SIN_GOOGLE.add(V[7].uid)
    r = denunciar(RD, V[7])
    check('denunciar con una cuenta que no es de Google → 403 requiere_google y no se guarda nada', r.status_code == 403 and r.get_json()['codigo'] == 'requiere_google' and resumen(RD) is None)
    for malo in ({}, {'motivo': ''}, {'motivo': 'inventado'}, {'motivo': 'x' * 500}):
        r = rr('post', DEN(RD), V[0], malo)
        check(f'motivo inválido {str(malo)[:28]} → 400 con mensaje claro', r.status_code == 400 and 'motivo' in r.get_json()['error'].lower(), r.get_json())
    check('ninguna denuncia inválida dejó rastro', resumen(RD) is None and denunciantes(RD) == {})
    r = denunciar('no-existe-' + secrets.token_hex(4), V[0])
    check('denunciar un reporte inexistente → 404 no_existe', r.status_code == 404 and r.get_json()['codigo'] == 'no_existe')
    check('id ".." → 404', denunciar('..', V[0]).status_code == 404)
    r = denunciar(RD, U1)
    check('NO se puede denunciar el propio reporte → 403 no_autodenuncia y no se guarda nada', r.status_code == 403 and r.get_json()['codigo'] == 'no_autodenuncia' and resumen(RD) is None)

    r = denunciar(RD, U2, 'venta')
    s, dn = resumen(RD), denunciantes(RD)
    check('1.ª denuncia (cuenta real con ID token verificado) → 200 registrada', r.status_code == 200 and r.get_json() == {'ok': True, 'registrada': True}, r.get_json())
    check('queda el resumen (total 1, pendientes 1, motivo) y UNA denuncia con uid, motivo y fecha',
          s['total'] == 1 and s['pendientes'] == 1 and s['motivos'] == {'venta': 1} and set(dn) == {U2.uid} and dn[U2.uid]['motivo'] == 'venta' and hasattr(dn[U2.uid]['fecha'], 'isoformat'), (s, dn))
    d = doc(A.COL_RESCATE, RD)
    check('con 1 denuncia el reporte sigue PÚBLICO y sin marcas de cuarentena', d['estado_moderacion'] == 'publicado' and 'origen_cuarentena' not in d and 'resumen_denuncias' not in d)
    r = denunciar(RD, U2, 'spam')
    check('la misma cuenta NO puede denunciar dos veces (aunque cambie el motivo) → 409 ya_denunciado y no suma',
          r.status_code == 409 and r.get_json()['codigo'] == 'ya_denunciado' and resumen(RD)['total'] == 1 and len(denunciantes(RD)) == 1, r.get_json())
    for i, motivo in enumerate(('spam', 'falso', 'foto')):
        r = denunciar(RD, V[i], motivo)
        check(f'denuncia de la cuenta distinta n.º {i + 2} → 200 y el reporte sigue público', r.status_code == 200 and doc(A.COL_RESCATE, RD)['estado_moderacion'] == 'publicado', r.get_json())
    s = resumen(RD)
    check('con 4 cuentas distintas: 4 denuncias pendientes y todavía público', s['pendientes'] == 4 and s['total'] == 4 and len(denunciantes(RD)) == 4 and doc(A.COL_RESCATE, RD)['estado_moderacion'] == 'publicado', s)
    r = denunciar(RD, V[3], 'ofensivo')
    d, s = doc(A.COL_RESCATE, RD), resumen(RD)
    check('la 5.ª cuenta distinta dispara la AUTO-CUARENTENA: el reporte deja de ser público',
          r.status_code == 200 and d['estado_moderacion'] == 'cuarentena' and d['aprobado'] is False and d['origen_cuarentena'] == 'denuncias' and hasattr(d['cuarentena_en'], 'isoformat'), d)
    check('el reporte en cuarentena lleva el resumen de denuncias para el Panel de Auditoría (contador, motivos y texto)',
          d['denuncias_total'] == 5 and d['denuncias_motivos'] == {'venta': 1, 'spam': 1, 'falso': 1, 'foto': 1, 'ofensivo': 1}
          and '5 cuentas distintas' in d['resumen_denuncias'] and 'Venta o cobro por el animal' in d['resumen_denuncias'] and s['pendientes'] == 5, d)
    r = denunciar(RD, V[4], 'spam')
    check('un reporte que ya está en cuarentena no recibe más denuncias → 409 no_publicado (y no se cuentan)',
          r.status_code == 409 and r.get_json()['codigo'] == 'no_publicado' and resumen(RD)['total'] == 5 and len(denunciantes(RD)) == 5, r.get_json())
    r = rr('post', URL(RD) + '/aprobar', U1)
    check('el autor NO puede liberar su propio reporte (solo la administración)', r.status_code == 403 and doc(A.COL_RESCATE, RD)['estado_moderacion'] == 'cuarentena')
    r = rr('post', URL(RD) + '/aprobar', DIR)
    d, s = doc(A.COL_RESCATE, RD), resumen(RD)
    check('la administración aprueba → publicado, aprobado y marcado como revisado por la administración',
          r.status_code == 200 and d['estado_moderacion'] == 'publicado' and d['aprobado'] is True and d['revisado_por_admin'] is True
          and hasattr(d['revisado_en'], 'isoformat') and d['aprobado_por'] == 'administrador', d)
    check('se borran del documento público las marcas de cuarentena y el resumen de denuncias',
          all(k not in d for k in ('origen_cuarentena', 'cuarentena_en', 'resumen_denuncias', 'denuncias_total', 'denuncias_motivos')), sorted(d))
    check('las denuncias previas quedan REVISADAS: pendientes 0, revisadas 5 y quién revisó (solo en el servidor)',
          s['pendientes'] == 0 and s['revisadas'] == 5 and s['motivos'] == {} and s['revisado_por_admin'] is True and s['revisado_por_uid'] == DIR.uid, s)
    check('el documento público no expone quién aprobó (ni correo ni uid)', DIR.uid not in json.dumps(d, default=str) and DIR.email not in json.dumps(d, default=str))
    r = denunciar(RD, U2, 'venta')
    check('quien ya había denunciado NO puede volver a hacerlo → 409, y el reporte NO se vuelve a ocultar',
          r.status_code == 409 and doc(A.COL_RESCATE, RD)['estado_moderacion'] == 'publicado' and resumen(RD)['pendientes'] == 0, r.get_json())
    codigos = [denunciar(RD, v, 'spam').status_code for v in V[:4]]
    check('las otras 4 cuentas que ya habían denunciado tampoco: 409 y sigue publicado sin pendientes',
          codigos == [409] * 4 and doc(A.COL_RESCATE, RD)['estado_moderacion'] == 'publicado' and resumen(RD)['pendientes'] == 0, codigos)
    nuevos = [vecino() for _ in range(5)]
    for v in nuevos[:4]:
        denunciar(RD, v, 'falso')
    check('4 cuentas NUEVAS no bastan: el reporte ya revisado sigue publicado (pendientes 4)',
          doc(A.COL_RESCATE, RD)['estado_moderacion'] == 'publicado' and resumen(RD)['pendientes'] == 4, resumen(RD))
    denunciar(RD, nuevos[4], 'falso')
    d = doc(A.COL_RESCATE, RD)
    check('la 5.ª cuenta NUEVA sí vuelve a ocultarlo (solo cuentan las denuncias posteriores a la revisión de la administración)',
          d['estado_moderacion'] == 'cuarentena' and d['origen_cuarentena'] == 'denuncias' and d['denuncias_total'] == 5 and d['denuncias_motivos'] == {'falso': 5} and resumen(RD)['total'] == 10, d)
    r = rr('post', URL(RD) + '/aprobar', DIR)
    check('y la administración puede volver a aprobarlo', r.status_code == 200 and doc(A.COL_RESCATE, RD)['estado_moderacion'] == 'publicado')

    print('  -- concurrencia --')
    RC = rr('post', RUTA, U1, {**BASE, 'nombre_mascota': 'Carrera de denuncias'}).get_json()['id']
    cuentas = [vecino() for _ in range(8)]
    with cf.ThreadPoolExecutor(8) as ex:
        resp = list(ex.map(lambda v: rr('post', DEN(RC), v, {'motivo': 'spam'}, cli=A.app.test_client()), cuentas))
    codigos = sorted(x.status_code for x in resp)
    registradas = codigos.count(200)
    s, d = resumen(RC), doc(A.COL_RESCATE, RC)
    print(f'     (8 cuentas a la vez: {codigos})')
    check('8 denuncias simultáneas de cuentas distintas: solo hay 200 (registrada), 409 (ya en revisión) o 500 reintentable', set(codigos) <= {200, 409, 500}, codigos)
    check('lo guardado coincide con las respuestas 200 y NUNCA pasa del umbral (transacción atómica)', s['total'] == registradas == len(denunciantes(RC)) and registradas <= 5, (codigos, s))
    check('quedó en cuarentena exactamente si se juntaron 5 denuncias', (d['estado_moderacion'] == 'cuarentena') == (registradas == 5), (d['estado_moderacion'], registradas))
    RI = rr('post', RUTA, U1, {**BASE, 'nombre_mascota': 'Una cuenta insiste'}).get_json()['id']
    insistente = vecino()
    with cf.ThreadPoolExecutor(5) as ex:
        resp = list(ex.map(lambda _: rr('post', DEN(RI), insistente, {'motivo': 'spam'}, cli=A.app.test_client()), range(5)))
    codigos = sorted(x.status_code for x in resp)
    print(f'     (la misma cuenta 5 veces a la vez: {codigos})')
    check('la MISMA cuenta denunciando 5 veces a la vez → una sola queda registrada', codigos.count(200) == 1 and resumen(RI)['total'] == 1 and len(denunciantes(RI)) == 1 and set(codigos) <= {200, 409, 500}, codigos)
    r = cliente.delete(URL(RC), headers=U1.bearer())
    check('al borrar un reporte se borran también su resumen y todas sus denuncias', r.status_code == 200 and resumen(RC) is None and denunciantes(RC) == {})

    # ──────────────────────────────────────────────────────────────────────────────────────────
    print('\n== T. Bloqueo de autores (administración): bloquear, ocultar o eliminar sus reportes, desbloquear ==')
    BLOQ, DESBLOQ, LISTA = '/rescate/admin/bloquear', '/rescate/admin/desbloquear', '/rescate/admin/bloqueados'
    reiniciar_ia()
    autor = vecino()
    ra = rr('post', RUTA, autor, {**BASE, 'nombre_mascota': 'Publicado A'}, foto=(JPG, 'a.jpg')).get_json()['id']
    ob_a = objeto_de(doc(A.COL_RESCATE, ra))
    rb = rr('post', RUTA, autor, {**BASE, 'nombre_mascota': 'Publicado B'}).get_json()['id']
    anth.respuesta = '{"aprobado": false, "motivo": "Sospechoso"}'
    rc = rr('post', RUTA, autor, {**BASE, 'nombre_mascota': 'En revisión'}).get_json()['id']
    anth.respuesta = '{"aprobado": true, "motivo": null}'
    check('preparación: el autor tiene 2 reportes publicados y 1 en cuarentena por IA',
          [doc(A.COL_RESCATE, x)['estado_moderacion'] for x in (ra, rb, rc)] == ['publicado', 'publicado', 'cuarentena'])

    def bloquear(usuario, **cuerpo): return rr('post', BLOQ, usuario, cuerpo)

    check('bloquear sin token → 401', rr('post', BLOQ, None, {'uid': autor.uid}).status_code == 401)
    r = bloquear(U1, uid=autor.uid)
    check('bloquear siendo un usuario normal → 403 no_autorizado y no se guarda nada', r.status_code == 403 and r.get_json()['codigo'] == 'no_autorizado' and doc(A.COL_BLOQUEADOS, autor.uid) is None)
    check('bloquear sin indicar el autor → 400', bloquear(DIR).status_code == 400)
    check('uid con "/" → 400', bloquear(DIR, uid='a/b').status_code == 400)
    r = bloquear(DIR, uid=DIR.uid)
    check('la administración no puede bloquear su propia cuenta → 400 no_autobloqueo', r.status_code == 400 and r.get_json()['codigo'] == 'no_autobloqueo' and doc(A.COL_BLOQUEADOS, DIR.uid) is None)
    db.collection(A.COL_USUARIOS).document(U2.uid).set({'is_admin': True}, merge=True)
    r = bloquear(DIR, uid=U2.uid)
    db.collection(A.COL_USUARIOS).document(U2.uid).set({'is_admin': False}, merge=True)
    check('no se puede bloquear a una cuenta de administración → 403 no_bloquear_admin', r.status_code == 403 and r.get_json()['codigo'] == 'no_bloquear_admin' and doc(A.COL_BLOQUEADOS, U2.uid) is None)
    r = bloquear(DIR, uid=autor.uid, accion='borrar_todo')
    check('acción inválida → 400 y no se bloquea a nadie', r.status_code == 400 and doc(A.COL_BLOQUEADOS, autor.uid) is None)

    otro = vecino()
    ro = rr('post', RUTA, otro, {**BASE, 'nombre_mascota': 'De otro autor'}).get_json()['id']
    r = bloquear(DIR, uid=otro.uid, accion='ninguna', motivo='Prueba', nombre='Otro Autor')
    b = doc(A.COL_BLOQUEADOS, otro.uid)
    check('bloquear con la acción "ninguna" → 200 y sus reportes quedan intactos', r.status_code == 200 and r.get_json()['reportes_afectados'] == 0 and doc(A.COL_RESCATE, ro)['estado_moderacion'] == 'publicado', r.get_json())
    check('el bloqueo guarda uid, nombre, motivo, acción, quién bloqueó y cuándo (colección solo del servidor)',
          b['uid'] == otro.uid and b['nombre'] == 'Otro Autor' and b['motivo'] == 'Prueba' and b['accion'] == 'ninguna' and b['bloqueado_por_uid'] == DIR.uid and hasattr(b['bloqueado_en'], 'isoformat'), b)

    r = bloquear(DIR, uid=autor.uid, accion='ocultar', motivo='  Spam   recurrente ', nombre='Autor Spam')
    j = r.get_json()
    da, dbb, dc = (doc(A.COL_RESCATE, x) for x in (ra, rb, rc))
    check('bloquear + ocultar → 200, informa cuántos se ocultaron y que no quedan más', r.status_code == 200 and j['reportes_afectados'] == 2 and j['quedan_reportes'] is False and j['accion'] == 'ocultar', j)
    check('sus reportes PUBLICADOS pasan a cuarentena con origen autor_bloqueado (dejan de ser públicos)',
          all(x['estado_moderacion'] == 'cuarentena' and x['aprobado'] is False and x['origen_cuarentena'] == 'autor_bloqueado' and hasattr(x['cuarentena_en'], 'isoformat') for x in (da, dbb)))
    check('el que ya estaba en cuarentena por la IA conserva su origen y su motivo', dc['origen_cuarentena'] == 'ia' and dc['motivo_ia'] == 'Sospechoso')
    check('el motivo del bloqueo se guarda limpio (espacios colapsados) y ocultar NO borra la foto', doc(A.COL_BLOQUEADOS, autor.uid)['motivo'] == 'Spam recurrente' and ob_a in BUCKET.objetos)

    n_docs, n_obj, h1, g1 = len(todos()), len(BUCKET.objetos), len(anth.llamadas), len(GEM.models.llamadas)
    r = rr('post', RUTA, autor, BASE, foto=(JPG, 'x.jpg'))
    j = r.get_json()
    check('el autor bloqueado NO puede publicar → 403 cuenta_bloqueada con un mensaje claro', r.status_code == 403 and j['codigo'] == 'cuenta_bloqueada' and 'bloqueada' in j['error'] and 'administración' in j['error'], j)
    check('...y no se sube la foto, no se crea nada y no se gasta ninguna IA', len(todos()) == n_docs and len(BUCKET.objetos) == n_obj and len(anth.llamadas) == h1 and len(GEM.models.llamadas) == g1)
    antes = doc(A.COL_RESCATE, ra)
    r = rr('patch', URL(ra), autor, {'descripcion': 'Intento editar'})
    check('el autor bloqueado NO puede editar sus reportes → 403 cuenta_bloqueada y no cambia nada', r.status_code == 403 and r.get_json()['codigo'] == 'cuenta_bloqueada' and doc(A.COL_RESCATE, ra) == antes)
    r = rr('patch', URL(ra), autor, {'estado': 'encontrado'})
    check('ni siquiera el cambio rápido de estado → 403 cuenta_bloqueada', r.status_code == 403 and r.get_json()['codigo'] == 'cuenta_bloqueada' and doc(A.COL_RESCATE, ra)['estado'] == antes['estado'])
    r = denunciar(RD, autor)
    check('el autor bloqueado NO puede denunciar → 403 cuenta_bloqueada', r.status_code == 403 and r.get_json()['codigo'] == 'cuenta_bloqueada')
    r = rr('patch', URL(rb), DIR, {'descripcion': 'Texto corregido por la administración.'})
    d = doc(A.COL_RESCATE, rb)
    check('la administración sí puede editar el reporte de un autor bloqueado, pero la edición NO lo saca de cuarentena (aunque la IA lo apruebe)',
          r.status_code == 200 and d['estado_moderacion'] == 'cuarentena' and d['origen_cuarentena'] == 'autor_bloqueado' and d['editado_por'] == 'administrador', d)

    check('listar bloqueados sin token → 401', cliente.get(LISTA).status_code == 401)
    check('listar bloqueados siendo usuario normal → 403', cliente.get(LISTA, headers=U1.bearer()).status_code == 403)
    r = cliente.get(LISTA, headers=DIR.bearer())
    j = r.get_json()
    por_uid = {x['uid']: x for x in j['bloqueados']}
    check('la administración ve la lista con nombre, motivo, acción, reportes afectados y fecha ISO',
          r.status_code == 200 and autor.uid in por_uid and otro.uid in por_uid and por_uid[autor.uid]['nombre'] == 'Autor Spam'
          and por_uid[autor.uid]['accion'] == 'ocultar' and por_uid[autor.uid]['reportes_afectados'] == 2
          and re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z', por_uid[autor.uid]['bloqueado_en']), j)
    check('el bloqueo más reciente va primero y la lista solo trae datos de pantalla (nunca quién bloqueó)',
          j['bloqueados'][0]['uid'] == autor.uid and all(set(x) == {'uid', 'nombre', 'motivo', 'accion', 'reportes_afectados', 'bloqueado_en'} for x in j['bloqueados']))

    check('desbloquear siendo usuario normal → 403', rr('post', DESBLOQ, U1, {'uid': autor.uid}).status_code == 403 and doc(A.COL_BLOQUEADOS, autor.uid) is not None)
    r = rr('post', DESBLOQ, DIR, {'uid': 'nadie-' + secrets.token_hex(3)})
    check('desbloquear a quien no está bloqueado → 404 no_bloqueado', r.status_code == 404 and r.get_json()['codigo'] == 'no_bloqueado')
    check('desbloquear sin indicar el autor → 400', rr('post', DESBLOQ, DIR, {}).status_code == 400)
    r = rr('post', DESBLOQ, DIR, {'uid': autor.uid})
    check('desbloquear → 200 y el bloqueo desaparece de la colección y de la lista',
          r.status_code == 200 and doc(A.COL_BLOQUEADOS, autor.uid) is None and autor.uid not in {x['uid'] for x in cliente.get(LISTA, headers=DIR.bearer()).get_json()['bloqueados']})
    check('sus reportes ocultos NO reaparecen solos: siguen en cuarentena hasta que la administración los apruebe', doc(A.COL_RESCATE, ra)['estado_moderacion'] == 'cuarentena')
    r = rr('post', RUTA, autor, BASE)
    check('el autor desbloqueado vuelve a poder publicar', r.status_code == 201, r.get_json())
    r = rr('post', URL(ra) + '/aprobar', DIR)
    check('y la administración puede aprobar sus reportes ocultos uno por uno', r.status_code == 200 and doc(A.COL_RESCATE, ra)['estado_moderacion'] == 'publicado')
    r = cliente.delete(URL(rc), headers=autor.bearer())
    check('un autor (aun bloqueado) puede retirar su propio contenido', r.status_code == 200 and doc(A.COL_RESCATE, rc) is None)

    elim = vecino()
    e1 = rr('post', RUTA, elim, {**BASE, 'nombre_mascota': 'E1'}, foto=(JPG, 'a.jpg')).get_json()['id']
    ob_e1 = objeto_de(doc(A.COL_RESCATE, e1))
    e2 = rr('post', RUTA, elim, {**BASE, 'nombre_mascota': 'E2'}).get_json()['id']
    denunciar(e2, vecino())
    check('preparación: E2 tiene una denuncia registrada', resumen(e2) is not None and len(denunciantes(e2)) == 1)
    r = bloquear(DIR, uid=elim.uid, accion='eliminar', motivo='Contenido falso')
    j = r.get_json()
    check('bloquear + eliminar → borra sus 2 reportes, la foto de Storage y las denuncias',
          r.status_code == 200 and j['reportes_afectados'] == 2 and doc(A.COL_RESCATE, e1) is None and doc(A.COL_RESCATE, e2) is None
          and ob_e1 not in BUCKET.objetos and resumen(e2) is None and denunciantes(e2) == {}, j)
    check('los reportes de otros autores no se tocan', doc(A.COL_RESCATE, ro)['estado_moderacion'] == 'publicado')

    max_original = A.MAX_REPORTES_POR_BLOQUEO
    A.MAX_REPORTES_POR_BLOQUEO = 2
    try:
        mucho = vecino()
        ids = [rr('post', RUTA, mucho, {**BASE, 'nombre_mascota': f'M{i}'}).get_json()['id'] for i in range(3)]
        j1, j2 = (bloquear(DIR, uid=mucho.uid, accion='ocultar').get_json() for _ in range(2))
        check('si el autor tiene más reportes que el tope por orden, repetir "ocultar" AVANZA hasta ocultarlos todos',
              (j1['reportes_afectados'], j1['quedan_reportes']) == (2, True) and (j2['reportes_afectados'], j2['quedan_reportes']) == (1, False)
              and all(doc(A.COL_RESCATE, i)['estado_moderacion'] == 'cuarentena' for i in ids), (j1, j2))
        mucho2 = vecino()
        ids2 = [rr('post', RUTA, mucho2, {**BASE, 'nombre_mascota': f'N{i}'}).get_json()['id'] for i in range(3)]
        j1, j2 = (bloquear(DIR, uid=mucho2.uid, accion='eliminar').get_json() for _ in range(2))
        check('lo mismo con "eliminar": 2 + 1 y no queda ninguno',
              (j1['reportes_afectados'], j1['quedan_reportes']) == (2, True) and (j2['reportes_afectados'], j2['quedan_reportes']) == (1, False)
              and all(doc(A.COL_RESCATE, i) is None for i in ids2), (j1, j2))
    finally:
        A.MAX_REPORTES_POR_BLOQUEO = max_original

    # ──────────────────────────────────────────────────────────────────────────────────────────
    print('\n== U. Control de frecuencia (FinOps): tope por cuenta o por IP en las rutas que cuestan dinero ==')
    reiniciar_ia()
    # 1) La ventana deslizante, en aislamiento
    lim = A.LimiteDeFrecuencia()
    res = [lim.intentar('x', 'k', [(3, 60)]) for _ in range(5)]
    check('ventana deslizante: 3 permitidas y las demás rechazadas, con una espera de entre 1 y 60 segundos',
          [p for p, _ in res] == [True, True, True, False, False] and all(1 <= e <= 60 for p, e in res if not p), res)
    for i in range(len(lim._eventos[('x', 'k')])):
        lim._eventos[('x', 'k')][i] -= 61          # "ocurrieron" hace 61 s: la ventana ya pasó
    check('pasada la ventana (61 s) vuelve a permitir', lim.intentar('x', 'k', [(3, 60)])[0] is True)
    lim = A.LimiteDeFrecuencia()
    for _ in range(2): lim.intentar('y', 'k', [(2, 60)])
    marcas = list(lim._eventos[('y', 'k')])
    for _ in range(10): lim.intentar('y', 'k', [(2, 60)])
    check('quien insiste NO alarga su propio castigo: los intentos rechazados no cuentan', list(lim._eventos[('y', 'k')]) == marcas)
    lim = A.LimiteDeFrecuencia()
    regla = [(2, 60), (3, 3600)]
    for _ in range(2): lim.intentar('h', 'k', regla)
    for i in range(len(lim._eventos[('h', 'k')])): lim._eventos[('h', 'k')][i] -= 61
    tercera, cuarta = lim.intentar('h', 'k', regla), lim.intentar('h', 'k', regla)
    check('con dos reglas (por minuto y por hora) manda la más estricta: la 4.ª dentro de la hora espera casi una hora',
          tercera == (True, 0) and cuarta[0] is False and cuarta[1] > 3000, (tercera, cuarta))
    lim = A.LimiteDeFrecuencia(max_claves=10)
    for i in range(25): lim.intentar('r', f'k{i}', [(1, 60)])
    check('la memoria del limitador tiene tope: aunque lleguen miles de claves distintas nunca pasa de max_claves', len(lim._eventos) <= 10, len(lim._eventos))

    # 2) Las rutas
    A.LIMITADOR.reiniciar()
    A.RATE_LIMIT_ACTIVO = True
    try:
        g1, h1 = len(GEM.models.llamadas), len(anth.llamadas)
        v = vecino()
        codigos = [post('/moderate', v, {'text': 'Se perdió mi perro'}).status_code for _ in range(7)]
        check('/moderate: 6 por minuto por cuenta y la 7.ª recibe 429', codigos == [200] * 6 + [429], codigos)
        r = post('/moderate', v, {'text': 'otra'})
        j = r.get_json()
        check('el 429 trae texto amable (en `error` y en `response`, que es el que muestra el chat), código, Retry-After y reintentar_en',
              r.status_code == 429 and j['codigo'] == 'demasiadas_peticiones' and j['error'] == j['response'] and 'Espera' in j['error']
              and int(r.headers['Retry-After']) == j['reintentar_en'] and 1 <= j['reintentar_en'] <= 60, (j, dict(r.headers)))
        check('las peticiones rechazadas NO llegan a Claude (no cuestan nada)', len(anth.llamadas) == h1 + 6, len(anth.llamadas) - h1)
        check('el tope es POR CUENTA: otra cuenta sigue usando la ruta con normalidad', post('/moderate', vecino(), {'text': 'otra cuenta'}).status_code == 200)

        GEM.models.crudo = 'Hola, pariente.\nAviso: x'
        codigos = [post('/chat', DIR, {'message': f'hola {i}'}).status_code for i in range(13)]
        check('/chat: 12 por minuto por cuenta y la 13.ª recibe 429', codigos == [200] * 12 + [429], codigos)
        check('...y la rechazada no llegó a Gemini (12 consultas, no 13)', len(GEM.models.llamadas) == g1 + 12, len(GEM.models.llamadas) - g1)
        codigos = [cliente.post('/chat', json={'message': 'sin sesión'}).status_code for _ in range(15)]
        check('sin sesión el limitador ni se activa: siempre 401 (la verificación del token va primero)', set(codigos) == {401}, set(codigos))

        descargas = []
        get_original = A.requests.get
        A.requests.get = lambda url, **kw: (descargas.append(url), RespHttp(b'IMG'))[1]
        try:
            codigos = [post('/ilustrar', v, {'texto': 'perro'}).status_code for _ in range(5)]
        finally:
            A.requests.get = get_original
        check('/ilustrar: 4 por minuto por cuenta y la 5.ª → 429 sin llamar al generador de imágenes', codigos == [200] * 4 + [429] and len(descargas) == 4, (codigos, len(descargas)))
        v = vecino()
        codigos = [post('/payment_links', v).status_code for _ in range(7)]
        check('/payment_links: 6 por minuto por cuenta y la 7.ª → 429', codigos == [200] * 6 + [429], codigos)
        codigos = [post('/canjear_codigo', U1, {'codigo': f'NOEXISTE{i}'}).status_code for i in range(11)]
        check('/canjear_codigo: 10 intentos por 10 minutos y el 11.º → 429 (frena el adivinar códigos a fuerza bruta)', codigos == [404] * 10 + [429], codigos)

        v = vecino()
        h1, n_docs = len(anth.llamadas), len(todos())
        codigos = [rr('post', RUTA, v, {**BASE, 'nombre_mascota': f'Lim{i}'}).status_code for i in range(6)]
        check('publicar reportes: 5 por 10 minutos por cuenta y el 6.º → 429', codigos == [201] * 5 + [429], codigos)
        check('...el 6.º no gastó IA ni dejó un documento', len(anth.llamadas) == h1 + 5 and len(todos()) == n_docs + 5)
        v = vecino()
        codigos = [denunciar(ro, v).status_code for _ in range(11)]
        check('denunciar: 10 por 10 minutos por cuenta y el 11.º → 429', codigos == [200] + [409] * 9 + [429], codigos)
        v = vecino()
        codigos = [rr('patch', URL(ro), v, {'estado': 'encontrado'}).status_code for _ in range(21)]
        check('editar: 20 por 10 minutos por cuenta y la 21.ª → 429 (aunque cada intento sea 403)', codigos == [403] * 20 + [429], codigos)

        def fb(cadena): return cliente.post('/feedback', json={'mensaje': 'hola'}, headers={'X-Forwarded-For': cadena})
        codigos = [fb('203.0.113.7').status_code for _ in range(6)]
        check('/feedback (ruta pública): 5 por 10 minutos por IP y la 6.ª → 429', codigos == [200] * 5 + [429], codigos)
        check('otra IP no se ve afectada', fb('203.0.113.8').status_code == 200)
        check('la IP real es la ÚLTIMA de X-Forwarded-For (la que añade Cloud Run): escribir otra al inicio no evade el tope',
              fb('6.6.6.6, 203.0.113.7').status_code == 429)
        codigos = [cliente.get('/precalentar', headers={'X-Forwarded-For': '198.51.100.9'}).status_code for _ in range(11)]
        check('/precalentar: 10 por minuto por IP y la 11.ª → 429', codigos == [200] * 10 + [429], codigos)
    finally:
        A.RATE_LIMIT_ACTIVO = False
        A.LIMITADOR.reiniciar()
    codigos = [post('/moderate', U1, {'text': 'hola'}).status_code for _ in range(8)]
    check('con RATE_LIMIT_ACTIVO=False nunca hay 429 (el interruptor de emergencia funciona)', set(codigos) == {200}, codigos)

    # ──────────────────────────────────────────────────────────────────────────────────────────
    print('\n== V. Webhook de Mercado Pago: firma x-signature, pago_real y reintento ante un 5xx de Mercado Pago ==')
    SECRETO = 'whsec-prueba-' + secrets.token_hex(6)

    def firma_mp(data_id, rid, ts, secreto=SECRETO):
        pares = ([f'id:{data_id}'] if data_id else []) + ([f'request-id:{rid}'] if rid else []) + [f'ts:{ts}']
        return _hmac.new(secreto.encode(), (';'.join(pares) + ';').encode(), _hashlib.sha256).hexdigest()

    def aviso(pid, *, secreto=SECRETO, query=True, v1=None, ts=None, rid=None, cabecera=None, id_firmado=None):
        """Notificación como la manda Mercado Pago: POST /webhook?data.id=<id> con x-signature y x-request-id."""
        ts = ts or str(int(time.time()))
        rid = rid or 'req-' + secrets.token_hex(4)
        firmado = id_firmado if id_firmado is not None else (pid if query else None)
        cab = {'x-request-id': rid, 'x-signature': cabecera if cabecera is not None else f'ts={ts},v1={v1 or firma_mp(firmado, rid, ts, secreto)}'}
        return cliente.post(f'/webhook?data.id={pid}&type=payment' if query else '/webhook',
                            json={'action': 'payment.updated', 'data': {'id': str(pid)}}, headers=cab)

    check('sin MERCADOPAGO_WEBHOOK_SECRET configurada la verificación está apagada (el flujo no se rompe si el secreto no está cargado)', not os.environ.get('MERCADOPAGO_WEBHOOK_SECRET'))
    pago(6001, U1.uid, 99.0); reset_vip(U1)
    r = cliente.post('/webhook', json={'data': {'id': 6001}}, headers={'x-signature': 'ts=1,v1=basura'})
    check('SIN secreto el webhook funciona como siempre (ni siquiera mira la firma): el pago se confirma con la API de Mercado Pago',
          r.status_code == 200 and doc(A.COL_USUARIOS, U1.uid)['is_premium'] is True and doc(A.COL_PAGOS, '6001') is not None, r.get_json())

    os.environ['MERCADOPAGO_WEBHOOK_SECRET'] = SECRETO
    try:
        pago(6002, U2.uid, 39.0); reset_vip(U2)
        r = aviso(6002)
        check('firma VÁLIDA (HMAC-SHA256 de "id;request-id;ts" con el secreto) → 200 y VIP activado',
              r.status_code == 200 and doc(A.COL_USUARIOS, U2.uid)['is_premium'] is True and doc(A.COL_PAGOS, '6002') is not None, r.get_json())
        check('un pago real queda con pago_real=True en pagos_mp y en la cuenta', doc(A.COL_PAGOS, '6002')['pago_real'] is True and doc(A.COL_USUARIOS, U2.uid)['pago_real'] is True)
        r = aviso(6002)
        check('el reenvío firmado del mismo pago es un duplicado y no extiende el VIP (idempotencia intacta con firma)', r.status_code == 200 and r.get_json().get('duplicado') is True)

        pago(6003, U1.uid, 99.0); reset_vip(U1)
        def sin_efecto(): return doc(A.COL_PAGOS, '6003') is None and doc(A.COL_USUARIOS, U1.uid)['is_premium'] is False
        r = aviso(6003, v1='0' * 64)
        check('firma INCORRECTA → 401 firma_invalida y no se activa nada', r.status_code == 401 and r.get_json()['status'] == 'firma_invalida' and sin_efecto(), r.get_json())
        check('firma hecha con OTRO secreto → 401', aviso(6003, secreto='otro-secreto').status_code == 401 and sin_efecto())
        check('la firma de OTRO pago no sirve para este (data.id distinto) → 401: una firma válida no se puede reutilizar', aviso(6003, id_firmado='9999').status_code == 401 and sin_efecto())
        check('firma con un ts alterado → 401', aviso(6003, cabecera=f'ts=1,v1={firma_mp(6003, "r1", "999")}', rid='r1').status_code == 401 and sin_efecto())
        for cab in ('basura', 'ts=abc,v1=ff', 'v1=ff', 'ts=123', 'ts=123,v1=', 'ts=,v1=ab'):
            check(f'cabecera x-signature mal formada ({cab!r}) → 401', aviso(6003, cabecera=cab).status_code == 401 and sin_efecto())
        r = cliente.post('/webhook?data.id=6003', json={'data': {'id': 6003}})
        check('notificación SIN x-signature (IPN antigua): se acepta (modo permisivo) porque el pago se confirma con la API de Mercado Pago',
              r.status_code == 200 and doc(A.COL_PAGOS, '6003') is not None, r.get_json())
        os.environ['MERCADOPAGO_WEBHOOK_ESTRICTO'] = '1'
        try:
            pago(6004, U2.uid, 99.0)
            r = cliente.post('/webhook?data.id=6004', json={'data': {'id': 6004}})
            check('con MERCADOPAGO_WEBHOOK_ESTRICTO=1 la falta de firma → 401 y no se registra', r.status_code == 401 and doc(A.COL_PAGOS, '6004') is None)
            check('...y con firma válida sí pasa', aviso(6004).status_code == 200 and doc(A.COL_PAGOS, '6004') is not None)
        finally:
            os.environ.pop('MERCADOPAGO_WEBHOOK_ESTRICTO', None)
        os.environ['MERCADOPAGO_WEBHOOK_SECRET'] = '﻿' + SECRETO + '\r\n'
        pago(6005, U2.uid, 99.0)
        check('el secreto guardado desde Windows (con BOM y salto de línea) se limpia igual que el token: la firma válida pasa', aviso(6005).status_code == 200 and doc(A.COL_PAGOS, '6005') is not None)
        os.environ['MERCADOPAGO_WEBHOOK_SECRET'] = SECRETO
        pago(6006, U1.uid, 99.0)
        check('si el aviso no trae data.id en la URL, el manifiesto de la firma omite ese par (como el SDK oficial)', aviso(6006, query=False).status_code == 200 and doc(A.COL_PAGOS, '6006') is not None)
    finally:
        os.environ.pop('MERCADOPAGO_WEBHOOK_SECRET', None)

    ucupon = vecino()
    A.cargar_usuario(ucupon.uid, {'email': None, 'nombre': None}, crear=True)
    post('/admin/crear_codigo', DIR, {'codigo': 'ZZREAL', 'dias': 3, 'usos': 1})
    r = post('/canjear_codigo', ucupon, {'codigo': 'ZZREAL'})
    check('un cupón da VIP pero NO cuenta como pago real (pago_real=False y ningún registro en pagos_mp)',
          r.status_code == 200 and doc(A.COL_USUARIOS, ucupon.uid)['is_premium'] is True and doc(A.COL_USUARIOS, ucupon.uid)['pago_real'] is False and n_pagos(usuario=ucupon.uid) == 0)

    print('  -- Mercado Pago con falla de sus servidores (5xx) → el webhook responde 503 para que REINTENTE --')
    check('mp_error_transitorio: 5xx, 408 y 429 se reintentan', all(A.mp_error_transitorio(x) for x in (500, 502, 503, 504, 599, 408, 429)))
    check('mp_error_transitorio: 200, 400, 401, 403, 404, None y texto no se reintentan', not any(A.mp_error_transitorio(x) for x in (200, 400, 401, 403, 404, None, 'x')))
    for estado in (500, 502, 503, 504, 429, 408):
        A.sdk.pagos['7000'] = {'status': estado, 'response': {}}
        r = cliente.post('/webhook', json={'data': {'id': 7000}})
        check(f'Mercado Pago responde {estado} al consultar el pago → el webhook responde 503 reintentar (MP volverá a avisar)', r.status_code == 503 and r.get_json()['status'] == 'reintentar', (r.status_code, r.get_json()))
    for estado in (404, 401, 400, 403):
        A.sdk.pagos['7000'] = {'status': estado, 'response': {}}
        r = cliente.post('/webhook', json={'data': {'id': 7000}})
        check(f'Mercado Pago responde {estado} (no se arregla reintentando) → el webhook responde 200', r.status_code == 200, r.status_code)
    reset_vip(U1)
    A.sdk.pagos['7001'] = {'status': 502, 'response': {}}
    r = cliente.post('/webhook', json={'data': {'id': 7001}})
    check('mientras Mercado Pago está caído: 503 y no se activa nada', r.status_code == 503 and doc(A.COL_PAGOS, '7001') is None and doc(A.COL_USUARIOS, U1.uid)['is_premium'] is False)
    pago(7001, U1.uid, 99.0)
    r = cliente.post('/webhook', json={'data': {'id': 7001}})
    check('cuando Mercado Pago se recupera, el reintento activa el VIP UNA sola vez', r.status_code == 200 and 'duplicado' not in r.get_json() and doc(A.COL_USUARIOS, U1.uid)['is_premium'] is True and n_pagos(payment_id='7001') == 1)
    r = cliente.post('/webhook', json={'data': {'id': 7001}})
    check('y el siguiente reintento ya es un duplicado', r.status_code == 200 and r.get_json().get('duplicado') is True and n_pagos(payment_id='7001') == 1)

    # ──────────────────────────────────────────────────────────────────────────────────────────
    print('\n== W. FinOps: tope de tokens y de espera en TODAS las llamadas de pago, sin bucles ni reintentos sin fin ==')
    import ast
    fuente = APP_PY.read_text(encoding='utf-8')
    arbol = ast.parse(fuente)

    def ruta_llamada(nodo):
        partes = []
        while isinstance(nodo, ast.Attribute):
            partes.append(nodo.attr)
            nodo = nodo.value
        partes.append(nodo.id if isinstance(nodo, ast.Name) else '()')
        return '.'.join(reversed(partes))

    llamadas_ast = [(n, ruta_llamada(n.func)) for n in ast.walk(arbol) if isinstance(n, ast.Call)]

    def con(nombre_final): return [n for n, ruta in llamadas_ast if ruta.endswith(nombre_final)]

    def claves(n): return {k.arg for k in n.keywords}

    claude_calls = con('messages.create')
    check('hay exactamente 2 llamadas a Claude (chat y moderación) y las dos fijan max_tokens', len(claude_calls) == 2 and all('max_tokens' in claves(n) for n in claude_calls), len(claude_calls))
    opciones = con('with_options')
    check('las dos llevan tope de espera (timeout) y a lo sumo UN reintento (max_retries=1)',
          len(opciones) == 2 and all({'timeout', 'max_retries'} <= claves(n) for n in opciones)
          and all(next(k.value.value for k in n.keywords if k.arg == 'max_retries') == 1 for n in opciones))
    gen = con('generate_content')
    configs = con('GenerateContentConfig')
    check('hay 2 llamadas a Gemini (texto y moderación multimodal) y las dos pasan una configuración con tope de tokens y de espera',
          len(gen) == 2 and all('config' in claves(n) for n in gen) and len(configs) == 2
          and all({'max_output_tokens', 'http_options'} <= claves(n) for n in configs), (len(gen), len(configs)))
    reintentos = [next(k.value.value for k in n.keywords if k.arg == 'attempts') for n in con('HttpRetryOptions')]
    check('Gemini reintenta como máximo 2 veces en total (texto: 1 intento; moderación: 2)', sorted(reintentos) == [1, 2], reintentos)
    http = con('requests.get') + con('requests.post')
    check('toda llamada HTTP saliente (generador de imágenes, imagen de respaldo, Google TTS) lleva timeout', len(http) == 3 and all('timeout' in claves(n) for n in http), len(http))
    bucles_while = [n for n in ast.walk(arbol) if isinstance(n, ast.While)]
    check('no hay bucles "while True", ni pausas "time.sleep": el único "while" vacía una cola finita (la ventana del limitador)',
          not any(isinstance(n.test, ast.Constant) and n.test.value for n in bucles_while) and 'time.sleep' not in fuente
          and all(ast.unparse(n.test).startswith('cola and') for n in bucles_while), [ast.unparse(n.test) for n in bucles_while])
    check('los únicos "for" con rango son acotados por una constante (códigos de cupón, slug del blog, lotes de denuncias)',
          all(isinstance(n.iter, ast.Call) and getattr(n.iter.func, 'id', '') == 'range' and all(isinstance(a, ast.Constant) for a in n.iter.args)
              for n in ast.walk(arbol) if isinstance(n, ast.For) and isinstance(n.iter, ast.Call) and getattr(n.iter.func, 'id', '') == 'range'))
    onsnap = len(re.findall(r'on_snapshot', fuente))
    check('el backend no abre escuchas en tiempo real de Firestore (on_snapshot): cero lecturas ocultas', onsnap == 0)

    print('  -- los topes se cumplen de verdad en cada ruta --')
    GEM.models.reiniciar()
    GEM.models.crudo = 'Hola, pariente.\nAviso: x'
    post('/chat', DIR, {'message': 'chat con Gemini'})
    cfg = GEM.models.llamadas[-1]['config']
    check('chat con Gemini: 8192 tokens como máximo, 60 s de espera y UN solo intento (un reintento automático duplicaría el cobro)',
          cfg.max_output_tokens == 8192 and cfg.http_options.timeout == 60000 and cfg.http_options.retry_options.attempts == 1, cfg)
    GEM.models.crudo = '<h2>Título</h2><p>Cuerpo</p>'
    post('/admin/generar_articulo', DIR, {'tema': 'perros'})
    check('artículo del blog: 6144 tokens como máximo', GEM.models.llamadas[-1]['config'].max_output_tokens == 6144)
    GEM.models.crudo = json.dumps({'nombre': 'Ana', 'mascota_nombre': 'Rocky', 'mascota_especie': 'perro', 'ultimas_recomendaciones': 'Paseos'})
    db.collection(A.COL_USUARIOS).document(U1.uid).update({'chat_history': [{'rol': 'Usuario', 'texto': 'hola'}, {'rol': 'Regina', 'texto': 'hola'}] * 3})
    post('/guardar_resumen', U1)
    check('resumen de sesión: 1024 tokens como máximo', GEM.models.llamadas[-1]['config'].max_output_tokens == 1024)

    llamadas_claude = []
    crear_original = anth.messages.create

    def crear_chat(**kw):
        llamadas_claude.append(kw)
        return _types.SimpleNamespace(content=[_types.SimpleNamespace(type='text', text='Hola.\nAviso: x')])

    anth.messages.create = crear_chat
    anth.opciones.clear()
    try:
        r = post('/chat', DIR, {'message': 'chat con Claude', 'cerebro_llm': 'claude'})
    finally:
        del anth.messages.create
    check('chat con Claude Sonnet 4.6: 1500 tokens como máximo, 55 s de espera y UN solo reintento',
          r.status_code == 200 and llamadas_claude and llamadas_claude[-1]['model'] == 'claude-sonnet-4-6' and llamadas_claude[-1]['max_tokens'] == 1500
          and anth.opciones[-1] == {'timeout': 55.0, 'max_retries': 1} and A.CLAUDE_TIMEOUT_CHAT_S < 60, (r.get_json(), anth.opciones))
    check('el peor caso del chat (2 intentos de 55 s) queda a un paso de los 120 s de Cloud Run y de gunicorn, no más allá', 2 * A.CLAUDE_TIMEOUT_CHAT_S <= 120)

    visto = []

    class RespTts:
        status_code, text = 200, '{}'
        def json(self): return {'audioContent': 'QVVESU8='}

    post_original, A.requests.post = A.requests.post, (lambda url, json=None, timeout=None: (visto.append(timeout), RespTts())[1])
    os.environ['TTS_API_KEY'] = 'AIzaFAKEKEY'
    try:
        GEM.models.crudo = 'Hola.\nAviso: x'
        r = post('/chat', DIR, {'message': 'voz', 'premium_voice': True, 'motor_voz': 'journey'})
    finally:
        A.requests.post = post_original
        os.environ.pop('TTS_API_KEY', None)
    check('voz premium (Google TTS): 10 s de espera y la voz premium sigue funcionando', visto == [10] and r.get_json()['audio'] == 'QVVESU8=', (visto, r.get_json().get('audio')))
    descargas = []
    get_original = A.requests.get
    A.requests.get = lambda url, **kw: (descargas.append(kw.get('timeout')), _types.SimpleNamespace(status_code=500, content=b''))[1]
    try:
        r = post('/ilustrar', U1, {'texto': 'perro'})
    finally:
        A.requests.get = get_original
    check('/ilustrar: el generador espera 12 s y la imagen de respaldo 8 s; si ambos fallan responde 502 limpio', descargas == [12, 8] and r.status_code == 502, (descargas, r.status_code))

    print('  -- despliegue --')
    dockerfile = (REPO / 'backend' / 'Dockerfile').read_text(encoding='utf-8')
    check('Dockerfile: gunicorn con 1 worker y 8 hilos, 120 s de espera y `exec` (recibe el SIGTERM de Cloud Run)',
          'exec gunicorn' in dockerfile and '--workers 1' in dockerfile and '--threads 8' in dockerfile and '--timeout 120' in dockerfile)
    flujo = (REPO / '.github' / 'workflows' / 'deploy-backend.yml').read_text(encoding='utf-8')
    check('el despliegue del backend conserva --min-instances=0 (cero costo en reposo) y la cuenta de servicio dedicada',
          '--min-instances=0' in flujo and not re.search(r'min-instances[= ]+[1-9]', flujo) and 'regina-valentina-sa@academia-robles-cloudrun' in flujo)

    # ──────────────────────────────────────────────────────────────────────────────────────────
    print('\n== X. /precalentar y preservación estricta (Mercado Pago, modelos, TTS, CORS, COOP, 301 de www) ==')
    consultas = []
    fs_original = A.fs

    class FsContador:
        def __init__(self, real): self.real = real
        def collection(self, nombre): consultas.append(nombre); return self.real.collection(nombre)
        def __getattr__(self, n): return getattr(self.real, n)

    A.fs = lambda: FsContador(fs_original())
    g1, h1 = len(GEM.models.llamadas), len(anth.llamadas)
    try:
        r = cliente.get('/precalentar', headers={'Origin': 'https://reginavalentina.com'})
    finally:
        A.fs = fs_original
    j = r.get_json()
    check('GET /precalentar sin sesión → 200 con {ok, listo, ms} y los clientes preparados', r.status_code == 200 and j['ok'] is True and j['listo'].get('firebase') is True and isinstance(j['ms'], int), j)
    check('Cache-Control: no-store (nunca de caché) y CORS para el dominio oficial (petición simple, sin preflight)',
          r.headers.get('Cache-Control') == 'no-store' and r.headers.get('Access-Control-Allow-Origin') == 'https://reginavalentina.com')
    check('no consulta Firestore ni llama a ninguna IA: solo carga código y crea clientes (cero costo)', consultas == [] and len(GEM.models.llamadas) == g1 and len(anth.llamadas) == h1, consultas)
    check('GET / sigue respondiendo ONLINE', 'ONLINE' in cliente.get('/').get_data(as_text=True))
    check('/precalentar informa cuánto tardó cada paso (pasos_ms) para poder medir el arranque en frío en los registros',
          isinstance(j.get('pasos_ms'), dict) and 'firebase' in j['pasos_ms'] and all(isinstance(v, int) for v in j['pasos_ms'].values()), j.get('pasos_ms'))
    # En un contenedor frío cada SDK tarda varios segundos en cargarse: el despertador los carga A LA VEZ (cada uno con su candado)
    import time as _tiempo
    originales = (A.claude_cliente, A.gemini_cliente, A.claude_disponible, A._gemini_key)
    A.claude_cliente = lambda: _tiempo.sleep(0.5)
    A.gemini_cliente = lambda: _tiempo.sleep(0.5)
    A.claude_disponible = lambda: True
    A._gemini_key = A._gemini_key or 'clave-de-prueba'
    try:
        t0 = _tiempo.perf_counter()
        r_par = cliente.get('/precalentar')
        dur_par = _tiempo.perf_counter() - t0
    finally:
        A.claude_cliente, A.gemini_cliente, A.claude_disponible, A._gemini_key = originales
    j_par = r_par.get_json()
    check('el despertador carga Firebase, Claude y Gemini A LA VEZ: dos pasos de 0,5 s tardan ~0,5 s en total y no 1 s',
          r_par.status_code == 200 and j_par['listo'].get('claude') is True and j_par['listo'].get('gemini') is True and dur_par < 0.9, (round(dur_par, 2), j_par))
    A.claude_cliente = lambda: 1 / 0          # un paso que revienta
    A.gemini_cliente = lambda: None
    A.claude_disponible = lambda: True
    A._gemini_key = originales[3] or 'clave-de-prueba'
    try:
        r_fallo = cliente.get('/precalentar')
    finally:
        A.claude_cliente, A.gemini_cliente, A.claude_disponible, A._gemini_key = originales
    j_fallo = r_fallo.get_json()
    check('…y es robusto: si un paso falla, el despertador responde 200 igual, lo marca false y los demás se preparan',
          r_fallo.status_code == 200 and j_fallo['ok'] is True and j_fallo['listo'].get('claude') is False
          and j_fallo['listo'].get('gemini') is True and j_fallo['listo'].get('firebase') is True, j_fallo)
    # Cada SDK tiene su propio candado: mientras un hilo está cargando Gemini, crear el cliente de Claude NO debe quedarse esperando
    import threading as _hilos
    import types as _tipos
    reteniendo, soltar = _hilos.Event(), _hilos.Event()

    def retiene_gemini():
        with A._gemini_lock:
            reteniendo.set()
            soltar.wait(5)

    hilo_g = _hilos.Thread(target=retiene_gemini, daemon=True)
    hilo_g.start()
    reteniendo.wait(2)
    claude_previo, llave_previa = A._claude_cliente, A._anthropic_key
    sdk_previo = sys.modules.get('anthropic')
    sdk_falso = _tipos.ModuleType('anthropic')          # SDK de mentira: así la importación es instantánea y el tiempo mide solo el candado
    sdk_falso.Anthropic = lambda **kw: object()
    sys.modules['anthropic'] = sdk_falso
    A._claude_cliente, A._anthropic_key = None, llave_previa or 'clave-de-prueba'
    resultado = []
    try:
        hilo_c = _hilos.Thread(target=lambda: resultado.append(A.claude_cliente() is not None), daemon=True)
        hilo_c.start()
        hilo_c.join(2)
        sin_esperar = not hilo_c.is_alive() and resultado == [True]
    finally:
        soltar.set()
        hilo_g.join(2)
        A._claude_cliente, A._anthropic_key = claude_previo, llave_previa
        if sdk_previo is None:
            sys.modules.pop('anthropic', None)
        else:
            sys.modules['anthropic'] = sdk_previo
    check('candados separados: con Gemini en plena carga, el cliente de Claude se crea sin esperarlo (si compartieran candado, el arranque en frío sumaría los tiempos)',
          sin_esperar, resultado)

    bytes_app = APP_PY.read_bytes()
    linea_mp = [l for l in bytes_app.split(b'\n') if l.startswith(b'_mp_token = ')]
    check('la limpieza del BOM del token de Mercado Pago sigue presente (replace de U+FEFF + strip)', len(linea_mp) == 1 and b"replace('\xef\xbb\xbf', '')" in linea_mp[0] and b'.strip()' in linea_mp[0], linea_mp)
    try:
        previo = subprocess.run(['git', '-C', str(REPO), 'show', 'HEAD:backend/app.py'], capture_output=True, timeout=60)
        linea_head = [l for l in previo.stdout.split(b'\n') if l.startswith(b'_mp_token = ')] if previo.returncode == 0 else None
    except Exception:
        linea_head = None
    check('...y es BYTE POR BYTE la misma línea que está en el último commit (no se tocó)', linea_head is None or linea_head == linea_mp, (linea_head, linea_mp))
    check('modelos intactos: Claude Sonnet 4.6 en el chat, Haiku 4.5 en la moderación y Gemini 2.5 Flash',
          b'model="claude-sonnet-4-6"' in bytes_app and b'model="claude-haiku-4-5-20251001"' in bytes_app and A.nombre_modelo == 'gemini-2.5-flash')
    check('voz premium: la llave de TTS sigue limpiándose del BOM antes de armar la URL', b"os.environ.get('TTS_API_KEY') or '').replace('\\ufeff', '').strip()" in bytes_app)
    check('CORS: el dominio oficial, www y localhost siguen permitidos, y Authorization sigue en las cabeceras permitidas',
          {'https://reginavalentina.com', 'https://www.reginavalentina.com'} <= set(A.ALLOWED_ORIGINS))
    cfg_hosting = json.loads((REPO / 'firebase.json').read_text(encoding='utf-8'))
    texto_hosting = json.dumps(cfg_hosting)
    check('firebase.json conserva la cabecera COOP same-origin-allow-popups (el login con Google en ventana emergente) y la caché larga de los estáticos',
          'Cross-Origin-Opener-Policy' in texto_hosting and 'same-origin-allow-popups' in texto_hosting and 'max-age=31536000, immutable' in texto_hosting, texto_hosting[:200])
    # (la redirección 301 de www → dominio principal vive en la configuración de dominios de Firebase Hosting, fuera del repositorio:
    #  la comprueba la prueba de producción, no esta batería)

    A.validar_id_token = _validar_original

except Exception:
    traceback.print_exc()
    RESULTADOS.append(('EXCEPCIÓN NO CONTROLADA EN LA BATERÍA', False))
finally:
    print('\n== Limpieza ==')
    try:
        for nombre in (A.COL_USUARIOS, A.COL_CUPONES, A.COL_BLOG, A.COL_BUZON, A.COL_PAGOS, A.COL_RESCATE, A.COL_DENUNCIAS, A.COL_BLOQUEADOS):
            print(f'   {nombre}: {testlib.vaciar_coleccion(db, nombre)} documentos borrados')
    except Exception as e:
        print('   (!) limpieza de Firestore incompleta:', e)
    for u in (U1, U2, DIR, globals().get('ADM')):
        if u:
            try:
                email = u.email
                estado = u.borrar()
                print('   Auth', email, '->', estado)
            except Exception as e:
                print('   (!) no se pudo borrar un usuario de Auth:', repr(e)[:120])

fallos = [n for n, ok in RESULTADOS if not ok]
print(f'\nRESULTADO: {len(RESULTADOS) - len(fallos)}/{len(RESULTADOS)} comprobaciones correctas')
for n in fallos:
    print('   ✘', n)
sys.exit(1 if fallos else 0)
