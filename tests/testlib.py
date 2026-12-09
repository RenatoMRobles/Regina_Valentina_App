"""Utilidades de las pruebas del backend: credenciales, usuarios desechables de Auth y limpieza.

Solo toca el proyecto regina-valentina-app (Auth y Firestore). Los datos de prueba viven en colecciones con
prefijo zz_test_ y los usuarios de Auth usan el dominio reservado example.com; todo se borra al terminar.

Las credenciales salen de `gcloud auth print-access-token` (la sesión de quien corre las pruebas): no hay llaves ni
secretos en el repositorio. La clave web de Firebase de abajo es pública por diseño: es la misma que ya va en el
frontend (frontend/rescate.html) y solo identifica el proyecto ante Firebase Auth.
"""
import datetime
import json
import secrets
import subprocess
import time

import requests

PROJECT = 'regina-valentina-app'
WEB_API_KEY = 'AIzaSyBLFAnOOc51GdRHoCMUyUO_SmuR8Vnen24'   # clave web pública: la misma que ya usa el frontend


def access_token():
    r = subprocess.run('gcloud auth print-access-token', capture_output=True, text=True, shell=True)
    tok = r.stdout.strip()
    if not tok:
        raise RuntimeError('gcloud no devolvió token: ' + r.stderr[:200])
    return tok


def credenciales_gcloud():
    """Credenciales de Google para Firestore y Storage que se RENUEVAN SOLAS.

    Un token de `gcloud` dura 1 hora y el que gcloud tiene guardado puede estar casi vencido cuando arranca la prueba. Con un
    token fijo (`Credentials(token=...)`), una corrida de 10 minutos que cruza esa caducidad empieza a recibir 401 a la mitad y su
    limpieza no puede borrar lo que creó (pasó el 2026-12-08: quedaron reportes de prueba en el feed público). Aquí se le vuelve a
    pedir el token a gcloud cada ~75 s: gcloud devuelve el que tiene guardado mientras le quede vida y renueva el suyo antes de que
    caduque.

    El proyecto de cuota va DENTRO de las credenciales (`quota_project_id`) y NO en `ClientOptions(quota_project_id=...)`: esa
    opción hace que google-auth cree una copia (`with_quota_project`) que pierde la renovación y vuelve a ser un token fijo."""
    from google.oauth2.credentials import Credentials

    def renovar(request=None, scopes=None):
        # google-auth da un token por vencido 3 min 45 s antes de su fecha: con una fecha a 5 min se vuelve a pedir cada ~75 s
        vence = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(minutes=5)
        return access_token(), vence

    token, vence = renovar()
    return Credentials(token=token, expiry=vence, refresh_handler=renovar, quota_project_id=PROJECT)


def admin_headers():
    return {'Authorization': 'Bearer ' + access_token(), 'x-goog-user-project': PROJECT,
            'Content-Type': 'application/json'}


def _post_con_reintentos(url, intentos=4, **kw):
    """POST a una API de Google con hasta `intentos` intentos ante 429/5xx o cortes de red (el servicio devuelve 503 a veces).
    Es solo para las pruebas: la app de producción no usa esta función."""
    ultimo = None
    for n in range(intentos):
        try:
            r = requests.post(url, timeout=30, **kw)
            if r.status_code not in (429, 500, 502, 503, 504):
                return r
            ultimo = r
        except requests.RequestException as err:
            ultimo = err
        time.sleep(1.5 * (n + 1))
    if isinstance(ultimo, Exception):
        raise ultimo
    return ultimo


def firestore_client():
    from google.cloud import firestore
    return firestore.Client(project=PROJECT, credentials=credenciales_gcloud())


class UsuarioAuth:
    """Usuario desechable de Firebase Auth (correo+contraseña) con su ID token real."""

    def __init__(self, etiqueta, verificado=False):
        self.email = f'zz-test-{etiqueta}-{secrets.token_hex(4)}@example.com'
        self.password = secrets.token_urlsafe(18)
        self.uid = None
        self.token = None
        self.verificado = verificado

    def crear(self):
        r = _post_con_reintentos(f'https://identitytoolkit.googleapis.com/v1/accounts:signUp?key={WEB_API_KEY}',
                                 json={'email': self.email, 'password': self.password, 'returnSecureToken': True})
        r.raise_for_status()
        datos = r.json()
        self.uid = datos['localId']
        self.token = datos['idToken']
        if self.verificado:
            self.marcar_verificado()
            self.renovar()
        return self

    def marcar_verificado(self):
        r = _post_con_reintentos(f'https://identitytoolkit.googleapis.com/v1/projects/{PROJECT}/accounts:update',
                                 headers=admin_headers(), json={'localId': self.uid, 'emailVerified': True})
        r.raise_for_status()

    def renovar(self):
        r = _post_con_reintentos(f'https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={WEB_API_KEY}',
                                 json={'email': self.email, 'password': self.password, 'returnSecureToken': True})
        r.raise_for_status()
        self.token = r.json()['idToken']
        return self.token

    def borrar(self):
        if not self.uid:
            return
        r = _post_con_reintentos(f'https://identitytoolkit.googleapis.com/v1/projects/{PROJECT}/accounts:delete',
                                 headers=admin_headers(), json={'localId': self.uid})
        self.uid = None
        return r.status_code

    def bearer(self):
        return {'Authorization': 'Bearer ' + self.token}


def vaciar_coleccion(db, nombre):
    """Borra una colección de prueba y, si la tiene, la subcolección `denunciantes` de cada documento."""
    n = 0
    for doc in db.collection(nombre).stream():
        for sub in doc.reference.collections():
            for hijo in sub.stream():
                hijo.reference.delete()
        doc.reference.delete()
        n += 1
    return n
