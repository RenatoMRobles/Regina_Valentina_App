# Pruebas de Regina Valentina

Todo el proyecto se verifica con **un solo comando**, desde la raíz del repositorio:

```bash
python tests/run_all.py            # compilación + Python 3.11 de la imagen + sintaxis JS + batería del backend + reglas  (~11 min)
python tests/run_all.py --rapido   # solo compilación y sintaxis JS, sin red ni Google Cloud         (segundos)
python tests/run_all.py --e2e      # lo anterior + Chrome real, escritorio y móvil                    (~+8 min)
python tests/run_all.py --prod     # lo anterior + humo contra PRODUCCIÓN (solo después de desplegar)
```

Termina con código `0` solo si **todo** está en verde y al final imprime un resumen por pasos.

## Requisitos (una sola vez)

| Qué | Para qué | Cómo |
|---|---|---|
| Python 3.12 | todo | `python -m venv .venv` y `pip install -r tests/requirements.txt` (son las mismas dependencias que el backend: la batería importa `backend/app.py` de verdad). Ojo: la **imagen de Cloud Run usa Python 3.11** (`backend/Dockerfile`); lo que 3.12 acepta y 3.11 no (f-strings con barras invertidas) lo vigila `check_python_imagen.py` |
| `gcloud` con sesión iniciada | batería, reglas, E2E y producción | `gcloud auth login` con una cuenta que tenga acceso a `regina-valentina-app`. Las pruebas piden el token con `gcloud auth print-access-token`; **no hay llaves ni secretos en el repositorio** |
| Node.js 18+ | sintaxis JS, E2E y producción | `cd tests/e2e && npm install` (lo hace `run_all.py --e2e` si falta) |
| Google Chrome | E2E y producción | se busca en las rutas habituales; si no, define `CHROME_PATH` |

Variables opcionales: `PYTHON` (intérprete con las dependencias, para el E2E que arranca el backend), `CHROME_PATH`
y `REGINA_API` (URL del servicio para `run_prod_smoke.js`; por omisión la oficial de Cloud Run).

## Qué cubre cada pieza

| Archivo | Qué prueba | Contra qué corre |
|---|---|---|
| `run_backend_tests.py` | **Todo `backend/app.py`** (683 verificaciones, secciones A–Y): sesión y `verify_id_token`, chat y cuotas, el **cliente de Claude por HTTPS** (un solo reintento, tiempos y errores sin la llave), fotos **animadas** rechazadas (con muestras de un codificador real: GIF, WEBP, APNG, PNG), pagos y **webhook de Mercado Pago** (firma `x-signature`, idempotencia, 5xx → reintento, `pago_real`), moderación **multimodal** (texto + foto en una llamada), fotos (caché larga, `if_generation_match`), **CRUD de reportes**, **denuncias** (una por cuenta, transacción atómica, auto-cuarentena al llegar a 5, aprobación sin recaída), **bloqueo de autores**, **límite de peticiones**, topes de tokens/tiempos de las IA y la ausencia de bucles ocultos | Firestore **real** en colecciones aisladas `zz_test_<sufijo>_*`, usuarios desechables de Auth `@example.com` con ID tokens reales; Claude, Gemini, Mercado Pago y TTS son dobles de prueba (no gasta ninguna consulta de pago) |
| `test_rules.py` | `firestore.rules` y `storage.rules` (102 casos): lectura pública del feed y su **cota de paginación** (las listas de `red_rescate` exigen `.limit(n)` con n ≤ 150: pasan con 120, 100 o 150 y se rechazan sin límite o con más de 150; el `get` de un documento suelto no la necesita), nada de escritura directa de reportes, denuncias y bloqueos solo del servidor, tamaños y tipos de foto | API de evaluación de reglas de Firebase: **solo evalúa, no lee ni escribe datos** |
| `check_python_imagen.py` | Que `backend/app.py` no use sintaxis que el Python local (3.12) acepta y el de la imagen (3.11, `FROM python:X.Y` de `backend/Dockerfile`) rechaza: barras invertidas, comillas repetidas o comentarios dentro de las llaves de una f-string. En 3.11 eso es un `SyntaxError` y el contenedor no arranca | local, sin red |
| `check_js.js` | Sintaxis del JavaScript en línea de `index.html` y `rescate.html` | local |
| `e2e/run_rescate.js` | La **Red de Rescate en Chrome real** (escritorio y móvil 390×844; 294 verificaciones) con el backend real de este repositorio: aligerado de fotos en el navegador (≤1200 px, JPEG, PNG con transparencia, GIF convertido en foto fija), etapas honestas de progreso, `loading="lazy"`, moderación multimodal, **Reportar**, panel de auditoría por origen, **Bloquear autor**, autores bloqueados, edición/estado/borrado, accesibilidad y desbordes | Firestore/Storage/Auth reales (aislados y con limpieza); IA simuladas |
| `e2e/run_prod_ui.js` | **Producción, la experiencia de la persona**: en Chrome real contra el sitio publicado, publica un reporte con una foto del tamaño de la del reporte original (~30 KB) y mide, desde el clic hasta ver la tarjeta publicada, cuánto tarda con el servidor dormido y con el servidor despierto, y qué etapas mostró la barra | El sitio publicado + Cloud Run + Firestore/Storage/Auth de `regina-valentina-app` + IA real |
| `e2e/run_prod_smoke.js` | **Producción** tras un despliegue: `/precalentar`, CORS, sesión, chat con Gemini y Claude, **voz premium**, pagos, límite de peticiones, **foto real moderada por Gemini de verdad**, foto incoherente y extorsión → cuarentena, **5 denuncias → auto-cuarentena**, bloqueo/desbloqueo y comparación de tiempos foto original vs. aligerada | Cloud Run real + Firestore/Storage/Auth de `regina-valentina-app` + IA real |

## Garantías de aislamiento

- **Perímetro:** solo se toca `regina-valentina-app` (Firestore, Storage, Auth) y la URL pública del servicio. Ningún otro proyecto.
- **Nada real se modifica:** los reportes reales (p. ej. «Miaurranito») se leen antes y después; las pruebas comprueban que su `updateTime` no cambió.
- **Todo lo que se crea se borra:** reportes, fotos, denuncias, bloqueos, documentos de cuenta y usuarios de Auth, y la limpieza se **verifica** (cuenta de restos = 0). **Un fallo al limpiar o al verificar cuenta como falla de la prueba**, no como un aviso suelto: así «N/N correctas» nunca significa «la limpieza ni siquiera corrió».
- **Las credenciales de gcloud se renuevan solas durante la corrida** (`testlib.credenciales_gcloud()` en Python y `TokenGcloud` en `e2e/lib.js`). Un token dura 1 hora y el que `gcloud` tiene guardado puede estar casi vencido cuando arranca la prueba; con un token fijo, una corrida de 7–10 minutos que cruza esa caducidad empezaba a recibir 401 a la mitad y su limpieza no podía borrar nada (2026-12-08). El proyecto de cuota va dentro de las credenciales y **no** en `ClientOptions(quota_project_id=…)`: esa opción hace que google-auth copie las credenciales y pierdan la renovación.
- **Sin secretos:** no se lee `backend/.env`; las pruebas fijan llaves falsas en el entorno del proceso y nunca imprimen tokens.
- **Archivos generados:** imágenes de prueba, capturas y registros van a `tests/_salida/`, una carpeta que git ignora (no hay binarios en el repositorio y las pruebas no escriben fuera de él).
- La **foto real de un gato** para la IA se descarga una sola vez de Wikimedia Commons (`Cat November 2010-1a.jpg`, CC BY-SA 3.0, Alvesgaspar) a esa carpeta: es solo entrada de prueba y no se redistribuye.

## Las pruebas de producción

Se corren **después** de que GitHub Actions termine el despliegue, en este orden (`python tests/run_all.py --prod` las encadena):

1. `node tests/e2e/run_prod_ui.js` — **primero y con el servicio dormido** (≥ 15 min sin tráfico; `min-instances=0`): mide el peor caso, el arranque en frío. Su reporte dice si la barra tuvo que decir «Despertando el servidor…» y cuántos segundos pasaron desde el clic hasta ver el reporte publicado. Cloud Run no garantiza apagar la instancia a los 15 minutos (una visita externa la mantiene viva): si el reporte dice «no: respondió enseguida», midió el camino con el servidor despierto; repítelo más tarde (por ejemplo, tras una noche sin tráfico) para medir el arranque en frío.
2. `node tests/e2e/run_prod_smoke.js` — el humo completo de la API.

Entre las dos crean unas 12 cuentas desechables y unos pocos reportes que se ven en el feed público durante algunos segundos, hacen **pocas llamadas reales de IA** (centavos) y lo borran todo al final, verificando que no quede nada y que los reportes reales sigan intactos. Si el servicio estaba dormido, la primera petición incluye el arranque en frío: el reporte lo muestra.

## Si algo falla

- La salida marca cada verificación como `OK` o `FALLA` y, en las fallas, imprime el detalle.
- El E2E guarda capturas en `tests/_salida/shot_*.png` y el registro del backend de prueba en `tests/_salida/backend_shim.log`.
- Si una corrida se interrumpe a la mitad, las colecciones `zz_test_*` y los usuarios `zz-test-*@example.com` se pueden borrar a mano; la siguiente corrida usa un sufijo nuevo y no choca con ellos.
- **Ojo con el E2E:** sus reportes de prueba viven en `red_rescate`, la colección que lee el feed **público** (el navegador la lee directo con las reglas reales), así que una limpieza fallida los deja visibles. Se reconocen porque su nombre lleva la etiqueta de la corrida (`Max a8e735`, `ZZ-Prueba … a8e735`) y su id empieza con `zz_test_` o con `r` + 24 hex; sus fotos están en `red_rescate/<id>-*`. Antes de borrar a mano, confirma que no sean los reales (hoy: «Miaurranito» y «Ratatouille»).
