"""Backend REAL de la app (backend/app.py) para las pruebas de navegador del E2E.

- Firestore, Storage y Auth REALES de regina-valentina-app, con las credenciales de gcloud. Los reportes de prueba viven en
  red_rescate (el navegador los lee directo de ahí, con las reglas reales) y sus fotos en red_rescate/<id>-*; todo lo demás
  (usuarios, cupones, blog, buzón, pagos, denuncias y bloqueados) va a colecciones aisladas zz_test_<sufijo>_*.
- Los tokens son ID tokens reales de usuarios desechables @example.com y se verifican con verify_id_token de verdad.
- Se simulan SOLO: las IA de moderación (deterministas, para no gastar consultas de pago) y la condición "cuenta de Google"
  (los correos zz-test-n* no la tienen).
- Administración: RESCATE_ADMINS (lo fija quien arranca este proceso) lista el correo verificado del administrador de prueba.
- El limitador de frecuencia está APAGADO por omisión (las pruebas repiten acciones); REGINA_TEST_RATE_LIMIT=1 lo enciende.

Palabras clave del texto de un reporte que cambian el veredicto simulado:
    EXTORSION / VENDO   → la moderación de texto (Claude Haiku) lo bloquea
    IA-CAIDA            → la moderación de texto falla (se publica sin revisar, marcado moderado=False)
    FOTO-MALA           → Gemini dice que la foto NO es apta para todo público
    FOTO-MEME           → Gemini dice que la foto NO es coherente con una mascota
    GEMINI-CAIDO        → la llamada a Gemini falla (la foto queda en cuarentena sin revisar)

Uso: python -I tests/e2e/serve_test_backend.py        (escucha en 127.0.0.1:5000)
"""
import importlib.util
import json
import os
import secrets
import sys
import types
from pathlib import Path

AQUI = Path(__file__).resolve().parent
REPO = AQUI.parent.parent
sys.path.insert(0, str(AQUI.parent))
os.environ.update({'GEMINI_API_KEY': 'fake', 'MERCADOPAGO_ACCESS_TOKEN': 'TEST-fake'})
os.environ.pop('ANTHROPIC_API_KEY', None)
import testlib  # noqa: E402

spec = importlib.util.spec_from_file_location('regina_app', str(REPO / 'backend' / 'app.py'))
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)
A.RATE_LIMIT_ACTIVO = os.environ.get('REGINA_TEST_RATE_LIMIT') == '1'

# Colecciones aisladas para todo lo que NO es la Red de Rescate (esa se queda en red_rescate: el navegador la lee directo)
SUF = secrets.token_hex(3)
(A.COL_USUARIOS, A.COL_CUPONES, A.COL_BLOG, A.COL_BUZON, A.COL_PAGOS, A.COL_DENUNCIAS, A.COL_BLOQUEADOS) = (
    f'zz_test_{SUF}_{n}' for n in ('usuarios', 'cupones', 'blog', 'buzon', 'pagos', 'denuncias', 'bloqueados'))
A._firestore_client = testlib.firestore_client()

# Storage real, con las credenciales de gcloud (el backend de verdad usa la cuenta de servicio de Cloud Run)
from google.cloud import storage as gcs  # noqa: E402
from google.oauth2.credentials import Credentials  # noqa: E402
from google.api_core.client_options import ClientOptions  # noqa: E402
_cliente = gcs.Client(project=testlib.PROJECT, credentials=Credentials(token=testlib.access_token()),
                      client_options=ClientOptions(quota_project_id=testlib.PROJECT))
_cubeta = _cliente.bucket(A.FIREBASE_STORAGE_BUCKET)
A.bucket_fotos = lambda: _cubeta

# Sesión: ID token real; solo la marca "cuenta de Google" se simula (los correos de correo+contraseña no la traen)
_validar_original = A.validar_id_token


def _validar(token):
    ses = _validar_original(token)
    if ses['email'].startswith('zz-test-'):
        ses['google'] = not ses['email'].startswith('zz-test-n')
    return ses


A.validar_id_token = _validar


# Moderación de TEXTO simulada y determinista (en producción es Claude Haiku)
def _moderar(texto):
    t = (texto or '').upper()
    if 'EXTORSION' in t or 'VENDO' in t:
        return {'approved': False, 'motivo_ia': 'Simulado: parece una venta o una extorsion.', 'estado_moderacion': 'cuarentena', 'moderado': True}
    if 'IA-CAIDA' in t:
        return {'approved': True, 'motivo_ia': None, 'estado_moderacion': 'publicado', 'moderado': False}
    return {'approved': True, 'motivo_ia': None, 'estado_moderacion': 'publicado', 'moderado': True}


A.moderar_texto = _moderar


# Moderación de TEXTO + FOTO simulada: se reemplaza el cliente de Gemini, así corre el código REAL de moderar_texto_y_foto
class _ModelosFalsos:
    def generate_content(self, model=None, contents=None, config=None, **kw):
        texto = str(contents[1] if len(contents) > 1 else '').upper()
        if 'GEMINI-CAIDO' in texto:
            raise RuntimeError('503 UNAVAILABLE (simulado)')
        veredicto = {'texto_ok': 'EXTORSION' not in texto and 'VENDO' not in texto,
                     'imagen_apta': 'FOTO-MALA' not in texto, 'imagen_coherente': 'FOTO-MEME' not in texto,
                     'motivo_texto': 'Simulado: parece una venta o una extorsion.' if ('EXTORSION' in texto or 'VENDO' in texto) else '',
                     'motivo_imagen': 'Simulado: la foto muestra contenido explícito.' if 'FOTO-MALA' in texto else
                                      ('Simulado: la foto es un meme sin ninguna mascota.' if 'FOTO-MEME' in texto else '')}
        fin = types.SimpleNamespace(name='STOP')
        return types.SimpleNamespace(text=json.dumps(veredicto), candidates=[types.SimpleNamespace(finish_reason=fin)], prompt_feedback=None)


A._gemini_client = types.SimpleNamespace(models=_ModelosFalsos())

if __name__ == '__main__':
    from werkzeug.serving import make_server
    print(f'[shim] backend real en http://127.0.0.1:5000 (colecciones de prueba zz_test_{SUF}_*; red_rescate real)', flush=True)
    make_server('127.0.0.1', 5000, A.app, threaded=True).serve_forever()
