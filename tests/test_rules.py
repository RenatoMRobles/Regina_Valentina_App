"""Prueba las reglas de Firestore y de Storage con la API de evaluación de Firebase Rules (sin emulador ni Java).

Uso:  python -I tests/test_rules.py            (evalúa firestore.rules y storage.rules de la raíz del repositorio)
      python -I tests/test_rules.py <firestore.rules> <storage.rules>

SOLO EVALÚA las reglas contra casos inventados: no lee ni escribe ningún dato. Proyecto fijo: regina-valentina-app.
Las credenciales salen de `gcloud auth print-access-token` (testlib.access_token); no se imprime ningún token.
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
AQUI = Path(__file__).resolve().parent
REPO = AQUI.parent
sys.path.insert(0, str(AQUI))
import testlib   # noqa: E402

FIRESTORE_PATH = sys.argv[1] if len(sys.argv) > 2 else str(REPO / "firestore.rules")
STORAGE_PATH = sys.argv[2] if len(sys.argv) > 2 else str(REPO / "storage.rules")
PROJECT = "regina-valentina-app"
DOCS = "/databases/(default)/documents"
BUCKET = "regina-valentina-app.firebasestorage.app"
TOKEN = testlib.access_token()

GOOGLE = {"uid": "u-google", "token": {"email": "alguien@example.com", "email_verified": True,
          "firebase": {"identities": {"google.com": ["111"], "email": ["alguien@example.com"]}, "sign_in_provider": "google.com"}}}
PASSWORD_ONLY = {"uid": "u-pass", "token": {"email": "pass@example.com", "email_verified": False,
                 "firebase": {"identities": {"email": ["pass@example.com"]}, "sign_in_provider": "password"}}}
ADMIN = {"uid": "u-admin", "token": {"email": "direccion@roblesbienestar.com", "email_verified": True,
         "firebase": {"identities": {"google.com": ["222"]}, "sign_in_provider": "google.com"}}}
ADMIN_SIN_VERIFICAR = {"uid": "u-fake", "token": {"email": "direccion@roblesbienestar.com", "email_verified": False,
                       "firebase": {"identities": {"email": ["direccion@roblesbienestar.com"]}, "sign_in_provider": "password"}}}
NOW = "2026-12-07T16:00:00Z"


def reporte(**extra):
    base = {
        "id": "r1", "nombre_mascota": "Firulais", "especie": "perro", "estado": "perdido",
        "zona": "Coyoacán", "descripcion": "Perro café con collar rojo", "contacto": "5512345678",
        "foto_url": None, "publicado_por_uid": "u-google", "publicado_por_nombre": "Alguien",
        "fecha": NOW, "fecha_iso": "2026-12-07T16:00:00.000Z", "activo": True,
        "estado_moderacion": "publicado", "motivo_ia": None, "aprobado": True, "moderado": True,
    }
    base.update(extra)
    return base


def caso(nombre, esperado, metodo, ruta, auth=None, existente=None, nuevo=None, storage=False, consulta=None):
    path = f"/b/{BUCKET}/o/{ruta}" if storage else f"{DOCS}/{ruta}"
    req = {"method": metodo, "path": path, "time": NOW}
    if auth is not None:
        req["auth"] = auth
    if consulta is not None:
        # Solo las LISTAS de Firestore traen consulta (`request.query`): {"limit": n} es lo que pone `.limit(n)` en el cliente.
        # Una lista sin `.limit(...)` se simula SIN este campo (o con {}): `request.query.limit` no existe.
        req["query"] = consulta
    if nuevo is not None:
        req["resource"] = {"data": nuevo} if not storage else nuevo
    tc = {"expectation": esperado, "request": req, "expressionReportLevel": "NONE"}
    if existente is not None:
        tc["resource"] = {"data": existente}
    return nombre, tc


PUBLICADO = reporte()
CUARENTENA = reporte(estado_moderacion="cuarentena", aprobado=False)
INACTIVO = reporte(activo=False)
# Marcas que el backend agrega en este ciclo (ninguna cambia quién puede leer o escribir)
CUARENTENA_IA = reporte(estado_moderacion="cuarentena", aprobado=False, origen_cuarentena="ia", cuarentena_en=NOW,
                        motivo_ia="Foto no apta para todo público: contenido explícito.")
CUARENTENA_DENUNCIAS = reporte(estado_moderacion="cuarentena", aprobado=False, origen_cuarentena="denuncias", cuarentena_en=NOW,
                               denuncias_total=5, denuncias_motivos={"spam": 5}, resumen_denuncias="Auto-cuarentena: 5 cuentas distintas denunciaron este reporte.")
CUARENTENA_BLOQUEADO = reporte(estado_moderacion="cuarentena", aprobado=False, origen_cuarentena="autor_bloqueado", cuarentena_en=NOW)
REVISADO = reporte(revisado_por_admin=True, revisado_en=NOW, aprobado_por="administrador", aprobado_en=NOW)
FOTO = "red_rescate/r1-1a2b3c4d.jpg"
IMG = {"contentType": "image/jpeg", "size": 120000}
# Consultas reales de frontend/rescate.html: el feed pide `.limit(120)` y el panel de cuarentena `.limit(ADMIN_QUARANTINE_LIMIT = 100)`.
# La regla exige `request.query.limit <= 150` en las listas (COTA_LISTA); un `get` de un documento suelto no trae consulta.
COTA_LISTA = 150
LISTA_FEED = {"limit": 120}
LISTA_PANEL = {"limit": 100}
DENUNCIA = {"reporte_id": "r1", "total": 2, "pendientes": 2, "motivos": {"spam": 2}, "ultima": NOW}
DENUNCIANTE = {"uid": "u-google", "motivo": "spam", "fecha": NOW}
BLOQUEO = {"uid": "u-google", "nombre": "Alguien", "motivo": "Spam", "accion": "ocultar", "reportes_afectados": 2, "bloqueado_por_uid": "u-admin", "bloqueado_en": NOW}

FIRESTORE = [
    # ── Lectura pública del feed (sin sesión) ──
    caso("anónimo lee reporte publicado (get)", "ALLOW", "get", "red_rescate/r1", None, PUBLICADO),
    caso("anónimo lista reportes publicados (list, el feed: .limit(120))", "ALLOW", "list", "red_rescate/r1", None, PUBLICADO, consulta=LISTA_FEED),
    caso("usuario con Google lee reporte publicado", "ALLOW", "get", "red_rescate/r1", GOOGLE, PUBLICADO),
    caso("anónimo lee un reporte publicado que la administración ya revisó (marcas de revisión)", "ALLOW", "get", "red_rescate/r1", None, REVISADO),
    caso("anónimo NO lee cuarentena", "DENY", "get", "red_rescate/r1", None, CUARENTENA),
    caso("anónimo NO lista cuarentena (aunque traiga un límite válido)", "DENY", "list", "red_rescate/r1", None, CUARENTENA, consulta=LISTA_PANEL),
    caso("anónimo NO lee cuarentena de la IA (con su motivo)", "DENY", "get", "red_rescate/r1", None, CUARENTENA_IA),
    caso("anónimo NO lee cuarentena por denuncias (con su resumen)", "DENY", "get", "red_rescate/r1", None, CUARENTENA_DENUNCIAS),
    caso("anónimo NO lee reportes ocultos por el bloqueo de su autor", "DENY", "get", "red_rescate/r1", None, CUARENTENA_BLOQUEADO),
    caso("anónimo NO lee reporte inactivo", "DENY", "get", "red_rescate/r1", None, INACTIVO),
    caso("usuario normal NO lee cuarentena", "DENY", "get", "red_rescate/r1", GOOGLE, CUARENTENA),
    caso("usuario normal NO lee cuarentena por denuncias", "DENY", "get", "red_rescate/r1", GOOGLE, CUARENTENA_DENUNCIAS),
    caso("el autor NO lee su propio reporte en cuarentena", "DENY", "get", "red_rescate/r1", GOOGLE, {**CUARENTENA, "publicado_por_uid": "u-google"}),
    caso("el autor NO lee su propio reporte oculto por bloqueo", "DENY", "get", "red_rescate/r1", GOOGLE, {**CUARENTENA_BLOQUEADO, "publicado_por_uid": "u-google"}),
    caso("admin lee cuarentena", "ALLOW", "get", "red_rescate/r1", ADMIN, CUARENTENA),
    caso("admin lee cuarentena de la IA (panel de auditoría)", "ALLOW", "get", "red_rescate/r1", ADMIN, CUARENTENA_IA),
    caso("admin lee cuarentena por denuncias (panel de auditoría)", "ALLOW", "get", "red_rescate/r1", ADMIN, CUARENTENA_DENUNCIAS),
    caso("admin lee reportes ocultos por bloqueo", "ALLOW", "get", "red_rescate/r1", ADMIN, CUARENTENA_BLOQUEADO),
    caso("admin lista cuarentena (panel de auditoría: .limit(100))", "ALLOW", "list", "red_rescate/r1", ADMIN, CUARENTENA, consulta=LISTA_PANEL),
    caso("admin sin correo verificado NO lee cuarentena", "DENY", "get", "red_rescate/r1", ADMIN_SIN_VERIFICAR, CUARENTENA),
    caso("admin sin correo verificado NO lista cuarentena (aunque traiga un límite válido)", "DENY", "list", "red_rescate/r1", ADMIN_SIN_VERIFICAR, CUARENTENA, consulta=LISTA_PANEL),
    # ── Cota de paginación: `get` y `list` van separados; las listas EXIGEN `.limit(n)` con n <= 150 ──
    caso("get sigue sin necesitar consulta ni límite (la cota solo rige en las listas): anónimo lee publicado", "ALLOW", "get", "red_rescate/r1", None, PUBLICADO),
    caso("get sigue sin necesitar consulta ni límite: admin lee cuarentena", "ALLOW", "get", "red_rescate/r1", ADMIN, CUARENTENA),
    caso("lista del feed con el límite del feed (120) pasa", "ALLOW", "list", "red_rescate/r1", None, PUBLICADO, consulta={"limit": 120}),
    caso("lista con el límite del panel (100) pasa para el admin", "ALLOW", "list", "red_rescate/r1", ADMIN, CUARENTENA, consulta={"limit": 100}),
    caso("lista con un límite chico (1) pasa", "ALLOW", "list", "red_rescate/r1", None, PUBLICADO, consulta={"limit": 1}),
    caso(f"lista con el límite justo en la cota ({COTA_LISTA}) pasa", "ALLOW", "list", "red_rescate/r1", None, PUBLICADO, consulta={"limit": COTA_LISTA}),
    caso(f"admin: lista con el límite justo en la cota ({COTA_LISTA}) pasa", "ALLOW", "list", "red_rescate/r1", ADMIN, CUARENTENA, consulta={"limit": COTA_LISTA}),
    caso("usuario con Google lista el feed con límite 120", "ALLOW", "list", "red_rescate/r1", GOOGLE, PUBLICADO, consulta=LISTA_FEED),
    caso("lista SIN límite (sin consulta) se rechaza: anónimo", "DENY", "list", "red_rescate/r1", None, PUBLICADO),
    caso("lista con consulta vacía (sin .limit) se rechaza: anónimo", "DENY", "list", "red_rescate/r1", None, PUBLICADO, consulta={}),
    caso("lista SIN límite se rechaza: usuario con Google", "DENY", "list", "red_rescate/r1", GOOGLE, PUBLICADO),
    caso("lista SIN límite se rechaza: admin (cuarentena)", "DENY", "list", "red_rescate/r1", ADMIN, CUARENTENA),
    caso("lista SIN límite se rechaza: admin (publicados)", "DENY", "list", "red_rescate/r1", ADMIN, PUBLICADO),
    caso(f"lista con límite {COTA_LISTA + 1} (uno sobre la cota) se rechaza: anónimo", "DENY", "list", "red_rescate/r1", None, PUBLICADO, consulta={"limit": COTA_LISTA + 1}),
    caso("lista con límite 1000 se rechaza: anónimo", "DENY", "list", "red_rescate/r1", None, PUBLICADO, consulta={"limit": 1000}),
    caso(f"lista con límite {COTA_LISTA + 1} se rechaza: usuario con Google", "DENY", "list", "red_rescate/r1", GOOGLE, PUBLICADO, consulta={"limit": COTA_LISTA + 1}),
    caso(f"lista con límite {COTA_LISTA + 1} se rechaza: admin", "DENY", "list", "red_rescate/r1", ADMIN, CUARENTENA, consulta={"limit": COTA_LISTA + 1}),
    caso("lista con límite 1000 se rechaza: admin", "DENY", "list", "red_rescate/r1", ADMIN, CUARENTENA, consulta={"limit": 1000}),
    caso("la cota no abre nada: usuario normal NO lista cuarentena aunque ponga límite 100", "DENY", "list", "red_rescate/r1", GOOGLE, CUARENTENA, consulta=LISTA_PANEL),
    caso("la cota no abre nada: nadie lista inactivos aunque ponga límite 120", "DENY", "list", "red_rescate/r1", None, INACTIVO, consulta=LISTA_FEED),
    # ── Escrituras: NINGUNA desde el navegador (las hace el backend con credenciales de servicio) ──
    caso("anónimo NO crea", "DENY", "create", "red_rescate/r1", None, None, reporte()),
    caso("sesión sin Google NO crea", "DENY", "create", "red_rescate/r1", PASSWORD_ONLY, None, reporte(publicado_por_uid="u-pass")),
    caso("sesión con Google NO crea (aunque el reporte sea válido)", "DENY", "create", "red_rescate/r1", GOOGLE, None, reporte()),
    caso("sesión con Google NO crea ya publicado a mano", "DENY", "create", "red_rescate/r2", GOOGLE, None, reporte(id="r2", estado_moderacion="publicado", aprobado=True)),
    caso("admin NO crea desde el navegador", "DENY", "create", "red_rescate/r1", ADMIN, None, reporte(publicado_por_uid="u-admin")),
    caso("el autor NO edita su reporte desde el navegador", "DENY", "update", "red_rescate/r1", GOOGLE, PUBLICADO, {**PUBLICADO, "contacto": "otro"}),
    caso("el autor NO cambia el estado desde el navegador", "DENY", "update", "red_rescate/r1", GOOGLE, PUBLICADO, {**PUBLICADO, "estado": "encontrado"}),
    caso("el autor NO se aprueba a sí mismo desde cuarentena", "DENY", "update", "red_rescate/r1", GOOGLE, CUARENTENA, {**CUARENTENA, "estado_moderacion": "publicado", "aprobado": True}),
    caso("el autor NO se marca como revisado por la administración", "DENY", "update", "red_rescate/r1", GOOGLE, PUBLICADO, {**PUBLICADO, "revisado_por_admin": True}),
    caso("un usuario NO puede esconder un reporte ajeno (simular una denuncia) desde el navegador", "DENY", "update", "red_rescate/r1", GOOGLE, PUBLICADO,
         {**PUBLICADO, "estado_moderacion": "cuarentena", "origen_cuarentena": "denuncias"}),
    caso("admin NO aprueba desde el navegador (lo hace el backend)", "DENY", "update", "red_rescate/r1", ADMIN, CUARENTENA,
         {**CUARENTENA, "estado_moderacion": "publicado", "aprobado": True, "aprobado_por": "administrador", "aprobado_en": NOW}),
    caso("admin NO edita desde el navegador", "DENY", "update", "red_rescate/r1", ADMIN, PUBLICADO, {**PUBLICADO, "descripcion": "otra"}),
    caso("el autor NO borra desde el navegador", "DENY", "delete", "red_rescate/r1", GOOGLE, PUBLICADO),
    caso("admin NO borra desde el navegador (lo hace el backend)", "DENY", "delete", "red_rescate/r1", ADMIN, CUARENTENA),
    caso("anónimo NO borra", "DENY", "delete", "red_rescate/r1", None, PUBLICADO),
    # ── Denuncias de la comunidad y autores bloqueados: colecciones SOLO del servidor ──
    caso("anónimo NO lee el resumen de denuncias", "DENY", "get", "rescate_denuncias/r1", None, DENUNCIA),
    caso("usuario con Google NO lee el resumen de denuncias", "DENY", "get", "rescate_denuncias/r1", GOOGLE, DENUNCIA),
    caso("admin NO lee el resumen de denuncias desde el navegador (el panel usa el resumen que lleva el reporte)", "DENY", "get", "rescate_denuncias/r1", ADMIN, DENUNCIA),
    caso("nadie lista las denuncias desde el navegador (ni el admin)", "DENY", "list", "rescate_denuncias/r1", ADMIN, DENUNCIA),
    caso("usuario con Google NO escribe una denuncia directo en Firestore (solo por el backend, que verifica y cuenta)", "DENY", "create", "rescate_denuncias/r1", GOOGLE, None, DENUNCIA),
    caso("usuario con Google NO edita el resumen de denuncias", "DENY", "update", "rescate_denuncias/r1", GOOGLE, DENUNCIA, {**DENUNCIA, "pendientes": 0}),
    caso("usuario con Google NO borra el resumen de denuncias (para limpiar el contador)", "DENY", "delete", "rescate_denuncias/r1", GOOGLE, DENUNCIA),
    caso("admin NO borra el resumen de denuncias desde el navegador", "DENY", "delete", "rescate_denuncias/r1", ADMIN, DENUNCIA),
    caso("nadie lee la denuncia de una cuenta (subcolección denunciantes)", "DENY", "get", "rescate_denuncias/r1/denunciantes/u-google", GOOGLE, DENUNCIANTE),
    caso("admin NO lee quién denunció (subcolección denunciantes)", "DENY", "get", "rescate_denuncias/r1/denunciantes/u-google", ADMIN, DENUNCIANTE),
    caso("usuario con Google NO crea su propia denuncia en la subcolección", "DENY", "create", "rescate_denuncias/r1/denunciantes/u-google", GOOGLE, None, DENUNCIANTE),
    caso("usuario con Google NO borra su denuncia para poder repetirla", "DENY", "delete", "rescate_denuncias/r1/denunciantes/u-google", GOOGLE, DENUNCIANTE),
    caso("anónimo NO lee la lista de bloqueados", "DENY", "list", "rescate_bloqueados/u-google", None, BLOQUEO),
    caso("el propio bloqueado NO lee su registro de bloqueo", "DENY", "get", "rescate_bloqueados/u-google", GOOGLE, BLOQUEO),
    caso("admin NO lee los bloqueados desde el navegador (usa GET /rescate/admin/bloqueados)", "DENY", "get", "rescate_bloqueados/u-google", ADMIN, BLOQUEO),
    caso("admin NO lista los bloqueados desde el navegador", "DENY", "list", "rescate_bloqueados/u-google", ADMIN, BLOQUEO),
    caso("el bloqueado NO se desbloquea a sí mismo (delete)", "DENY", "delete", "rescate_bloqueados/u-google", GOOGLE, BLOQUEO),
    caso("admin NO bloquea desde el navegador (lo hace el backend)", "DENY", "create", "rescate_bloqueados/u-google", ADMIN, None, BLOQUEO),
    # ── Suscripción al blog (sin cambios) ──
    caso("anónimo se suscribe", "ALLOW", "create", "suscriptores_blog/s1", None, None, {"email": "a@b.co", "timestamp": NOW}),
    caso("suscripción con fuente", "ALLOW", "create", "suscriptores_blog/s1", None, None, {"email": "a@b.co", "fuente": "sidebar_app", "timestamp": NOW}),
    caso("suscripción con correo inválido", "DENY", "create", "suscriptores_blog/s1", None, None, {"email": "no-es-correo", "timestamp": NOW}),
    caso("suscripción con campo extra", "DENY", "create", "suscriptores_blog/s1", None, None, {"email": "a@b.co", "timestamp": NOW, "admin": True}),
    caso("nadie lee suscriptores", "DENY", "get", "suscriptores_blog/s1", ADMIN, {"email": "a@b.co", "timestamp": NOW}),
    # ── Colecciones del backend: cerradas al navegador ──
    caso("usuario NO lee su doc de usuarios", "DENY", "get", "usuarios/u-google", GOOGLE, {"is_admin": False}),
    caso("usuario NO escribe usuarios (escalar a VIP)", "DENY", "update", "usuarios/u-google", GOOGLE, {"is_premium": False}, {"is_premium": True}),
    caso("admin NO lee usuarios desde el navegador", "DENY", "list", "usuarios/u-google", ADMIN, {"is_admin": False}),
    caso("NO se lee cupones", "DENY", "get", "cupones/MAESTRO-X", GOOGLE, {"activo": True}),
    caso("NO se lee pagos_mp (idempotencia del webhook)", "DENY", "get", "pagos_mp/123456", ADMIN, {"payment_id": "123456"}),
    caso("NO se escribe pagos_mp desde el navegador (falsificar un pago real)", "DENY", "create", "pagos_mp/123456", GOOGLE, None, {"payment_id": "123456", "pago_real": True}),
    caso("NO se escribe sesiones_regina desde el navegador", "DENY", "create", "sesiones_regina/u-google", GOOGLE, None, {"nombre": "x"}),
]

STORAGE = [
    caso("anónimo VE una foto de la Red (get)", "ALLOW", "get", FOTO, None, storage=True),
    caso("usuario con Google ve una foto", "ALLOW", "get", FOTO, GOOGLE, storage=True),
    caso("anónimo NO lista la carpeta de fotos", "DENY", "list", "red_rescate", None, storage=True),
    caso("usuario NO lista la carpeta de fotos", "DENY", "list", "red_rescate", GOOGLE, storage=True),
    caso("anónimo NO sube una foto", "DENY", "create", FOTO, None, None, IMG, storage=True),
    caso("sesión sin Google NO sube una foto", "DENY", "create", FOTO, PASSWORD_ONLY, None, IMG, storage=True),
    caso("sesión con Google NO sube una foto desde el navegador (la sube el backend ya optimizada y revisada)", "DENY", "create", FOTO, GOOGLE, None, IMG, storage=True),
    caso("admin NO sube una foto desde el navegador", "DENY", "create", FOTO, ADMIN, None, IMG, storage=True),
    caso("usuario NO reemplaza una foto", "DENY", "update", FOTO, GOOGLE, None, IMG, storage=True),
    caso("usuario NO borra una foto", "DENY", "delete", FOTO, GOOGLE, storage=True),
    caso("admin NO borra una foto desde el navegador", "DENY", "delete", FOTO, ADMIN, storage=True),
    caso("anónimo NO borra una foto", "DENY", "delete", FOTO, None, storage=True),
    caso("NO se lee fuera de red_rescate/", "DENY", "get", "privado/secreto.jpg", GOOGLE, storage=True),
    caso("NO se lee la raíz de otra carpeta", "DENY", "get", "usuarios/u-google/foto.jpg", None, storage=True),
    caso("NO se escribe fuera de red_rescate/", "DENY", "create", "privado/x.jpg", GOOGLE, None, IMG, storage=True),
    caso("NO se anida una subcarpeta dentro de red_rescate/", "DENY", "get", "red_rescate/sub/otra.jpg", None, storage=True),
]


def evaluar(titulo, archivo, contenido_ruta, casos):
    with open(contenido_ruta, encoding="utf-8") as fh:
        reglas = fh.read()
    body = {"source": {"files": [{"name": archivo, "content": reglas}]}, "testSuite": {"testCases": [tc for _, tc in casos]}}
    req = urllib.request.Request(
        f"https://firebaserules.googleapis.com/v1/projects/{PROJECT}:test",
        data=json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {TOKEN}", "x-goog-user-project": PROJECT, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            out = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        print("HTTP", err.code, err.read().decode("utf-8")[:2000])
        return len(casos), len(casos)
    print(f"\n== {titulo} ==")
    for issue in out.get("issues", []) or []:
        print("  PROBLEMA EN LAS REGLAS:", json.dumps(issue, ensure_ascii=False))
    resultados = out.get("testSuiteResults", {}).get("testResults", []) or out.get("testResults", [])
    if len(resultados) != len(casos):
        print(f"  (!) se esperaban {len(casos)} resultados y llegaron {len(resultados)}")
    fallos = 0
    for (nombre, tc), res in zip(casos, resultados):
        ok = res.get("state") == "SUCCESS"
        fallos += 0 if ok else 1
        print(f"[{'OK ' if ok else 'FALLA'}] {tc['expectation']:5} {nombre}")
        if not ok:
            for msg in res.get("debugMessages", [])[:3]:
                print("        ·", msg)
    return len(casos), fallos


total, malos = 0, 0
for titulo, archivo, ruta, casos in (("Firestore", "firestore.rules", FIRESTORE_PATH, FIRESTORE), ("Storage", "storage.rules", STORAGE_PATH, STORAGE)):
    n, f = evaluar(titulo, archivo, ruta, casos)
    total += n
    malos += f
print(f"\n{total - malos}/{total} casos correctos")
sys.exit(1 if malos else 0)
