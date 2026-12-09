# Arquitectura Regina Valentina — Blueprint Técnico v1 (actualizado V2026)

> **Destinado a:** Vera, Elena y cualquier IA futura que tome el relevo de este ecosistema.
> **Propósito:** Mapa técnico completo del sistema. Léelo de principio a fin antes de tocar una sola línea de código.
> **Versión del documento:** V2026 — Diciembre 2026. Mesa Redonda V2026 (cinco rondas): persistencia permanente en Firestore, sesión verificada con `verify_id_token`, Red de Rescate pública con CRUD de reportes en el servidor, `google-genai`, webhook idempotente y firmado, cuenta de servicio dedicada, fotos aligeradas en el navegador, moderación multimodal de texto y foto, denuncias de la comunidad, bloqueo de autores, controles de costo (FinOps) y pruebas versionadas en `tests/`. Sustituye al plano V1266 (Mayo 2026), que describía SQLite.
> **Generado por:** Claude Sonnet 5.5 (sobre el plano original de Claude Sonnet 4.6)

### Qué cambió respecto al plano V1266

| Tema | Antes (V1266) | Ahora (V2026) |
|------|---------------|---------------|
| Persistencia | SQLite + SQLAlchemy en `/tmp` de Cloud Run (se perdía en cada reinicio) | **Cloud Firestore** (`(default)`, `us-central1`) con `firebase-admin`; los datos son permanentes |
| Identidad en el backend | `user_id` / `admin_id` que mandaba el navegador en el cuerpo o en la URL | `Authorization: Bearer <ID token>` validado con `firebase_admin.auth.verify_id_token`; el uid y el correo salen del token |
| Racha diaria | Solo visual (localStorage) | `POST /reclamar_racha`: +5 pts reales, una vez por día, en transacción |
| Red de Rescate | Muro de acceso (login obligatorio) | **Lectura 100 % pública**; Google solo para publicar; reglas de Firestore y Storage versionadas en el repo |
| Hosting | — | Header `Cross-Origin-Opener-Policy: same-origin-allow-popups`; `www.reginavalentina.com` → redirección 301 al dominio raíz |
| Centro de Mando | `GET /panel-robles?admin_id=<uid>` | `POST /panel-robles` con el ID token en el cuerpo del formulario (nunca en la URL) |
| Retirado | — | `/init_db`, SQLAlchemy, migración legada por correo, modo `?admin_id=` |
| Gamificación | `[PREMIO]` sin tope | `[PREMIO]` con el mismo tope por categoría que `[LOGRO]` (5) |

### Qué cambió en el cierre de pendientes (Mesa Redonda V2026, segunda ronda)

| Tema | Antes | Ahora |
|------|-------|-------|
| Red de Rescate: escritura | El navegador escribía en Firestore y Storage bajo reglas; la moderación la decidía el cliente | **Todo cambio pasa por el backend** (`/rescate/reportes…`) con ID token verificado: el servidor modera, guarda la foto y decide quién edita o borra. Las reglas de Firestore y Storage quedan en **solo lectura** |
| Gestión de reportes | Solo publicar (y aprobar/borrar la administración, desde el navegador) | **CRUD completo para el autor**: Editar, Marcar como Encontrado ↔ Volver a Perdido y Eliminar (con aviso de confirmación); la administración puede editar, borrar y aprobar cualquiera |
| SDK de Gemini | `google-generativeai` (sin soporte) | **`google-genai` 1.75.0**, cliente perezoso; chat, análisis de foto y auxiliares migrados |
| Webhook de Mercado Pago | Cada notificación aprobada volvía a fijar el VIP | **Idempotente**: cada `payment_id` se registra en `pagos_mp` dentro de una transacción; una repetición responde 200 sin duplicar |
| `/moderate` y `/ilustrar` | Públicos | Exigen sesión (ID token) |
| Identidad de Cloud Run | `robles-gateway-sa` (cuenta de uso general) | **`regina-valentina-sa`**, dedicada, con permisos mínimos (§7.5); el CI la conserva en cada despliegue |
| Secreto de la voz (TTS) | Guardado con BOM (la limpieza vivía solo en el código) | Versión limpia en Secret Manager; la limpieza del código se conserva como doble seguro |

### Qué cambió en la tercera ronda (fotos, moderación visual, denuncias, FinOps y pruebas)

| Tema | Antes | Ahora |
|------|-------|-------|
| Subir una foto | El navegador mandaba el original (varios MB) y la pantalla decía «Subiendo foto… 0 %» mientras en realidad esperaba un **arranque en frío** de Cloud Run (a veces dos seguidos, ~30 s cada uno: el contenedor se levantaba una vez para el preflight de CORS y otra para la petición real) | La foto se **aligera en el navegador** (Canvas: lado mayor ≤ 1200 px, JPEG 0.86; una de 4.9 MB queda en ~180 KB en medio segundo), el navegador **despierta el servidor** con `GET /precalentar` mientras la persona escribe y la barra cuenta **etapas honestas** (§6.3, §6.9). El despertador carga Firebase, Claude y Gemini **a la vez** (el `GET /precalentar` en frío bajó de 34.7 s a 14.5 s, medido en producción). La foto se guarda en Storage con caché inmutable de 1 año y las tarjetas la cargan con `loading="lazy"` |
| Moderación de la foto | Solo se revisaba el texto (Claude Haiku) | **Una sola llamada multimodal** a `gemini-2.5-flash` con texto + foto, en paralelo con Haiku: la foto debe ser apta para todo público **y** coherente con un reporte de mascota (la coherencia es de **categoría**, no de detalle: una foto de otro color o sin el collar del texto sí pasa; un meme, un anuncio o un animal de otra especie no); si no, cuarentena con la explicación en el campo de análisis IA (§6.3, §6.9) |
| Reportar contenido | No existía | **Denuncias de la comunidad**: cualquier cuenta de Google reporta un reporte ajeno (una vez por cuenta); con **5 cuentas distintas** el reporte pasa solo a cuarentena (§6.8) |
| Autores abusivos | Solo se podía borrar el reporte | **Bloqueo de autores** por la administración (por uid), con la opción de ocultar o eliminar sus reportes; un autor bloqueado no puede publicar, editar ni reportar (§6.8) |
| Panel de auditoría | Una lista de cuarentena | Pestañas **En cuarentena** (origen IA / denuncias / autor bloqueado, contadores y motivos) y **Autores bloqueados**; botones Aprobar, Bloquear Autor y Eliminar Definitivamente (§6.6) |
| Gasto de las IA | Solo la cuota por usuario del chat; Gemini sin tope de tokens (65 536 por omisión) y con 90 s de espera; Claude con el tiempo por omisión del SDK (10 min, 2 reintentos) | **Controles FinOps** (§4.5): límite de frecuencia por usuario o IP en las rutas que cuestan, **tope de tokens de salida y de tiempo en toda llamada a una IA** (Gemini 8 192 tokens y 60 s; Claude 55 s con un reintento), tope de 4 000 caracteres por mensaje del chat y presupuestos con alertas por correo en los dos proyectos |
| Concurrencia | `gunicorn --workers 1` (una petición a la vez por instancia) | `--workers 1 --threads 8` (worker `gthread`): varias peticiones por instancia sin duplicar memoria y con `min-instances=0` (§7.3) |
| Webhook de Mercado Pago | Sin firma; `pago_real` lo declaraba el navegador; un 5xx de la API de MP se daba por entregado | Valida **`x-signature`** cuando existe `MERCADOPAGO_WEBHOOK_SECRET`; **marca `pago_real` él mismo** al confirmar el pago; un 5xx, 408 o 429 de la API de MP responde **503** para que MP reintente (§9) |
| Pruebas | Fuera del repositorio | **`tests/`** versionado, con un solo comando: `python tests/run_all.py` (§7.6) |
| Secreto de la voz (TTS) | Versión 3 (con BOM) todavía habilitada | La versión 3 quedó **deshabilitada**; la 4 (limpia) es la única activa |

### Qué cambió en la cuarta ronda (2026-12-08: arranque en frío real, revisión independiente y fotos animadas)

| Tema | Antes | Ahora |
|------|-------|-------|
| Arranque en frío | Medido con la instancia dormida, `import anthropic` (3 756 módulos) tardaba **37.5 s** en un contenedor frío: `GET /precalentar` 43.4 s y publicar con foto 44.8 s (las cifras de la ronda anterior se tomaron «en tibio») | Claude se llama por **HTTPS directo** (`ClienteClaude`, sin SDK; un solo reintento, tiempos y tope de 4 s de espera). `anthropic` salió de `requirements.txt` (§6.9) |
| Python 3.11 de la imagen vs 3.12 local | Una f-string con barras invertidas dentro de las llaves compila en 3.12 y rompe el contenedor en 3.11 | `tests/check_python_imagen.py` lo detecta antes de desplegar (§7.6) |
| Cuarentena de la IA al editar | Cambiar una letra del texto de un reporte retenido por su **foto** lo publicaba con la foto retenida; y al revés, cambiar solo la foto de uno retenido por su **texto** | La edición debe revisar **todo** lo que lo sostenía; si conserva la foto sin cambiarla, el texto solo no lo libera (§6.3) |
| Análisis de la IA tras aprobar | `motivo_ia` quedaba en el documento público | Se borra al aprobar (§6.6) |
| Texto que ve la IA | El autor podía cerrar la etiqueta `</reporte>` desde su descripción; una respuesta cortada que ya decía «no aprobado» se dejaba pasar | Se neutralizan `<` y `>` en la copia que lee la IA; una respuesta cortada que ya decía «no aprobado» va a cuarentena (§6.3) |
| Fotos animadas | Gemini solo mira el **primer cuadro**: un GIF animado con un primer cuadro inocente se publicaba | El servidor rechaza GIF, WEBP y APNG animados (415 `foto_animada`); el navegador convierte los GIF en foto fija (§6.3, §6.9) |
| Bloquear un autor | El bloqueo se escribía al final, y una publicación que ya iba en camino lo esquivaba | Se escribe primero y creación y edición lo vuelven a comprobar antes de guardar (§6.8) |
| Panel de auditoría | La administración aprobaba o borraba fotos sin verlas | Miniatura **difuminada** en cada ficha, que se revela con un toque (§6.6) |
| Límite de frecuencia | Al llenarse vaciaba todos los contadores; cada IPv6 contaba aparte | Suelta solo el 10 % más antiguo; las IPv6 cuentan por bloque /64 (§4.5) |
| Otros | `/moderate` con un cuerpo JSON que no era un objeto daba 500; dos teléfonos en el contacto fabricaban un número de WhatsApp falso | 200 sin gastar IA; el WhatsApp usa el primer número del texto |
| Pruebas: credenciales y limpieza | Las pruebas pedían UN token de `gcloud` al arrancar; una corrida que cruzaba su caducidad recibía 401, no podía limpiar y dejó **24 reportes de prueba visibles en el feed público** mientras el resumen decía «290/290» | Credenciales que se renuevan solas (Python y Node) y un fallo de limpieza o de su verificación cuenta como **falla** (§7.6). Los reportes de prueba se borraron al detectarlo |

### Qué cambió en la quinta ronda (2026-12-09: cierre final — firma del webhook, concurrencia, cota del feed, IAM y FinOps)

| Tema | Antes | Ahora |
|------|-------|-------|
| Firma del webhook de Mercado Pago | El código la validaba, pero la clave **no estaba cargada**: todo aviso se aceptaba sin comprobar la firma | El secreto `MP_WEBHOOK_SECRET` (Secret Manager; su versión más reciente se verificó limpia: sin BOM, sin saltos de línea ni espacios) está **montado como `MERCADOPAGO_WEBHOOK_SECRET`** en la revisión `regina-valentina-00034-nxg`; `regina-valentina-sa` lo lee con `secretAccessor` **solo sobre ese secreto**. `MERCADOPAGO_WEBHOOK_ESTRICTO` **sigue sin activarse**. Comprobado en producción: firma incorrecta → 401 y aviso sin firma → 200 (§9.2) |
| Concurrencia de Cloud Run | 80 peticiones por instancia contra 8 hilos de gunicorn | **10** por instancia; `maxScale 5`, `min-instances` 0 y la cuenta dedicada quedaron intactos (§7.3) |
| Lectura de `red_rescate` en las reglas | `allow get, list` sin tope: una consulta podía pedir la colección entera | `get` y `list` **separados**; `list` exige `request.query.limit <= 150` (el feed pide 120 y el panel de auditoría 100). Reglas desplegadas a mano; la prueba de reglas pasó de 81 a **102 casos** (§6.4) |
| `robles-gateway-sa` | Conservaba `roles/datastore.user` en `regina-valentina-app`, un residuo del día del traslado a Firestore | Ese rol se **retiró** (ningún servicio de `academia-robles-cloudrun` menciona ese proyecto); conserva sus roles en `academia-robles-cloudrun` (§7.5) |
| Presupuesto FinOps de `academia-robles-cloudrun` | `FinOps_Academia_2500MXN`: 2 500 MXN | **`FinOps_Academia_500MXN`**: 500 MXN, con los mismos umbrales (50, 80 y 100 %), el mismo alcance y los mismos avisos por correo (§4.5) |

---

## 1. Visión General del Ecosistema

Regina Valentina es una plataforma SaaS de consultoría veterinaria conductual potenciada por LLM, orientada al mercado hispanohablante (foco: CDMX y México). Su propuesta de valor central es una IA con personalidad norteña ("cowgirl ranchera"), que guía a dueños de mascotas a través de problemas conductuales, reforzando hábitos positivos mediante un motor de gamificación integrado.

El sistema se compone de tres capas desacopladas:

```
┌─────────────────────────────────────────────────────────┐
│  FRONTEND (Firebase Hosting)                            │
│  index.html · rescate.html · terminos.html              │
│  Vanilla JS + Firebase SDK v10 + Font Awesome           │
└───────────┬─────────────────────────────┬───────────────┘
            │ REST/JSON + ID token        │ Firestore (lectura)
┌───────────▼─────────────────────┐       │
│  BACKEND (Google Cloud Run)     │       │
│  Python Flask 3.1 · Gunicorn    │       │
│  Gemini 2.5 Flash · Claude      │       │
│  Sonnet/Haiku · MercadoPago     │       │
└───────────┬─────────────────────┘       │
            │ Admin SDK (credenciales ADC)│
┌───────────▼─────────────────────────────▼───────────────┐
│  FIREBASE (proyecto regina-valentina-app)               │
│  Auth · Firestore (us-central1) · Storage · Hosting     │
└─────────────────────────────────────────────────────────┘
   Secret Manager · WIF CI/CD → proyecto academia-robles-cloudrun
```

### Los dos proyectos de GCP (perímetro)

| Proyecto | Qué vive ahí |
|----------|--------------|
| `regina-valentina-app` | Firebase: **Hosting**, **Auth**, **Firestore**, **Storage** (reglas, índices, dominios) |
| `academia-robles-cloudrun` | **Cloud Run** (servicio `regina-valentina`, `us-central1`), **Secret Manager**, Workload Identity Federation y la cuenta de CI/CD |

El backend corre en el segundo proyecto y escribe en el primero: por eso `FIREBASE_PROJECT_ID = 'regina-valentina-app'` se indica de forma explícita al iniciar `firebase-admin`. Todo comando de `gcloud` o `firebase` debe llevar `--project=` con uno de estos dos ids; **no se toca ningún otro proyecto**.

---

## 2. Estructura de Archivos

```
Regina_Valentina_App/
│
├── frontend/                        ← Servido por Firebase Hosting (CDN global)
│   ├── index.html                   ← Chat principal (~3 440 líneas; todo-en-uno)
│   ├── rescate.html                 ← Red de Rescate (~6 080 líneas): feed público en vivo; publicar con foto aligerada, editar, eliminar, reportar y auditar con Google (vía backend)
│   ├── terminos.html                ← Términos y Condiciones (615 líneas)
│   ├── manifest.json                ← PWA manifest (nombre, íconos, display)
│   └── ReginaValentinaRostro.png   ← Foto de Regina (og:image, branding)
│
├── backend/
│   ├── app.py                       ← Servidor Flask completo (~3 260 líneas) incl. Firestore, el CRUD de la Red de Rescate, denuncias, bloqueos, moderación multimodal y el control de frecuencia
│   ├── requirements.txt             ← 47 líneas (dependencias fijadas, salvo gunicorn; sin el SDK de Anthropic a propósito: ver §6.9)
│   ├── Dockerfile                   ← Imagen python:3.11-slim, gunicorn gthread (1 worker × 8 hilos), puerto 8080
│   ├── .env.example                 ← Plantilla de variables de entorno (sin secretos)
│   └── .gcloudignore                ← Excluye .env, venv, __pycache__ del build
│
├── .github/workflows/
│   ├── deploy-backend.yml           ← CI/CD: Cloud Run con cuenta de servicio dedicada y min-instances=0 (trigger: backend/**)
│   └── deploy-frontend.yml          ← CI/CD: Firebase Hosting (trigger: frontend/**, firebase.json, .firebaserc)
│
├── tests/                           ← Pruebas versionadas (ver tests/README.md y §7.6): `python tests/run_all.py`
│   ├── run_backend_tests.py         ← Batería del backend (683 verificaciones) contra Firestore real, en colecciones aisladas
│   ├── test_rules.py                ← Reglas de Firestore y de Storage (102 casos, solo evalúa)
│   ├── check_js.js · check_python_imagen.py (Python 3.11 de la imagen) · run_all.py · testlib.py · requirements.txt
│   ├── e2e/                         ← Chrome real (puppeteer-core): run_rescate.js, run_prod_ui.js + run_prod_smoke.js (producción), lib.js
│   └── _salida/                     ← (git la ignora) imágenes de prueba, capturas y registros: las pruebas no escriben fuera del repositorio
│
├── firebase.json                    ← Hosting (rewrite SPA, COOP, caché) + referencia a reglas de Firestore y Storage
├── firestore.rules                  ← Reglas de seguridad de Cloud Firestore (NO las despliega el CI)
├── firestore.indexes.json           ← Índice compuesto del feed público de la Red de Rescate (NO lo despliega el CI)
├── storage.rules                    ← Reglas de Cloud Storage for Firebase: fotos de rescate (NO las despliega el CI)
├── .firebaserc                      ← Proyecto Firebase: "regina-valentina-app"
├── .gitignore                       ← Excluye .env, venv, *.sqlite, node_modules
└── arquitectura_regina_v1.md        ← ESTE ARCHIVO
```

### Convenciones clave
- **Todo el frontend está en archivos HTML monolíticos** (CSS + JS inline). No hay bundler ni `node_modules` en el frontend (las pruebas de navegador de `tests/e2e` sí usan `npm`, pero su `node_modules` no se versiona). Esta decisión reduce la fricción operacional y permite iteraciones ultrarrápidas.
- **El backend es un solo `app.py`** con todos los endpoints y la lógica de negocio. Ya pasa de las ~2 000 líneas (hoy ~3 260): dividirlo en Blueprints Flask es el siguiente paso recomendado (ver Roadmap).
- **No hay base de datos en el repositorio.** El archivo `base_robles_v3.sqlite` ya no existe; el estado vive en Firestore.

---

## 3. Flujo de Firebase Auth y Firestore

### 3.1 Autenticación

El acceso se ofrece con **Google** (principal), **Facebook** y **correo/contraseña**; los tres terminan en el mismo punto: una sesión de Firebase Auth. El backend no distingue el proveedor: valida el ID token.

```
Usuario
  │
  ├─[Botón "Iniciar sesión con Google"]
  │   signInWithGoogle() → firebase.auth().signInWithPopup(GoogleAuthProvider)
  │   (si ya había sesión de correo/Facebook → linkWithPopup: conserva usuario, puntos y membresía)
  │   Firebase devuelve: user.uid, user.email, user.displayName, user.photoURL
  │
  ├─ POST /registro_google     Authorization: Bearer <ID token>     { nombre? }
  │   Backend:
  │     1. verify_id_token → uid + correo VERIFICADO (el cuerpo no identifica a nadie)
  │     2. Si usuarios/{uid} no existe → lo crea con defaults (free, 0 pts)
  │     3. Si el correo verificado es direccion@roblesbienestar.com → is_admin = True
  │     4. Apaga el VIP si ya venció
  │     5. Devuelve: { message, user_id, is_premium, is_admin, is_director,
  │                    intentos_restantes, puntos }
  │
  └─ Frontend guarda en localStorage:
       regina_user_id     ← uid de Firebase (id del documento en Firestore)
       regina_registrado  ← true
       regina_nombre      ← nombre
       regina_foto_url    ← URL foto Google
       regina_is_premium  ← bool
       regina_is_admin    ← bool
       regina_is_director ← bool (correo verificado == direccion@roblesbienestar.com)
```

> El nombre `/registro_google` es histórico: el endpoint da de alta cualquier sesión válida (Google, Facebook o correo).

### 3.2 Sesión: ID token en cada petición

El navegador **nunca** se identifica con un id escrito en el cuerpo. `postJSON()` (en `index.html`) hace lo siguiente:

1. Pide a Firebase el ID token (`user.getIdToken()`; el SDK lo renueva solo poco antes de que venza, dura 1 hora).
2. Lo manda en la cabecera `Authorization: Bearer <idToken>`.
3. Si el servidor responde `401`, pide un token **forzado** y reintenta una sola vez.
4. Si aun así responde `401` con `codigo: 'sesion_invalida'`, cierra la sesión (`signOut`) y vuelve a la compuerta de acceso.

Los campos `user_id` que todavía viajan en algunos cuerpos son **ignorados** por el backend nuevo: se conservan solo para que el frontend nuevo siga funcionando mientras el backend anterior aún atienda peticiones durante un despliegue (ver §7.4). Pueden retirarse cuando esa ventana ya no importe.

En la recarga de página, `onAuthStateChanged(auth, user)` restaura la sesión: si `user != null` se sincroniza con el backend (`/registro_google` y, si hay bono pendiente, `/reclamar_racha`); si `user == null`, se muestra la compuerta de acceso.

Contrato de errores de sesión: `401 { error, response, codigo: 'sesion_invalida' }` (token vencido o inválido), `503` si el servidor no pudo descargar los certificados públicos de Google, `403 { error: 'No autorizado' }` si la ruta exige administrador.

### 3.3 Firestore: colecciones y quién escribe en cada una

Base `(default)`, ubicación `us-central1`, modo Native. El backend entra con credenciales de servicio (Admin SDK) y **no pasa por las reglas**; los navegadores sí, y las reglas solo les abren dos colecciones: `red_rescate` (solo lectura) y `suscriptores_blog` (solo crear).

| Colección | Documento (id) | Propósito | Escrito por |
|-----------|----------------|-----------|-------------|
| `usuarios` | uid de Firebase | Cuenta: VIP, intentos, puntos, historial, resumen y racha | **Backend** |
| `cupones` | el propio código (`MAESTRO-XXXXXXXX`, `VIP30`…) | Códigos promocionales y cupones de Maestro | **Backend** |
| `articulos_blog` | slug del artículo | Artículos del blog (generados con Gemini) | **Backend** |
| `buzon` | id automático | Sugerencias y quejas | **Backend** |
| `pagos_mp` | `payment_id` de Mercado Pago | Pagos aprobados ya procesados (idempotencia del webhook) | **Backend** |
| `red_rescate` | clave del reporte (`r` + 24 hex) | Reportes de mascotas perdidas/encontradas | **Backend** (`/rescate/reportes`); el navegador solo la **lee** |
| `rescate_denuncias` | clave del reporte | Resumen de denuncias (`total`, `pendientes`, `motivos`, `ultima`, `revisadas`…) y, en la subcolección `denunciantes/{uid}`, una denuncia por cuenta (`motivo`, `fecha`) | **Backend** (solo servidor: los navegadores no la leen) |
| `rescate_bloqueados` | uid del autor | Autores bloqueados por la administración (`nombre`, `motivo`, `accion`, `reportes_afectados`, `bloqueado_por_uid`, `bloqueado_en`) | **Backend** (solo servidor) |
| `suscriptores_blog` | id automático | Newsletter (correo + fecha) | **Navegador** (blog, solo crear, bajo reglas) |

Las siete colecciones exclusivas del backend (`usuarios`, `cupones`, `articulos_blog`, `buzon`, `pagos_mp`, `rescate_denuncias`, `rescate_bloqueados`) están **cerradas a los navegadores** por la regla final de "denegar todo". `red_rescate` es de **lectura pública** y solo la escribe el backend; `suscriptores_blog` es la única colección en la que un navegador escribe (solo crear). El backend no toca `suscriptores_blog`.

Archivos de seguridad (versionados en la raíz del repo):

| Archivo | Qué hace | Despliegue |
|---------|----------|------------|
| `firestore.rules` | Reglas de Firestore (detalle en §6.4) | Manual: `firebase deploy --only firestore --project regina-valentina-app` |
| `firestore.indexes.json` | Índice compuesto `activo ↑, estado_moderacion ↑, fecha ↓` sobre `red_rescate` (lo exige la consulta del feed público) | Manual (mismo comando) |
| `storage.rules` | Reglas de Storage para las fotos de rescate | Manual: `firebase deploy --only storage --project regina-valentina-app` |

> **Ojo:** el CI/CD solo despliega Cloud Run y Hosting. Un cambio en `firestore.rules`, `firestore.indexes.json` o `storage.rules` **no sale solo**: hay que desplegarlo a mano.

### 3.4 Firebase Admin SDK (backend)

- `firebase_admin.initialize_app(options={'projectId': 'regina-valentina-app', 'storageBucket': 'regina-valentina-app.firebasestorage.app'})` se ejecuta **la primera vez que hace falta**, no al importar el módulo (arranque en frío ligero). Igual el cliente de Firestore (`fs()`), el de Gemini (`gemini_cliente()`) y el de Claude (`claude_cliente()`, un cliente HTTPS mínimo **sin el SDK de Anthropic**: §6.9).
- **Credenciales:** Application Default Credentials, es decir, la cuenta de servicio con la que corre el servicio de Cloud Run: la dedicada `regina-valentina-sa@academia-robles-cloudrun.iam.gserviceaccount.com`, con permisos mínimos (§7.5). **No hay llaves JSON** en el repositorio ni en la imagen.
- `verify_id_token` solo necesita los certificados públicos de Google (los descarga por HTTPS y los cachea); no requiere ningún permiso IAM adicional.
- **Desarrollo local:** `gcloud auth application-default login` con una cuenta que tenga acceso a `regina-valentina-app`.

### 3.5 Estado de los datos tras el traslado a Firestore

La base de Firestore **empezó vacía** (2026-12-07). El SQLite anterior vivía en `/tmp` de Cloud Run y se perdía en cada reinicio, así que no había datos permanentes que trasladar; tampoco existían reportes en `red_rescate`. Las cuentas se crean al primer acceso de cada persona (`/registro_google` o primer `/chat`).

---

## 4. Interconexión Frontend ↔ Backend ↔ LLM

### 4.1 Endpoint principal: `POST /chat`

```
Frontend (enviarMensaje → postJSON)
  │
  ├─ Construye el payload:
  │    { message, imagen_b64?, cerebro_llm, premium_voice, motor_voz }
  │    + cabecera  Authorization: Bearer <ID token>
  │
  └─ fetch(`${API_URL}/chat`, { method:'POST', ... })

Backend (app.py → /chat, decorador @requiere_sesion)
  │
  ├─  1. Valida el ID token → uid y correo verificados (g.sesion); aplica el límite de frecuencia (§4.5) y rechaza
  │      mensajes de más de 4 000 caracteres (400 `mensaje_largo`) antes de gastar un solo token
  ├─  2. Carga usuarios/{uid} (lo crea si no existe)
  ├─  3. Cuenta vetada → mensaje de acceso denegado; VIP vencido → se apaga
  ├─  4. Mensaje especial __PAGO_CONFIRMADO__ → refresca el estado VIP y completa `pago_real` solo si el webhook ya
  │      registró un pago a nombre de esta cuenta (el texto por sí solo no declara nada; ver §9)
  ├─  5. Cuota: 3 mensajes de prueba (LIMITE_GRATIS) salvo VIP o Director.
  │      Si se acabó → { status:'quota_exceeded', payment_link_day, payment_link_month }
  ├─  6. Construye el prompt: estado [PRUEBA]/[PREMIUM] + nombre + memoria
  │      (resumen de sesión + últimos 8 turnos, 300 caracteres cada uno)
  │      + persona de Regina (INSTRUCCIONES_REGINA) + mensaje
  ├─  7. Foto adjunta: se decodifica una vez y se prepara para cada cerebro
  │      (Claude acepta jpeg/png/gif/webp de hasta 5 MB en base64; si no, analiza Gemini)
  ├─  8. Selecciona LLM según cerebro_llm:
  │       "gemini"  → google-genai (gemini-2.5-flash)               ← por defecto
  │       "claude"  → ClienteClaude, HTTPS directo a api.anthropic.com (claude-sonnet-4-6, max_tokens 1500, espera máx. 55 s, 1 reintento)
  │      Si el modelo falla → 503 { error:'llm_no_disponible', response: aviso amable }
  ├─  9. Etiquetas de puntos: [LOGRO: …] y [PREMIO: …] → user.sumar(pts_X, n)  (ver §5)
  ├─ 10. Retira las etiquetas del texto ANTES de responder, guardar historial y sintetizar voz
  ├─ 11. Historial: añade el turno y conserva los últimos 14 mensajes
  │      (cada texto recortado a 1 200 caracteres; el documento de Firestore tiene tope de 1 MiB)
  ├─ 12. message_count += 1, last_message = ahora  →  UN solo guardar() (update parcial)
  ├─ 13. Voz premium: si premium_voice=true y motor_voz ∈ {journey, neural2}
  │      → Google Cloud TTS (es-US-Journey-F / es-US-Neural2-A, MP3 en base64)
  └─ 14. Devuelve { response, audio, puntos, logro, is_premium, intentos_restantes }

Frontend
  ├─ Renderiza la burbuja de chat con `response`
  ├─ Si `audio` → lo reproduce / lo deja en el botón de bocina
  └─ actualizarInsigniasVisuales(puntos) → actualiza barras/badges
```

### 4.2 Selección de LLM en tiempo real

El usuario puede cambiar de modelo en el panel de ajustes (`sel-cerebro-llm`). El valor se envía en cada request; el backend no guarda el modelo elegido entre requests. Ambos modelos reciben **exactamente el mismo prompt**, garantizando consistencia de personalidad.

Modelos en uso (no cambiarlos sin pedirlo): chat `gemini-2.5-flash` y `claude-sonnet-4-6`; moderación de la Red de Rescate: texto con `claude-haiku-4-5-20251001` y texto + foto con `gemini-2.5-flash` (§6.3); voz `es-US-Journey-F` y `es-US-Neural2-A`.

Gemini se invoca desde un solo punto, `gemini_generar(contenido)` (un texto, o texto + fotos), sobre un cliente `google-genai` que se crea de forma perezosa en la primera llamada (`gemini_cliente()`) y con un tope de espera de 60 s y un solo intento (por debajo de los 120 s de gunicorn y de Cloud Run) y un **tope de tokens de salida** (8 192 el chat y el análisis de fotos, 6 144 los artículos del blog y 1 024 el resumen de sesión; §4.5). Si el modelo devuelve una respuesta vacía o bloqueada se lanza `ValueError`, igual que hacía `.text` en el SDK anterior, y cada ruta conserva su manejo de error de siempre (en el chat, 503 `llm_no_disponible`). Lo usan el chat (con o sin foto), `/guardar_resumen` y la generación de artículos del blog.

### 4.3 Variables de entorno del backend (Cloud Run + Secret Manager)

```
GEMINI_API_KEY            → Google AI Studio
ANTHROPIC_API_KEY         → Anthropic Console
TTS_API_KEY               → Google Cloud TTS API (en Secret Manager el secreto se llama GOOGLE_TTS_API_KEY)
MERCADOPAGO_ACCESS_TOKEN  → MercadoPago Dashboard
AUTOPILOTO_KEY            → OPCIONAL. Clave para que un programador externo de tareas
                            (p. ej. Cloud Scheduler) llame a POST /admin/autopiloto_blog con {"key": "..."}.
                            Si no está definida esa vía queda CERRADA; el botón del Centro de Mando
                            sigue funcionando con la sesión de administrador.
SECRET_KEY                → Reservada (secreto JWT_SECRET): hoy ninguna ruta la lee (el servicio la tiene configurada)
RESCATE_ADMINS            → OPCIONAL. Correos (separados por comas) de administradores de la Red de Rescate
                            ADEMÁS del Director; su correo debe estar VERIFICADO (ver §6.3 y §6.4).
MERCADOPAGO_WEBHOOK_SECRET   → «Clave secreta» de Webhooks en Mercado Pago (Tus integraciones → Webhooks →
                            Configurar notificaciones). Con ella el webhook valida la cabecera x-signature de cada
                            aviso (HMAC-SHA256). Para el código es OPCIONAL (sin ella el webhook funciona como
                            siempre); EN PRODUCCIÓN YA ESTÁ MONTADA desde el 2026-12-09, tomada del secreto
                            `MP_WEBHOOK_SECRET` de Secret Manager (el nombre del secreto y el de la variable no
                            coinciden). Se limpia de BOM y espacios como los demás. Detalle y reversa en §9.2.
MERCADOPAGO_WEBHOOK_ESTRICTO → OPCIONAL. Con "1" se rechaza (401) todo aviso SIN firma. Actívalo solo cuando todas
                            las notificaciones de tu cuenta ya traigan x-signature.
```

Firestore y Firebase Auth **no llevan variable**: usan las credenciales de la cuenta de servicio (§3.4).

**Nunca** se commitean al repositorio. En dev local, se cargan desde `backend/.env` (excluido por `.gitignore`; plantilla en `backend/.env.example`). En producción, Cloud Run los inyecta desde Secret Manager.

> **Invariante de Mercado Pago:** el token se lee como `os.environ.get('MERCADOPAGO_ACCESS_TOKEN', '').replace('\ufeff', '').strip()`. Ese `\ufeff` es el **BOM** (marca de orden de bytes, carácter invisible U+FEFF) que se cuela cuando el secreto se guarda desde Windows. Quitarlo es lo que mantiene vivo el checkout: **no "normalizar" ni simplificar esa línea.**
>
> **Lo mismo vale para `TTS_API_KEY`:** el secreto de la voz también se guardó con BOM y Google lo rechazaba como `API key not valid` (la voz premium caía en silencio a la voz nativa del navegador). Ahora se lee como `(os.environ.get('TTS_API_KEY') or '').replace('\ufeff', '').strip()`. Si agregas otro secreto, aplícale la misma limpieza.

> **Secretos ya limpios.** El secreto `GOOGLE_TTS_API_KEY` de Secret Manager tiene una versión nueva y limpia (versión 4: 39 bytes, sin BOM, con la forma de una llave de Google); la versión 3 (con BOM) quedó **deshabilitada** (no destruida: `gcloud secrets versions enable 3 --secret=GOOGLE_TTS_API_KEY --project=academia-robles-cloudrun` la reactivaría) y la voz premium se comprobó después de deshabilitarla. La limpieza del código se **conserva igualmente** como doble seguro: si alguien vuelve a guardar el secreto desde Windows, la voz premium no se rompe. El secreto de Mercado Pago **no** se tocó (su limpieza en código es la que lo mantiene vivo).

### 4.4 Mapa de rutas del backend

| Ruta | Método | Quién puede llamarla |
|------|--------|----------------------|
| `/` | GET | Pública (indicador de que el servicio está en línea) |
| `/precalentar` | GET | Pública y **simple** (sin cabeceras especiales: no provoca preflight de CORS). Despierta la instancia y carga los clientes (Firebase, Claude y Gemini a la vez; el de Claude ya no tiene SDK que importar; responde `{ok, listo, pasos_ms, ms}`); no toca Firestore, Storage ni ninguna IA. Tope por IP |
| `/registro_google` | POST | Sesión |
| `/chat` | POST | Sesión |
| `/guardar_resumen` | POST | Sesión |
| `/payment_links` | POST | Sesión |
| `/canjear_codigo` | POST | Sesión |
| `/generar_cupon_maestro` | POST | Sesión |
| `/reclamar_racha` | POST | Sesión |
| `/eliminar_cuenta` | POST | Sesión (borra solo el documento propio) |
| `/feedback` | POST | Pública (si trae sesión, registra quién escribe; si no, "Anonimo") |
| `/moderate` | POST | Sesión (modera un texto con Claude Haiku; la Red de Rescate ya modera sola al crear y editar) |
| `/ilustrar` | POST | Sesión |
| `/rescate/reportes` | POST | Sesión con **Google vinculado** (publicar; ver §6.3) |
| `/rescate/reportes/<id>` | PATCH, PUT, DELETE | El autor del reporte o un administrador de la Red (§6.3) |
| `/rescate/reportes/<id>/aprobar` | POST | Administrador de la Red (§6.6) |
| `/rescate/reportes/<id>/denunciar` | POST | Sesión con **Google vinculado**, sobre un reporte ajeno y publicado (§6.8) |
| `/rescate/admin/bloquear`, `/rescate/admin/desbloquear` | POST | Administrador de la Red (§6.8) |
| `/rescate/admin/bloqueados` | GET | Administrador de la Red (§6.8) |
| `/webhook` | POST, GET | Mercado Pago (cada pago se verifica contra la API de MP y se procesa una sola vez; ver §9) |
| `/blog`, `/blog/<slug>` | GET | Pública |
| `/panel-robles` | GET, POST | GET → 403; POST con `id_token` de administrador |
| `/admin/crear_codigo`, `hacer_premium`, `banear`, `desbanear`, `purgar_fantasmas`, `borrar_articulo`, `generar_articulo`, `exportar_csv` | POST (CSV: GET) | Administrador (Bearer) |
| `/admin/autopiloto_blog` | POST | Clave `AUTOPILOTO_KEY` **o** sesión de administrador |

CORS: solo `reginavalentina.com`, `www.reginavalentina.com` y `localhost`/`127.0.0.1`; cabeceras permitidas `Content-Type` y `Authorization`; métodos GET, POST, PUT, PATCH, DELETE y OPTIONS (el preflight de PATCH y DELETE se probó). Las rutas que cuestan dinero responden **429 `demasiadas_peticiones`** al pasarse de su límite (§4.5).

### 4.5 Control de frecuencia y de costo (FinOps)

Cada llamada a Claude, Gemini o Google TTS cuesta dinero y el servicio escala a cero (`min-instances=0`). El control es **ligero, sin infraestructura nueva y sin costo**:

**Límite de frecuencia** (decorador `@limitar(...)`, clase `LimiteDeFrecuencia`): ventana deslizante **en memoria**, por usuario (uid del token) o, en las rutas públicas, por IP (el extremo derecho de `X-Forwarded-For`, el que añade Cloud Run). No consulta Firestore. Es **por instancia** (como mucho 5, ver `maxScale`) y se reinicia en cada arranque en frío: es un freno de seguridad contra bucles, scripts y cuentas abusivas, **no una cuota de facturación** (esa sigue siendo la cuota del chat y los presupuestos de abajo). Al pasarse responde `429 { error, response, codigo: 'demasiadas_peticiones', reintentar_en }` con la cabecera `Retry-After`; el texto amable viaja también en `response` para que el chat lo muestre. Se apaga con `RATE_LIMIT_ACTIVO = False`. Las IPv6 se cuentan por su bloque **/64** (una conexión recibe millones de direcciones: contarlas una por una dejaría rotar sin tope), y si la memoria se llena se sueltan solo las cuentas **más antiguas** (el 10 %), no todas (vaciarlo todo dejaba a quien inundara de claves nuevas poner a cero los contadores de los demás).

| Regla | Ventana corta | Ventana larga |
|-------|---------------|---------------|
| `/chat` | 12 por minuto | 150 por hora |
| `/ilustrar` | 4 por minuto | 30 por hora |
| `/moderate` | 6 por minuto | 60 por hora |
| `/payment_links` | 6 por minuto | 30 por hora |
| `/guardar_resumen` y `/admin/generar_articulo` | 3 por minuto | 20 por hora |
| `/canjear_codigo` (también frena adivinar códigos) | 10 por 10 min | 40 por día |
| `/feedback` (por IP) | 5 por 10 min | 20 por día |
| `/admin/autopiloto_blog` (por IP) | 3 por 10 min | 12 por día |
| `/precalentar` (por IP) | 10 por minuto | 120 por hora |
| `/blog`, `/blog/<slug>` (por IP) | 60 por minuto | — |
| `POST /rescate/reportes` | 5 por 10 min | 20 por día |
| `PATCH` y `DELETE /rescate/reportes/<id>` | 20 por 10 min | 100 por día |
| `/rescate/reportes/<id>/aprobar` | 60 por 10 min | — |
| `/rescate/reportes/<id>/denunciar` | 10 por 10 min | 40 por día |
| `/rescate/admin/bloquear` y `desbloquear` | 10 por 10 min | — |
| `/rescate/admin/bloqueados` | 30 por 10 min | — |

**Topes de salida y de espera en cada llamada a una IA** (ninguna queda abierta sin límite, y ninguna se reintenta en bucle):

| Llamada | Tope de tokens de salida | Espera máxima |
|---------|--------------------------|---------------|
| Chat con Claude Sonnet 4.6 | `max_tokens` 1 500 | 55 s, un reintento |
| Moderación de texto (Claude Haiku 4.5) | `max_tokens` 200 | 25 s, un reintento |
| Chat y análisis de foto con Gemini 2.5 Flash | 8 192 | 60 s, un intento |
| Artículos del blog (Gemini) | 6 144 | 60 s, un intento |
| Resumen de sesión (Gemini) | 1 024 | 60 s, un intento |
| Moderación multimodal (Gemini, texto + foto) | `max_output_tokens` 700, `temperature` 0, `thinking_budget` 0 | 30 s por intento, 2 intentos |
| Voz premium (Google Cloud TTS) | — | 10 s |

**Claude va por HTTPS directo** (`ClienteClaude`, §6.9): el reintento tiene un tope duro de **uno** (`range(2)` en el código, sin bucles abiertos), solo ante falta de respuesta, 408, 409, 429 o 5xx, esperando como mucho 4 s (si la API pide más con `Retry-After`, se rinde); es el **único `time.sleep` del backend** y las pruebas lo vigilan. Una respuesta 4xx de otro tipo (llave mala, petición inválida) no se reintenta. La llave nunca aparece en un mensaje de error ni en el registro.

Además, un mensaje del chat no puede pasar de **4 000 caracteres** (`MAX_CARACTERES_MENSAJE`), el historial guardado se recorta (14 mensajes de 1 200 caracteres como máximo; al modelo viajan los últimos 8 turnos de 300 caracteres) y la subida de una foto está acotada a 8 MB. **No hay hilos ni tareas en segundo plano:** el único grupo de hilos (`hilos_de_trabajo`, 8 como máximo) corre tareas de UNA petición y se espera dentro de ella.

**Presupuestos y alertas (fuera del repositorio, estado al 2026-12-09; solo herramientas gratuitas de Google Cloud, sin exportaciones de facturación con costo):**

| Proyecto | Presupuesto | Umbrales con aviso por correo |
|----------|-------------|-------------------------------|
| `academia-robles-cloudrun` (Cloud Run, Secret Manager) | **500 MXN** al mes (`FinOps_Academia_500MXN`; hasta el 2026-12-09 fue `FinOps_Academia_2500MXN` con 2 500 MXN) | 50 %, 80 % y 100 % (250, 400 y 500 MXN), además de una notificación a Pub/Sub |
| `regina-valentina-app` (Firebase) | 350 MXN | 50 %, 80 %, 90 % y 100 % |

Ambos son **mensuales** (mes calendario, hora del Pacífico), miden el gasto **neto de créditos** y sus umbrales son de gasto real. El nombre del presupuesto de `academia-robles-cloudrun` lleva el monto: si vuelve a cambiar, renómbralo también. El tópico de Pub/Sub `billing-alerts-ar` **no tiene ninguna suscripción**, así que no dispara ninguna automatización: el aviso real es el correo a los administradores de la cuenta de facturación. Un presupuesto **avisa, no detiene el gasto**.

Se consultan con `gcloud billing budgets list --billing-account=<id> --billing-project=academia-robles-cloudrun` (la API de Budgets está habilitada solo en `academia-robles-cloudrun`; no se habilitó nada más). Revisión: Facturación → *Informes* (`https://console.cloud.google.com/billing/<id-de-la-cuenta>/reports`) y *FinOps Hub* (`https://console.cloud.google.com/billing/optimize`, eligiendo la cuenta); los permisos para abrirlos se comprobaron con `testIamPermissions`. **Recordatorio:** la factura de **Anthropic** no pasa por Google Cloud; hay que vigilar su consola (`console.anthropic.com`) por separado.

---

## 5. Motor de Gamificación

### 5.1 Arquitectura General

```
LLM response (texto crudo)
     │
     └─ Regex: \[LOGRO:\s*([^|\]]+?)\s*\|\s*PUNTOS:\s*(\d+)\s*\]
              ↓
         Extrae: skill_name, points_value  (puntos = min(valor, LOGRO_PTS_MAX = 5))
              ↓
         Mapa normalizado (tolera acentos y mayúsculas):
           "Líder de la Manada"   → pts_lider
           "Maestro Zen"          → pts_zen
           "Autocontrol"          → pts_autocontrol
           "Atleta Perruno"       → pts_atleta
           "Socio Supremo"        → pts_socio
              ↓
         user.sumar('pts_X', n)  →  Firestore Increment(n)  (atómico: nunca lee-y-reescribe el total)
              ↓
         Return puntos dict → Frontend → actualizarInsigniasVisuales()
```

**Etiqueta heredada `[PREMIO: lider=a, zen=b, autocontrol=c, atleta=d, socio=e]`:** sigue aceptándose, pero cada categoría recibe como máximo lo mismo que un `[LOGRO]` (`LOGRO_PTS_MAX` = 5). Así el modelo no puede repartir puntos sin tope por esta vía. El tope es **por categoría** (un `[PREMIO]` puede dar hasta 5 a cada una de las 5); si algún día se prefiere un tope por mensaje, es un cambio de una línea en `/chat`.

Las etiquetas se eliminan del texto antes de responder, de guardar el historial y de sintetizar la voz.

### 5.2 Las 5 Habilidades

| Skill | Emoji | Concepto | Campo en `usuarios/{uid}` |
|-------|-------|----------|----------|
| Líder de la Manada | 🟢 | Liderazgo calmo, guía sin coerción | `pts_lider` |
| Maestro Zen | 🔵 | Ambiente libre de estrés, calma | `pts_zen` |
| Autocontrol | 🔴 | Consistencia y paciencia del humano | `pts_autocontrol` |
| Atleta Perruno | 🟠 | Ejercicio físico y enriquecimiento | `pts_atleta` |
| Socio Supremo | 🌟 | Vínculo emocional profundo | `pts_socio` |

### 5.3 Flujo Visual en Frontend

```javascript
actualizarInsigniasVisuales(puntos) {
    // Para cada skill: actualiza barra de progreso CSS width %
    // Si puntos >= umbral → activa insignia (badge diamond animado)
    // Si todas las insignias activas → desbloquea "Master Trophy" 🏆
}
```

Los umbrales de insignia y el diseño de las barras se gestionan completamente en el frontend (CSS + JS). El backend solo persiste enteros crudos.

### 5.4 Cupones de Gamificación

Los cupones viven en `cupones/{CODIGO}` (el código en mayúsculas **es** el id del documento: eso garantiza unicidad sin consultas). Hay dos modos:

**A) Cupones estándar** (creados desde el Centro de Mando, `POST /admin/crear_codigo`):
```
cupones/{CODIGO} = { codigo, dias_regalo, usos_restantes, activo, tipo:'estandar',
                     owner_user_id:null, expires_at:null, creado }
```
Se canjean en `POST /canjear_codigo`. El canje es una **transacción de Firestore**: aunque lleguen dos peticiones a la vez, un cupón de 1 uso nunca se canjea dos veces. Al canjear: `is_premium = True`, `pago_real = False`, `message_count = 0` y `premium_until` se **suma** a lo que ya tuviera de VIP vigente (parte de la fecha mayor entre ahora y su vencimiento actual). Estados de error: inválido, expirado, agotado.

**B) Cupón Maestro / Gran Premio** (recompensa máxima de gamificación):
- Endpoint: `POST /generar_cupon_maestro` (requiere sesión).
- **Anti-fraude**: el backend valida **desde la base** que las 5 habilidades tengan al menos 100 puntos cada una. El frontend **nunca** puede falsificar esto.
- Todo ocurre en una transacción: si el usuario ya tiene un cupón `gran_premio` activo y vigente, se le devuelve ese; si no, se acuña `MAESTRO-XXXXXXXX` con `tipo='gran_premio'`, `dias_regalo=30`, `usos_restantes=1`, `expires_at = ahora + 7 días` y `owner_user_id = uid`.
- Es de uso único y con expiración; si expira sin canjearse, queda inactivo.

### 5.5 Gemas y Sistema de Contador V1265

Las gemas son la capa visual más reciente del motor. Se renderizan en el frontend como íconos premium asociados a las insignias desbloqueadas. No tienen un campo propio en la base — se derivan del estado de los `pts_*`. La lógica de visualización vive en `actualizarInsigniasVisuales()`.

### 5.6 Racha diaria con bono real: `POST /reclamar_racha`

```
Frontend (racha en localStorage: regina_streak / regina_last_interaction)
  │   Cuando la racha SUBE (día consecutivo, racha ≥ 2) → regina_racha_pendiente = hoy
  │   Con la sesión ya sincronizada → reclamarBonoRacha()
  └─ POST /reclamar_racha   Authorization: Bearer <ID token>

Backend (transacción de Firestore sobre usuarios/{uid})
  ├─ Cuenta vetada → 403
  ├─ racha_fecha == hoy → { otorgado:false, ya_reclamado:true, bono:0 }   (idempotente)
  └─ si no → racha_fecha = hoy  y  pts_socio += 5 (Increment)  → { otorgado:true, bono:5 }
       «hoy» = fecha en hora del centro de México (UTC−6 fijo; sin horario de verano desde 2022)
```

Respuesta: `{ otorgado, ya_reclamado, bono, fecha, puntos }`. Leer y escribir van en la **misma transacción**: dos pestañas, un doble clic o un reintento de red abonan una sola vez. El bono es de +5 puntos reales a "Socio Supremo" (`pts_socio`), por lo que no se pierde con la siguiente respuesta del chat.

---

## 6. Red de Rescate — `rescate.html`

### 6.1 Propósito

Tablón comunitario para reportar y buscar mascotas extraviadas en CDMX. Es una funcionalidad secundaria pero estratégica: genera tráfico orgánico y refuerza el posicionamiento de "comunidad animal responsable". Es **gratuita**.

### 6.2 Modelo de acceso: leer es público, publicar exige Google

**Leer no pide nada.** Al abrir `rescate.html` el feed se enciende de inmediato (consulta directa a Firestore bajo reglas) y se puede, **sin iniciar sesión**:

- ver los reportes en vivo,
- filtrar por las 16 alcaldías de CDMX y por Perdido/Encontrado,
- ordenar el feed,
- copiar los datos de contacto y abrir WhatsApp.

Esto funciona también dentro de los navegadores integrados de WhatsApp, Facebook e Instagram (ver §6.5).

**Publicar sí exige sesión de Google.** Solo cuando alguien intenta publicar (o usar una acción que requiere cuenta) aparece el diálogo de acceso, que se puede cerrar de cuatro formas ("Ahora no", cerrar, fondo, tecla Esc). La sesión de Firebase es la misma que la del chat: si ya entraste en `reginavalentina.com`, aquí ya estás dentro (sincronización automática). Con sesión, además, cada autor **gestiona sus propios reportes**: editarlos, marcarlos Encontrado/Perdido y eliminarlos (§6.3).

### 6.3 Flujo de Publicación con Moderación y gestión de reportes (CRUD en el servidor)

**Principio:** el navegador **solo lee** `red_rescate` (feed público en vivo con `onSnapshot`, sin sesión y sin depender del arranque de Cloud Run). **Todo lo que escribe** un reporte o su foto —publicar, editar, cambiar de estado, aprobar, eliminar— pasa por el backend, que verifica el ID token (`Authorization: Bearer`), modera el texto y decide quién puede hacer qué. El resultado de la moderación ya no depende de lo que mande el navegador.

| Ruta | Quién | Qué hace |
|------|-------|----------|
| `POST /rescate/reportes` | Sesión con Google vinculado | Crea el reporte (JSON o `multipart/form-data` con la foto opcional `foto`) |
| `PATCH` o `PUT /rescate/reportes/<id>` | El autor (uid del token = `publicado_por_uid`) o un administrador | Edición parcial: nombre, especie, estado (`perdido`/`encontrado`), alcaldía, descripción, contacto, foto nueva o `quitar_foto` |
| `DELETE /rescate/reportes/<id>` | El autor o un administrador | Borra la foto de Storage y luego el documento |
| `POST /rescate/reportes/<id>/aprobar` | Administrador de la Red | Libera un reporte en cuarentena |
| `POST /rescate/reportes/<id>/denunciar` | Sesión con Google vinculado | Denuncia un reporte ajeno (§6.8) |
| `POST /rescate/admin/bloquear` · `desbloquear` y `GET /rescate/admin/bloqueados` | Administrador de la Red | Bloqueo de autores (§6.8) |

```
Usuario llena el formulario (nombre, especie, estado, alcaldía, descripción, contacto, foto opcional)
  │
  ├─ 0. En cuanto muestra intención de usar el servidor (empieza a escribir, elige una foto, toca Editar) el navegador
  │      llama a GET /precalentar: la instancia de Cloud Run despierta MIENTRAS la persona escribe (§6.9)
  ├─ 1. Foto: se ALIGERA en el navegador (§6.9) y se muestra la vista previa con «Aligerada: 4.9 MB → 182 KB · 1200×900 px»
  ├─ 2. Validación local de los campos (antes de pedir cuenta o juramento)
  ├─ 3. requestAccess()  → sesión de Google (si no hay, abre el diálogo; si la cierra, se cancela sin error)
  ├─ 4. ensureOath()     → Juramento de la Comunidad (UNA vez por dispositivo, justo antes de publicar;
  │                         clave localStorage `rescate_juramento_aceptado`; se puede declinar)
  └─ 5. publishReport()  → POST /rescate/reportes   (FormData: campos + `clave` + `foto`; XHR con barra de avance)
        │
        Backend (rescate_crear, @requiere_sesion; límite 5 por 10 min y 20 por día):
        ├─ exige 'google.com' en las identidades del token (403 `requiere_google`), que la cuenta no esté bloqueada
        │   (403 `cuenta_bloqueada`) y valida los campos (listas de especie/estado, las 16 alcaldías, topes 60/600/120,
        │   texto limpio de caracteres de control)
        ├─ idempotencia: el id del documento es la `clave` que generó el navegador (r + 24 hex); si la red se corta
        │   y se reintenta con los mismos datos se devuelve el reporte ya guardado (`ya_existia`) en vez de duplicarlo
        ├─ revisión con IA y subida de la foto A LA VEZ (la espera es la de la más lenta, no la suma):
        │     · sin foto → Claude Haiku 4.5 revisa nombre, especie, descripción y contacto
        │     · con foto → Haiku (texto) y UNA llamada multimodal a gemini-2.5-flash (texto + foto) corren en paralelo;
        │       el reporte se publica solo si pasan las dos: el texto cumple las normas, la foto es apta para todo
        │       público Y es coherente con un reporte genuino de mascota perdida o encontrada (la coherencia es de
        │       CATEGORÍA, no de detalle: ver «Criterio de coherencia» en §6.9)
        │     aprueba → `estado_moderacion = 'publicado'` · rechaza → `'cuarentena'`, con `origen_cuarentena = 'ia'` y la
        │     explicación en `motivo_ia`, que el panel de auditoría muestra («Texto: …», «Foto no apta para todo público: …»,
        │     «Foto incoherente con un reporte de mascota: …»)
        │     si la IA no responde sobre el TEXTO → se publica (fail-open) pero queda `moderado = false` para poder revisarlo
        │     una FOTO que la IA no pudo revisar (error, filtros de seguridad de Gemini, respuesta incompleta) NUNCA se
        │     publica: cuarentena con «No se pudo revisar la foto automáticamente…» (una imagen explícita no se deshace)
        ├─ foto opcional: se identifica por sus bytes (JPEG, PNG, WEBP o GIF; HEIC no), pesa ≤ 8 MB y es FIJA: un GIF animado,
        │   un WEBP animado o un APNG se rechazan con 415 `foto_animada` (Gemini solo mira el primer cuadro: comprobado con la
        │   API real, ver §6.9) y un GIF que no se puede recorrer completo, con 415 `foto_invalida`;
        │   se guarda como `red_rescate/<id>-<sufijo aleatorio>.<ext>` (`if_generation_match=0`) con
        │   `Cache-Control: public, max-age=31536000, immutable` (el nombre cambia con cada foto, así que es seguro)
        │   Si Storage falla → 503 `foto_no_disponible` y el navegador ofrece "Publicar sin foto" (el formulario se conserva)
        └─ Firestore  red_rescate/{id}.create(...)   (los mismos 17 campos de siempre; ver §8.4)
              ├─ estado_moderacion = 'publicado'  → visible para todos
              └─ estado_moderacion = 'cuarentena' → solo lo ven los administradores, que lo aprueban o lo borran
```

**Editar, cambiar de estado y eliminar (botones del autor).** En `rescate.html`, las tarjetas de la cuenta conectada muestran una barra "Tu reporte" con tres botones de tema oscuro: **Marcar como Encontrado** (o **Volver a Perdido**), **Editar** y **Eliminar**. A los visitantes y a las demás cuentas no se les dibuja nada de esto; aun así el servidor vuelve a comprobar el autor, así que ocultar un botón es comodidad, no seguridad.

- **Editar** reutiliza el panel de publicación: banner "Editando: …", título "Editar reporte", botón **Guardar cambios**, **Cancelar edición**, datos y foto actuales cargados (la foto se puede cambiar o quitar, con "Deshacer"). Solo se envía lo que cambió respecto al reporte original. Si el usuario escribía un reporte nuevo, ese borrador se guarda y se restaura al terminar. Cancelar con cambios pide confirmar.
- **Cambio rápido de estado** envía `PATCH {estado}` y actualiza la tarjeta al instante; los botones de esa tarjeta quedan deshabilitados mientras el servidor trabaja (un doble toque envía una sola petición) y el foco de teclado vuelve al mismo botón cuando termina. Si ese reporte está abierto en edición, el campo Estado del panel se pone al día.
- **Eliminar** abre un aviso de confirmación (no el `confirm()` nativo): el foco inicial cae en "Cancelar", Tab no se escapa del aviso y Escape o tocar fuera cancelan. El servidor borra primero la foto (si Storage falla, el reporte sigue en pie y se puede reintentar) y luego el documento.
- **Moderación al editar:** si cambia el nombre, la descripción o el contacto, el texto resultante vuelve a pasar por Claude Haiku; si se cambia la **foto**, se revisa de nuevo con Gemini (texto + foto), y si solo cambia la foto Haiku no se vuelve a pagar (el texto ya estaba revisado, pero Gemini lo lee junto con la foto nueva). Su veredicto manda: un reporte rechazado va a cuarentena (sale del feed). Una cuarentena por **denuncias** o por **bloqueo del autor** solo la levanta la administración: editar no la salta. Una cuarentena **de la IA** solo la levanta una edición que vuelva a revisar **todo lo que la sostenía** (revisión independiente del 2026-12-08: antes, cambiar una letra del texto de un reporte retenido por su *foto* aprobaba solo el texto nuevo y publicaba la foto retenida; y cambiar solo la foto de uno retenido por su *texto* no volvía a pasar el texto por Haiku): **foto nueva** → se revisa el reporte completo (Gemini con texto + foto y, aunque el texto no cambiara, también Haiku) y, si pasa, se publica; **quitar la foto** → se revisa el texto guardado y, si pasa, se publica sin foto; **reporte retenido sin foto** → basta con corregir el texto. Si el reporte conserva una foto que esta edición no cambió, **cambiar solo el texto no lo publica**: sigue en cuarentena (la explicación anterior se conserva y, si el texto nuevo también lo bloquea la IA, se le suma «Texto tras editar: …») hasta que la administración lo apruebe o se suba una foto nueva. La administración ve la foto en el panel (§6.6). Si la IA **no responde** sobre el texto, se conserva el estado que ya tenía —una falla de la IA nunca publica un reporte que estaba en cuarentena— y el reporte queda con `moderado = false`; una foto nueva que no se pudo revisar va a cuarentena. Cambiar solo especie, estado o alcaldía no vuelve a moderar.
- **Fotos:** al reemplazar se sube la nueva, se guarda el documento y **después** se borra la anterior, así que un fallo intermedio nunca deja el reporte sin foto (si lo que falla es el borrado de la anterior, queda una línea de advertencia en el log y una foto huérfana sin efecto). Solo se borran objetos del bucket del proyecto bajo `red_rescate/`, nunca una dirección externa.
- **Ediciones simultáneas:** el servidor guarda con `last_update_time` del documento leído; si otra edición ganó (otra pestaña, o autor y administración a la vez) responde **409 `conflicto`** y limpia la foto recién subida.
- **Quién es administrador de la Red** (para editar/borrar/aprobar reportes ajenos): el Director (correo verificado), los correos verificados listados en la variable de entorno `RESCATE_ADMINS` (separados por comas) y las cuentas con `usuarios/{uid}.is_admin = true`. El administrador no ve botones de autor en reportes ajenos: modera desde el panel de auditoría (§6.6).
- Los errores del servidor llegan al usuario en español (`{error, codigo}`): `datos_invalidos`, `no_autobloqueo` (400), `sesion_invalida` (401), `requiere_google`, `no_autorizado`, `cuenta_bloqueada`, `no_autodenuncia`, `no_bloquear_admin` (403), `no_existe`, `no_bloqueado` (404), `conflicto`, `ya_denunciado`, `no_publicado` (409), `foto_grande` (413), `foto_invalida`, `foto_animada` (415), `demasiadas_peticiones` (429), `foto_no_disponible` (503).

### 6.4 Seguridad: reglas de Firestore y de Storage

Como todas las escrituras las hace el backend con credenciales de servicio (no pasan por las reglas), **las reglas quedaron en solo lectura**.

**`firestore.rules` → `red_rescate/{id}`**

| Operación | Quién | Condición |
|-----------|-------|-----------|
| `get` (un documento suelto) | Cualquiera (sin sesión) | Solo reportes con `activo == true` **y** `estado_moderacion == 'publicado'`. Los de cuarentena únicamente los lee un administrador (panel de auditoría) |
| `list` (el feed y el panel de auditoría) | Cualquiera (sin sesión) | La misma condición que `get` **y además** una cota de paginación: la consulta debe traer `.limit(n)` con **n ≤ 150** (`request.query.limit <= 150`). Sin `.limit(...)` o con más de 150 la lectura recibe `permission-denied` |
| `create`, `update`, `delete` | **Nadie** desde un navegador | `allow ... : if false` (ni siquiera la administración: aprobar y borrar van por el backend) |

`esAdmin()` exige `email_verified == true` y que el correo esté en la lista de administración (los dos correos de `ADMIN_EMAILS`); hoy solo sirve para **leer** la cuarentena.

**Cota de paginación (desde el 2026-12-09).** `get` y `list` van en reglas separadas porque `request.query` solo existe en las listas (un `get` no trae consulta). La cota es 150 porque el feed de `rescate.html` pide `.limit(120)` y el panel de auditoría `.limit(ADMIN_QUARANTINE_LIMIT = 100)`; son las **únicas dos consultas** del frontend y ninguna lee un documento suelto. Si algún día el feed necesita más de 150, hay que subir la cota **y** el `.limit` del frontend a la vez, y desplegar las reglas a mano (`firebase deploy --only firestore --project regina-valentina-app`; el CI no las despliega). Un `rescate.html` en caché que consultara sin `.limit` recibiría `permission-denied` hasta recargarse: el `.limit(120)` del feed existe desde la primera versión de la página (ninguna copia vieja del feed se ve afectada), pero el `.limit(100)` de la cuarentena del panel de auditoría solo desde el 2026-12-07 (commit `e1a56ae`), así que un administrador con una copia anterior en caché tendría que recargar. Lo que la cota **no** hace: impedir que un script pida muchas veces 150 documentos (acota el tamaño de cada consulta, no su número; para eso están App Check y el límite de cuota, §12.2).

**`firestore.rules` → `suscriptores_blog/{id}`:** cualquiera puede **crear** (correo válido de hasta 254 caracteres, `timestamp == request.time`); nadie puede leer, modificar ni borrar desde el navegador. **Todo lo demás** (`usuarios`, `cupones`, `articulos_blog`, `buzon`, `pagos_mp`…) está denegado a los navegadores.

**`storage.rules` → `red_rescate/{archivo}`:** `get` público (las fotos salen en el feed por su dirección `https://firebasestorage.googleapis.com/v0/b/<bucket>/o/<objeto>?alt=media`); `list` y toda escritura (`create`, `update`, `delete`) denegados; todo lo demás cerrado. Las fotos las sube y las borra solo el backend.

**Índice:** `firestore.indexes.json` define el compuesto `activo ↑ · estado_moderacion ↑ · fecha ↓`, que la consulta del feed (`limit 120`) necesita.

> **Reglas probadas.** Las reglas se evaluaron con la API de pruebas de Firebase Rules (102 casos: lectura pública, cuarentena, la cota de paginación de las listas —con el límite justo, uno por encima, sin límite y con la consulta vacía, para visitante, usuario y administrador—, ninguna escritura desde el navegador para visitante, autor, sesión sin Google y administrador, suscripciones, colecciones del backend cerradas, fotos y carpetas ajenas). Esas pruebas viven en el repositorio (`tests/test_rules.py`, §7.6). Las colecciones nuevas `rescate_denuncias` y `rescate_bloqueados` quedan cerradas a los navegadores por la regla final de «denegar todo»: **en la tercera ronda no hizo falta cambiar ni volver a desplegar `firestore.rules` ni `storage.rules`**; en la quinta ronda (2026-12-09) sí se cambió `firestore.rules` (la cota de paginación) y se desplegó a mano.

> **Lista de administradores en cuatro sitios:** `ADMIN_EMAILS` en `frontend/rescate.html` (muestra el botón de auditoría), `esAdmin()` en `firestore.rules` (lee la cuarentena), y en `backend/app.py` el `DIRECTOR_EMAIL`, la variable `RESCATE_ADMINS` y el campo `is_admin` (moderan de verdad). **Un correo que esté en los dos primeros pero no en el backend puede ver la cuarentena y pulsar Aprobar, y el servidor le responderá 403**: agrégalo a `RESCATE_ADMINS` (o márcalo `is_admin`) para que pueda moderar.

### 6.5 Navegadores integrados (WhatsApp, Facebook, Instagram)

Mucha gente llega desde un enlace compartido y abre la página dentro de la app de mensajería, donde las ventanas emergentes de Google suelen bloquearse. Por eso:

- La **lectura no depende** de la sesión ni de ventanas emergentes.
- Se detecta el navegador integrado (`isInAppBrowser()`) y se muestra un aviso discreto (se puede cerrar; recuerda el cierre en `sessionStorage`) y, dentro del diálogo de acceso, una nota amable que sugiere abrir en Chrome/Safari **para publicar**.
- Firestore se inicia con `experimentalAutoDetectLongPolling` para que el feed viva también en redes que rompen WebSocket; si la primera respuesta llega vacía desde caché se muestra "Conectando con la Red…" (con botón Reintentar) en vez de un feed vacío engañoso.
- Copiar contacto usa `navigator.clipboard` con respaldo `execCommand`.

### 6.6 Panel de auditoría (administradores)

Los administradores ven un botón de auditoría en `rescate.html` que abre el **Panel de Auditoría IA** con dos pestañas:

- **En cuarentena** (lectura directa de Firestore, que las reglas permiten solo a administradores). Cada ficha lleva una insignia de **origen** —`IA` (la moderación automática: su explicación aparece en el cuadro «Análisis IA»), `Denuncias` (la comunidad: cuántas cuentas distintas y el desglose de motivos, p. ej. «Spam o publicidad ×2, Reporte falso ×1») o `Autor bloqueado`—, y se puede filtrar por origen. Si el reporte tiene foto, la ficha la muestra como una **miniatura difuminada** (puede ser contenido explícito): un toque la revela y otro la vuelve a difuminar; así la administración decide con la foto a la vista y no a ciegas. La consulta trae como máximo 100 fichas a la vez (al resolverlas, se vuelve a abrir el panel para ver el resto). Botones: **Aprobar** (`approvePost` → `POST /rescate/reportes/<id>/aprobar`: pasa a `publicado`, queda marcado como **revisado por la administración** —`aprobado_por: 'administrador'`, `revisado_por_admin`— y sus denuncias previas se dan por revisadas, así que **no vuelve a ocultarse** por esas mismas denuncias; además se **borra `motivo_ia`** del documento: es una nota interna del análisis de la IA y, ya publicado, cualquiera podría leerla junto al nombre del autor — queda en el registro del servidor), **Bloquear Autor** (con aviso de confirmación; §6.8) y **Eliminar Definitivamente** (`deletePost` → aviso de confirmación → `DELETE /rescate/reportes/<id>`, que borra también la foto y las denuncias).
- **Autores bloqueados**: vista compacta con nombre, motivo, acción aplicada, reportes afectados y fecha, con el botón **Desbloquear** (§6.8).

Todas las acciones las ejecuta el backend después de verificar el ID token y que la cuenta sea administradora de la Red (§6.3): el botón oculto no es la seguridad.

### 6.7 Régimen Legal (Cláusula 10 de Términos)

`rescate.html` opera bajo una exención de responsabilidad robusta: la plataforma es un **canal pasivo de información**, no una agencia de rescate. Robles Bienestar no garantiza recuperación ni responde por fraudes entre usuarios. La responsabilidad máxima está contractualmente capeada al último pago del usuario o $0, lo que sea mayor.

### 6.8 Denuncias de la comunidad y bloqueo de autores

**Reportar (cualquier cuenta de Google, sobre reportes ajenos).** Cada tarjeta ajena lleva un enlace discreto «Reportar»; a quien no tiene sesión se le invita a entrar con Google al enviar. Abre un aviso con seis motivos —Spam o publicidad, Venta o cobro por el animal, Reporte falso o engañoso, Contenido ofensivo, Foto inapropiada o ajena y Otro motivo— y un botón de confirmar; envía `POST /rescate/reportes/<id>/denunciar {motivo}` y, al terminar, la tarjeta queda marcada como ya reportada.

Reglas del servidor (`registrar_denuncia_atomica`: UNA transacción, hasta 10 intentos):

| Situación | Respuesta |
|-----------|-----------|
| Sin sesión de Google | 403 `requiere_google` |
| Autor bloqueado | 403 `cuenta_bloqueada` |
| Reporte propio | 403 `no_autodenuncia` |
| Reporte inexistente | 404 `no_existe` |
| Reporte que ya está en cuarentena | 409 `no_publicado` («Ese reporte ya está en revisión. ¡Gracias por avisar!») |
| La misma cuenta otra vez | 409 `ya_denunciado` (el documento se llama como su uid: una denuncia por cuenta) |
| Motivo que no está en la lista | 400 |
| Registrada | 200 `{ok, registrada}` |

**Auto-cuarentena.** Al sumar `UMBRAL_CUARENTENA_REPORTES = 5` denuncias **pendientes de cuentas distintas**, el reporte pasa solo a `cuarentena` con `origen_cuarentena = 'denuncias'`, `denuncias_total`, `denuncias_motivos` y un `resumen_denuncias` legible para el panel («Auto-cuarentena: 5 cuentas distintas denunciaron este reporte (Spam o publicidad ×2, …). Un administrador debe revisarlo antes de que vuelva a publicarse.»). Solo la administración la levanta: **editar el texto o la foto no salta una cuarentena por denuncias ni por bloqueo** (`moderacion_en_edicion`).

**Sin recaída.** Al aprobar, en la misma transacción el reporte se marca `revisado_por_admin` y sus denuncias pendientes vuelven a cero (pasan a `revisadas`): esas mismas denuncias no lo ocultan otra vez, y solo lo harían 5 cuentas **nuevas**. Quien ya había denunciado recibe 409 aunque el reporte se haya aprobado. El documento público del reporte no lleva el correo ni el uid de quien aprobó.

**Datos.** `rescate_denuncias/{reporte}` (resumen: `total`, `pendientes`, `motivos`, `ultima`, `revisadas`, `revisado_por_admin`, `revisado_en`, `revisado_por_uid`) y `rescate_denuncias/{reporte}/denunciantes/{uid}` (`motivo`, `fecha`). Son **solo del servidor** (las reglas niegan todo a los navegadores) y se borran junto con el reporte.

**Bloqueo de autores (solo administración).**

| Ruta | Qué hace |
|------|----------|
| `POST /rescate/admin/bloquear {uid, accion, motivo, nombre}` | Crea `rescate_bloqueados/{uid}` **primero** (así una publicación o edición que ya iba en camino, con la IA revisándola, topa con el bloqueo en su última comprobación antes de guardar —y borra la foto que subió—, y si ocultar o borrar falla a medias el autor ya quedó bloqueado: repetir la orden termina el trabajo) y, según `accion`: `ninguna` (solo bloquea), `ocultar` (sus reportes publicados pasan a cuarentena con `origen_cuarentena = 'autor_bloqueado'`) o `eliminar` (borra sus reportes con sus fotos). Hasta 100 reportes por orden (`quedan_reportes` avisa si hay más). No se puede bloquear a la propia cuenta ni a otra de administración (400 `no_autobloqueo`, 403 `no_bloquear_admin`) |
| `POST /rescate/admin/desbloquear {uid}` | Levanta el bloqueo (404 `no_bloqueado` si no lo había). Los reportes ocultados **siguen en cuarentena** hasta que se aprueben uno por uno |
| `GET /rescate/admin/bloqueados` | Lista (hasta 200, la más reciente primero) para la pestaña «Autores bloqueados» |

Un autor bloqueado **no puede publicar, editar ni reportar** (403 `cuenta_bloqueada`, con un mensaje claro: «Tu cuenta fue bloqueada por la administración de la Red de Rescate…»); sí puede borrar sus propios reportes. El bloqueo es por uid de Firebase: aplica a la cuenta, no al correo.

### 6.9 La foto y el arranque en frío (por qué antes tardaba un minuto)

**Diagnóstico.** Subir una foto de 29 KB tardaba ~1 minuto con la pantalla fija en «Subiendo foto… 0 %». El tamaño de la foto no era el problema: con `min-instances=0` la primera petición del día arranca un contenedor desde cero (importar `app.py` y los SDK, sobre todo `anthropic`, tarda decenas de segundos en el peor caso) y el `Authorization` de la petición real obliga al navegador a mandar antes un preflight de CORS; el autoscaler levantó una segunda instancia para la petición real, de modo que **se esperaron dos arranques en frío seguidos** (~28–35 s cada uno) mientras la barra no se movía. *(Una medición posterior con la instancia dormida —4.ª ronda, más abajo— mostró que casi todo ese tiempo era una sola cosa: `import anthropic`, 37.5 s.)*

**Correcciones (todas dentro de `min-instances=0`, sin instancias mínimas ni tareas de fondo):**

- **Importaciones perezosas:** `google-genai`, `firebase-admin` y sus clientes se cargan en la primera llamada que los usa (importar `app.py` bajó a ~0.6 s en una laptop). Claude **no tiene SDK**: se le habla por HTTPS con un cliente mínimo (ver «El SDK de Anthropic», más abajo).
- **`GET /precalentar`** (§4.4): petición simple sin `Authorization` ni cabeceras especiales —no hay preflight— con `mode: 'no-cors'`. `warmServer()` la lanza en cuanto la persona muestra intención de usar el servidor y `publishReport()` la **espera** antes de enviar (una instancia despierta cuenta como fresca durante 4 min; espera máxima de 70 s; una sola promesa en vuelo aunque se llame varias veces). Así el arranque en frío ocurre mientras se escribe, no mientras se espera la respuesta.
- **Etapas honestas** en la barra de la foto: «Preparando la foto…» → «Conectando con el servidor…» → «Despertando el servidor… la primera vez tarda unos segundos 🐾» (solo si pasa de 1.2 s) → «Subiendo foto… N %» → «Revisando con IA y guardando…» → «La revisión está tardando un poco más…» (a los 12 s). El porcentaje solo corre mientras de verdad se suben bytes.
- **Aligerado en el navegador** (`optimizePhoto`): decodifica la imagen (el navegador aplica la orientación EXIF), la reduce a un lado mayor de **1200 px** y la guarda como **JPEG 0.86** (reduce a la mitad por pasos para no perder nitidez; un PNG con transparencia se pinta sobre blanco; un GIF siempre se convierte en **foto fija** —su primer cuadro, como JPEG— porque la revisión con IA solo mira el primer cuadro de una animación (§6.3); una foto que ya mide ≤ 1200 px y pesa ≤ 350 KB se sube tal cual). Se puede **elegir** una foto de hasta 30 MB porque se aligera antes de subir; el servidor sigue aceptando como máximo 8 MB. La vista previa usa un `blob:` local y muestra «Aligerada: 4.9 MB → 182 KB · 1200×900 px». Medido en Chrome: una foto de 4000×3000 y 4.9 MB queda en 182 KB en 524 ms; la revisión de Gemini pasó de 6.6 s (original de 2.8 MB) a 1.3 s (960 px).
- **Revisión y subida a la vez** en el servidor (`revisar_y_guardar_foto`): la espera es la de la más lenta.
- **Caché:** las fotos se guardan con `Cache-Control: public, max-age=31536000, immutable` (cada foto tiene un nombre único) y las tarjetas del feed usan `loading="lazy" decoding="async"`.
- **gunicorn con 8 hilos** (§7.3): una moderación lenta o una subida ya no deja en cola a los demás (ni al propio `/precalentar`).
- **El despertador carga los SDK a la vez** (`/precalentar`): Firebase, Claude y Gemini no dependen entre sí, así que se cargan en paralelo (un candado por SDK; el de Firebase sigue siendo `_init_lock`) y el arranque dura lo que el más lento, no la suma. La respuesta (`pasos_ms`) y el registro (`[PRECALENTAR] listo en … ms (por paso: …)`) dicen cuánto tardó cada paso.

**Medido en producción** (Cloud Run con `min-instances=0`, instancia dormida o recién creada):

| | Antes (3.ª ronda, revisión `00031`: SDK uno tras otro) | Después (revisión `00032`: SDK a la vez) |
|---|---|---|
| `GET /precalentar` en frío | 34.7 s (el contenedor ya escuchaba a los 1.7 s; el resto era cargar los SDK) | **14.5 s** (Firebase 3.8 s · Gemini 4.2 s · Claude 13.4 s en paralelo) |
| Publicar un reporte con foto de ~37 KB, clic → publicado, servidor dormido y sin tiempo de espera previo | 37.2 s (35.9 s de arranque + 1.9 s de envío y revisión con IA), medido en Chrome | Se estimó **≈ 16 s** sumando las dos partes por separado, pero la medición completa en Chrome con la `00032` dormida (4.ª ronda, abajo) dio **44.8 s**: la estimación era falsa |
| Con el servidor despierto, clic → publicado | 1.4 s | **1.0–1.6 s**, medido en Chrome |

**El SDK de Anthropic (4.ª ronda, 2026-12-08).** Las cifras de arriba se midieron justo después de desplegar, con la instancia todavía «tibia». Con la `00032` dormida desde hacía ~5 h, `GET /precalentar` tardó **43.4 s** y publicar un reporte con foto, de clic a tarjeta publicada, **44.8 s**: la sospecha de la ronda anterior («queda `import anthropic`») era la causa real, y mucho mayor de lo estimado. Importar `anthropic` 2.18.0 carga **3 756 módulos** (los modelos de pydantic de todo el SDK) y en un contenedor frío de 1 vCPU tarda **37.5 s**, contra 6.7 s de `firebase-admin` y 8.1 s de `google-genai`; como el despertador los carga en paralelo, el más lento manda.

La solución es no importarlo. El backend usa **`ClienteClaude`**, un cliente HTTPS mínimo sobre `requests` (`POST https://api.anthropic.com/v1/messages`, cabeceras `x-api-key` y `anthropic-version: 2023-06-01`) que conserva la forma `cliente.with_options(timeout=…, max_retries=1).messages.create(…)`, así que ni el chat ni la moderación cambiaron de código. Lo que garantiza: espera de conexión de 10 s y de lectura por llamada (chat 55 s, moderación 25 s); **un solo reintento como máximo** (`range(2)`), solo ante falta de respuesta, 408, 409, 429 o 5xx y esperando ≤ 4 s; no sigue redirecciones; la llave se limpia de BOM y espacios y **nunca** aparece en un mensaje de error; los errores salen como `ErrorClaude(mensaje, estado)`. `backend/requirements.txt` ya no lista `anthropic` (a propósito: si alguien lo vuelve a instalar y a importar, el arranque en frío vuelve a pasar de 40 s). Validado contra la API real (Haiku 4.5, Sonnet 4.6 y una llave falsa) y con 35 comprobaciones contra un servidor HTTP falso (forma de la petición, reintentos, `Retry-After`, errores, 16 llamadas desde 8 hilos…).

**Medido después de quitar el SDK** (revisión `00033`, commit `fab06bd`, 2026-12-08; Chrome real contra el sitio publicado, con la instancia apagada sola por Cloud Run ~15 min después del despliegue —se comprobó con la señal `Handling signal: term` de gunicorn en los registros— y la barra diciendo «Despertando el servidor…»):

| | Antes (`00032`, dormida ~5 h) | Después (`00033`, recién apagada) |
|---|---|---|
| `GET /precalentar` en frío | 43.4 s | **11.2 s** (el servidor midió 6.3 s de carga: Gemini 6.3 s · Firebase 5.0 s en paralelo · **Claude 0 ms**; el resto, ~5 s, es arrancar el contenedor, importar `app.py` y la red) |
| Publicar un reporte con foto de 36.6 KB, clic → publicado, servidor dormido | 44.8 s | **12.7 s** (10.6 s esperando que despierte + 1.9 s de envío y revisión con IA real) |
| Con el servidor despierto, clic → publicado | 1.0–1.6 s | **1.2 s** |

Es **una sola medición en frío** (el tiempo de arranque varía con la carga de la región; repítela con `node tests/e2e/run_prod_ui.js` cuando el servicio lleve ≥ 15 min sin tráfico), pero con el servidor dormido publicar pasó de ~45 s (y de ~60 s antes de la 3.ª ronda) a ~13 s, y **ya no hay una espera de «casi un minuto»**. Lo que aún pesa en el arranque en frío son `google-genai` (~6–8 s) y `firebase-admin` (~5–7 s), que se cargan a la vez; si algún día se quiere bajar más, ese es el siguiente candidato (hablarle a Gemini y a Firestore por HTTPS directo, como ya se hizo con Claude), midiendo siempre con la instancia realmente dormida.

**Una trampa que ya mordió una vez:** el entorno local usa Python 3.12 y la imagen (`backend/Dockerfile`) **3.11**. En 3.12 una f-string acepta barras invertidas y comillas repetidas dentro de las llaves; en 3.11 es un `SyntaxError` y el contenedor ni arranca. `tests/check_python_imagen.py` (parte de `run_all.py`, también en `--rapido`) lee la versión de `FROM python:X.Y` y avisa de esa sintaxis antes de desplegar.

En la práctica el arranque ocurre mientras la persona escribe (el despertador se dispara en cuanto elige la foto o toca un campo), de modo que solo lo siente quien toca «Publicar» al instante.

**Cómo medirlo:** `node tests/e2e/run_prod_ui.js` tras ≥ 15 min sin tráfico (§7.6): reporta el desglose despertar / enviar y las etapas que mostró la barra.

**Criterio de coherencia de la foto (lección de producción).** La IA multimodal decide `imagen_coherente`. Con la redacción original («muestra al animal reportado») la primera prueba contra la IA real mandó a cuarentena un reporte genuino porque la foto no tenía el «listón azul» de la descripción: en una red de mascotas perdidas las fotos suelen ser de antes de que se perdieran, así que comparar detalles es un falso positivo seguro. El criterio actual comprueba solo la **categoría**: la foto debe mostrar un animal de la especie declarada (o un cartel, collar o el lugar) y **no** compara color, pelaje, collares ni ropa con el texto. Sigue rechazando anuncios, memes, capturas, personas sin animal, paisajes y otra especie (texto «perro» con foto de un gato). Validado contra Gemini real: 7 casos × 4 repeticiones = 28/28 (el criterio anterior acertaba 12 de 18 en una muestra comparable). La prueba `tests/run_backend_tests.py` vigila que la instrucción conserve esa regla, y el humo de producción publica a propósito un reporte cuyo texto no coincide con la foto.

---

## 7. Stack de Despliegue y CI/CD

### 7.1 Topología de Ambientes

| Ambiente | Frontend | Backend |
|----------|----------|---------|
| **Producción** | Firebase Hosting (`reginavalentina.com`) | Cloud Run (`academia-robles-cloudrun`, servicio `regina-valentina`, `us-central1`) |
| **Desarrollo local** | `file://` o Live Server | `python app.py` (puerto 5000) |

El frontend detecta el ambiente dinámicamente:
```javascript
const API_URL = (hostname === 'localhost' || hostname === '127.0.0.1')
    ? 'http://127.0.0.1:5000'
    : 'https://regina-valentina-938250627989.us-central1.run.app';
```

**Dominios en Firebase Hosting:**

| Dominio | Comportamiento |
|---------|----------------|
| `reginavalentina.com` | Sitio principal |
| `www.reginavalentina.com` | **Redirección 301 permanente** a `https://reginavalentina.com` (conserva la ruta y la consulta). Su DNS es un CNAME hacia el dominio raíz. Hosting le emitió un certificado **temporal** que ya está activo (vence 2027-03-07); si en Firebase → Hosting → Dominios aparece la petición del registro TXT `_acme-challenge.www`, hay que añadirlo en el DNS para obtener el certificado definitivo |

El inicio de sesión ocurre solo en el dominio raíz (el `www` únicamente redirige), por eso `www` no figura entre los dominios autorizados de Firebase Auth.

**Cabeceras de Hosting (`firebase.json`):**
- `Cross-Origin-Opener-Policy: same-origin-allow-popups` en **todas** las rutas: deja que la ventana emergente de Google (`signInWithPopup`) vuelva a comunicarse con la página que la abrió sin que el navegador bloquee `window.closed`.
- `Cache-Control: public, max-age=31536000, immutable` para `js`, `css`, imágenes y fuentes.
- Rewrite `** → /index.html` (los archivos estáticos existentes ganan sobre el rewrite). El HTML usa el caché por defecto de Hosting (1 hora).

### 7.2 Pipeline de CI/CD (GitHub Actions + WIF)

**Workload Identity Federation** elimina las claves de cuenta de servicio estáticas. El flujo es:

```
git push → main
  │
  ├─[backend/** o .github/workflows/** cambió]→ deploy-backend.yml
  │     1. google-github-actions/auth@v2 (OIDC token, WIF)
  │     2. google-github-actions/deploy-cloudrun@v2
  │          service: regina-valentina · region: us-central1 · source: ./backend
  │          project_id: academia-robles-cloudrun
  │          flags: --service-account=regina-valentina-sa@… --min-instances=0
  │     3. Cloud Build construye la imagen Docker (backend/Dockerfile)
  │     4. Cloud Run despliega una nueva revisión (sin tiempo de inactividad)
  │        (variables y secretos se conservan de la configuración del servicio; la cuenta de servicio
  │         dedicada y el escalado a cero se reafirman en CADA despliegue con los flags de arriba)
  │
  └─[frontend/**, firebase.json, .firebaserc o workflows cambiaron]→ deploy-frontend.yml
        1. google-github-actions/auth@v2 (OIDC token, WIF)
        2. npm install -g firebase-tools
        3. firebase deploy --only hosting --project regina-valentina-app
```

Ambos workflows autentican con la misma cuenta de servicio:
`github-deploy-regina@academia-robles-cloudrun.iam.gserviceaccount.com`

**Lo que el CI NO despliega** (hacerlo a mano cuando cambien):
```
firebase deploy --only firestore,storage --project regina-valentina-app
```

### 7.3 Dockerfile y configuración de Cloud Run

```dockerfile
FROM python:3.11-slim          # imagen base ligera
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8080
# 1 proceso con 8 hilos (worker gthread); `exec` deja a gunicorn como proceso principal para que reciba el SIGTERM de Cloud Run
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-8080} --workers 1 --threads 8 --timeout 120 app:app"]
```

**Notas importantes**
- **Economía de arranque en frío:** el servicio corre con **`min-instances = 0`** (escala a cero). No se activan instancias mínimas ni se agregan tareas de fondo ni bucles en segundo plano. Por eso `firebase-admin` y el cliente de Firestore se crean de forma perezosa (§3.4). Otros parámetros del servicio: `maxScale 5`, `containerConcurrency 10` (desde el 2026-12-09; antes 80), `timeoutSeconds 120`, `startup-cpu-boost` activo.
- **Arranque en frío típico: 15–25 s** (el histórico de 14 días va de 13 a ~33 s): suman el arranque del contenedor y la importación de los SDK. Desde la tercera ronda **todos los SDK pesados se importan de forma perezosa** (`anthropic`, `google-genai`, `firebase-admin`, Firestore y Storage), así que importar `app.py` cuesta ~0.6 s en una laptop rápida y el costo se paga en la primera petición que usa cada uno; `GET /precalentar` hace ese pago por adelantado mientras la persona escribe (§6.9). Firestore casi no pesa en el arranque porque su cliente se crea en la primera petición que lo usa.
- **`--workers 1 --threads 8` (worker `gthread`):** casi todo lo que hace la app es ESPERAR (Claude, Gemini, Firestore, Storage), así que los hilos atienden varias peticiones a la vez sin duplicar la memoria de los SDK como haría un segundo proceso (el servicio tiene 512 MiB) y sin costo extra: Cloud Run factura la instancia, no los hilos. Un hilo bloqueado en Claude ya no deja en cola a los demás. La concurrencia de Cloud Run es **10** desde el 2026-12-09 (antes 80), apenas por encima de los 8 hilos: como mucho 2 peticiones por instancia esperan un instante en la cola de gunicorn (bajo el tope de 120 s) y el resto se reparte entre instancias nuevas (hasta 5, o sea 50 peticiones simultáneas en total). Se fijó con `gcloud run services update regina-valentina --project=academia-robles-cloudrun --region=us-central1 --concurrency=10`. **`deploy-backend.yml` no pasa `--concurrency`**, y `gcloud run deploy` hereda lo que no se le indica (igual que `maxScale 5` y los secretos montados, que sobrevivieron a todos los despliegues del CI), así que el valor persiste sin tocar el workflow ni el Dockerfile; tras el primer despliegue del CI conviene confirmarlo con `gcloud run services describe`. Si algún día se quiere que el repositorio lo imponga, basta añadir `--concurrency=10` a los `flags` del workflow.
- **`grpcio` fijado en `1.78.0`:** la versión `1.78.1` fue **retirada de PyPI (yanked)** porque se queda colgada (no da error) al usar credenciales por defecto dentro de Cloud Run/Functions (grpc/grpc#41725). **No subirla sin probar** una llamada real a Firestore desde Cloud Run.
- Dependencias de Firestore, Storage y sesión: `firebase-admin 7.7.0`, `google-cloud-firestore 2.27.0`, `google-cloud-storage 3.4.1`, `PyJWT 2.15.1`, `CacheControl 0.15.0`. Para Gemini, `google-genai 1.75.0`: reemplaza a `google-generativeai` y a `google-ai-generativelanguage` (y a `tqdm`, que era dependencia suya), que se retiraron de `requirements.txt`; con las demás versiones fijadas `pip check` no encuentra requisitos rotos. La pila de SQLAlchemy ya no está.

### 7.4 Ventana de despliegue (frontend y backend salen por separado)

Frontend y backend se despliegan en workflows distintos y pueden tardar minutos de diferencia. El frontend nuevo todavía manda `user_id` en algunos cuerpos para seguir funcionando contra el backend anterior; el backend nuevo exige el ID token y por eso un `index.html` viejo que siguiera en caché del navegador recibe `401` hasta que se recarga la página (el cliente nuevo ya cierra sesión y vuelve a la compuerta cuando eso pasa).

**Orden al cambiar el CRUD de la Red de Rescate:** primero el backend, luego el frontend y por último las reglas (`firebase deploy --only firestore,storage --project regina-valentina-app`). Si el frontend nuevo saliera antes que el backend, publicar respondería 404 ("No pude…"); y las reglas nuevas ya no dejan escribir desde un navegador, de modo que un `rescate.html` viejo en caché dejaría de poder publicar hasta recargarse.

### 7.5 Cuenta de servicio dedicada: `regina-valentina-sa`

El servicio `regina-valentina` ya no corre con `robles-gateway-sa` (una cuenta de uso general que lee todos los secretos del proyecto) sino con una **cuenta propia con permisos mínimos**:

`regina-valentina-sa@academia-robles-cloudrun.iam.gserviceaccount.com`

| Dónde | Rol | Alcance | Para qué |
|-------|-----|---------|----------|
| `academia-robles-cloudrun` · Secret Manager | `roles/secretmanager.secretAccessor` | **Solo 6 secretos** (por secreto, no por proyecto): `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `MERCADOPAGO_ACCESS_TOKEN`, `GOOGLE_TTS_API_KEY` (entra como `TTS_API_KEY`), `JWT_SECRET` (entra como `SECRET_KEY`) y, desde el 2026-12-09, `MP_WEBHOOK_SECRET` (entra como `MERCADOPAGO_WEBHOOK_SECRET`) | Cloud Run los inyecta como variables de entorno al arrancar |
| `regina-valentina-app` · proyecto | `roles/datastore.user` | Proyecto | Leer y escribir Firestore (`usuarios`, `cupones`, `articulos_blog`, `buzon`, `pagos_mp`, `red_rescate`) |
| `regina-valentina-app` · proyecto | `roles/firebaseauth.viewer` | Proyecto | Solo lectura de Auth. Hoy el código no lo usa (`verify_id_token` valida con los certificados públicos de Google y no necesita ningún permiso); queda disponible por si se activa `check_revoked` |
| `regina-valentina-app` · bucket `regina-valentina-app.firebasestorage.app` | `roles/storage.objectAdmin` **con condición IAM** | Solo objetos bajo `red_rescate/` (`resource.name.startsWith("projects/_/buckets/regina-valentina-app.firebasestorage.app/objects/red_rescate/")`; el bucket usa acceso uniforme) | Subir, reemplazar y borrar las fotos de la Red |

No tiene ningún rol a nivel de proyecto en `academia-robles-cloudrun`. La cuenta de CI/CD (`github-deploy-regina`) ya tenía `roles/iam.serviceAccountUser` en ese proyecto, que es lo que le permite desplegar el servicio "como" esta cuenta.

**Cómo se mantiene.** `deploy-backend.yml` pasa `flags: '--service-account=regina-valentina-sa@… --min-instances=0'` a `deploy-cloudrun`, de modo que **cada despliegue conserva la cuenta dedicada y el escalado a cero**. Si hay que volver atrás: `gcloud run services update regina-valentina --service-account=robles-gateway-sa@academia-robles-cloudrun.iam.gserviceaccount.com --project=academia-robles-cloudrun --region=us-central1` (esa cuenta conserva sus roles en `academia-robles-cloudrun`, pero **desde el 2026-12-09 ya no tiene `roles/datastore.user` en `regina-valentina-app`**: habría que devolvérselo con el comando del párrafo siguiente, o el servicio perdería Firestore).

**Cómo se creó** (todo con `--project` explícito): `gcloud iam service-accounts create regina-valentina-sa --project=academia-robles-cloudrun`; un `gcloud secrets add-iam-policy-binding <secreto> --project=academia-robles-cloudrun --member=serviceAccount:… --role=roles/secretmanager.secretAccessor` por cada secreto; `gcloud projects add-iam-policy-binding regina-valentina-app --project=regina-valentina-app --member=serviceAccount:… --role=roles/datastore.user --condition=None` (y lo mismo con `roles/firebaseauth.viewer`); y `gcloud storage buckets add-iam-policy-binding gs://regina-valentina-app.firebasestorage.app --project=regina-valentina-app --member=serviceAccount:… --role=roles/storage.objectAdmin --condition='title=solo_red_rescate,…'`. Después de conceder, se leyó cada política de vuelta y se confirmó que ningún otro secreto la incluye.

**La cuenta anterior, `robles-gateway-sa` (2026-12-09).** Se le **retiró `roles/datastore.user` en `regina-valentina-app`**: era un residuo (una persona se lo añadió el 2026-12-07, el día del traslado a Firestore, cuando Regina todavía corría con esa cuenta), el servicio `regina-valentina` usa `regina-valentina-sa` y ningún servicio de `academia-robles-cloudrun` (`robles-gateway`, `robles-mentoria`, `robles-auth`, `robles-gamification`) menciona ese proyecto en su configuración. Tras retirarlo se comprobó que Regina y la Red de Rescate siguen funcionando (el backend lee Firestore con `regina-valentina-sa`, el feed carga en Chrome real y el log no muestra errores de permisos). Reversa, si apareciera algún uso: `gcloud projects add-iam-policy-binding regina-valentina-app --member=serviceAccount:robles-gateway-sa@academia-robles-cloudrun.iam.gserviceaccount.com --role=roles/datastore.user --condition=None`. Sigue conservando `roles/secretmanager.secretAccessor` + `roles/storage.objectViewer` a nivel de proyecto en `academia-robles-cloudrun` (los usa el servicio `robles-gateway`): eso **no se tocó**. Como no hay registros de auditoría de acceso a datos, que nada más usara ese rol se dedujo de la configuración y de los permisos, no se pudo demostrar al 100 %.

### 7.6 Pruebas y verificación antes de publicar (`tests/`)

Todo el proyecto se verifica con **un solo comando** desde la raíz del repositorio (detalle y requisitos en `tests/README.md`):

```bash
python tests/run_all.py            # compilación estricta + Python 3.11 de la imagen + sintaxis JS + batería del backend + reglas  (~11 min)
python tests/run_all.py --rapido   # solo compilación y sintaxis JS, sin red ni Google Cloud               (segundos)
python tests/run_all.py --e2e      # lo anterior + Chrome real, escritorio y móvil                           (~+8 min)
python tests/run_all.py --prod     # lo anterior + medición en Chrome y humo contra PRODUCCIÓN (solo después de desplegar)
```

| Pieza | Qué prueba |
|-------|------------|
| `python -W error -m py_compile backend/app.py` | Que `app.py` compila sin una sola advertencia |
| `tests/check_python_imagen.py` | Que `app.py` no use sintaxis que Python 3.12 (el del equipo) acepta y 3.11 (el de la imagen, `FROM python:3.11-slim`) rechaza: barras invertidas, comillas repetidas o comentarios dentro de las llaves de una f-string |
| `tests/check_js.js` | Sintaxis del JavaScript en línea de `index.html` y `rescate.html` |
| `tests/run_backend_tests.py` | **683 verificaciones** del backend real contra Firestore real en colecciones aisladas `zz_test_*` y usuarios de Auth desechables `@example.com` con ID tokens reales; Claude, Gemini, Mercado Pago y TTS son dobles de prueba (no gasta consultas de pago). Cubre sesión, chat y cuotas, pagos y webhook (firma, idempotencia, 5xx), moderación multimodal, fotos, CRUD, denuncias, bloqueos, límite de frecuencia y que no haya bucles ni reintentos ocultos |
| `tests/test_rules.py` | `firestore.rules` y `storage.rules` (102 casos, entre ellos los de la cota de paginación de las listas) con la API de evaluación de reglas: solo evalúa, no lee ni escribe datos |
| `tests/e2e/run_rescate.js` | La Red de Rescate en **Chrome real**, escritorio y móvil, contra el backend de este repositorio (294 verificaciones, entre ellas la limpieza de lo que creó): aligerado de fotos, etapas de progreso, reportar, panel de auditoría, bloqueo de autores, edición y borrado, accesibilidad y desbordes |
| `tests/e2e/run_prod_ui.js` | Producción, **la experiencia de la persona**: en Chrome real contra el sitio publicado, publica un reporte con una foto del tamaño de la original (~30 KB) y mide desde el clic hasta ver el reporte publicado, con el servidor dormido (córrelo primero, tras ≥ 15 min sin tráfico) y con el servidor despierto, junto con las etapas que mostró la barra |
| `tests/e2e/run_prod_smoke.js` | Producción tras un despliegue: `/precalentar`, CORS, sesión, chat con Gemini y Claude, **voz premium**, pagos, límite de frecuencia, **foto real moderada por Gemini de verdad**, denuncias, bloqueos y la comparación de tiempos foto original contra aligerada |

Todas las pruebas se limitan a `regina-valentina-app` (y a la URL pública del servicio), **borran lo que crean y verifican la limpieza** (un fallo al limpiar cuenta como falla, no como aviso) y comprueban que los reportes reales (p. ej. «Miaurranito») conserven el mismo `updateTime`. Sus credenciales de `gcloud` **se renuevan solas** durante la corrida: un token dura 1 h y puede estar casi vencido al arrancar; con un token fijo, una corrida larga recibía 401 a la mitad y dejaba reportes de prueba en el feed público (2026-12-08). Ojo: el E2E crea sus reportes en `red_rescate`, la colección del feed público, y los borra al terminar. No leen `backend/.env` ni imprimen tokens: las credenciales salen de `gcloud auth print-access-token`.

---

## 8. Modelo de Datos (Cloud Firestore)

Los documentos no tienen esquema fijo; el backend rellena los valores por defecto al leerlos (`Usuario.DEFECTOS`). Las fechas son `Timestamp` de Firestore y se entregan al frontend en ISO 8601 terminado en `Z`.

### 8.1 `usuarios/{uid}`

| Campo | Tipo | Descripción |
|-------|------|-------------|
| *(id del documento)* | string | UID de Firebase |
| `email` | string \| null | Correo (verificado en el token) |
| `nombre` | string \| null | Nombre para mostrar (una línea, hasta 50 caracteres) |
| `pais` | string | Reservado: hoy no se detecta, queda en `'Desconocido'` |
| `message_count` | int | Mensajes de prueba consumidos (se reinicia al activar VIP) |
| `is_premium` | bool | Estado VIP activo |
| `premium_until` | Timestamp \| null | Vencimiento del VIP |
| `is_admin` | bool | Administrador (el Director lo es siempre por su correo verificado) |
| `is_banned` | bool | Usuario vetado |
| `pago_real` | bool | VIP proveniente de un pago (vs regalo/cupón); alimenta el MRR del panel |
| `chat_history` | array | `[{rol, texto}]`, ventana de los últimos 14 mensajes, 1 200 caracteres por turno |
| `session_summary` | string \| null | Memoria de la sesión anterior (generada por Gemini, ≤ 800 caracteres) |
| `pts_lider` · `pts_zen` · `pts_autocontrol` · `pts_atleta` · `pts_socio` | int | Puntos de cada habilidad |
| `racha_fecha` | string \| null | Última fecha `YYYY-MM-DD` (hora del centro de México) en que se abonó el bono de racha |
| `last_message` | Timestamp \| null | Último mensaje enviado |
| `creado` | Timestamp \| null | Alta de la cuenta |

Reglas de manejo: las **altas** usan `create()` (no pisan una cuenta existente); los **guardados** son `update()` parciales (solo viajan los campos que cambiaron) y los contadores se suman con `Increment` del servidor, así dos peticiones simultáneas no se pisan. Las lecturas del panel y del CSV piden solo los campos necesarios (no bajan el historial de chat).

### 8.2 `cupones/{CODIGO}`

| Campo | Tipo | Descripción |
|-------|------|-------------|
| *(id del documento)* | string | El código en mayúsculas (hasta 50 caracteres, sin `/`) |
| `codigo` | string | Copia del código |
| `dias_regalo` | int | Días de VIP que otorga |
| `usos_restantes` | int | Se decrementa en cada canje |
| `activo` | bool | Se apaga al agotarse, vencer o a mano |
| `tipo` | string | `'estandar'` o `'gran_premio'` |
| `owner_user_id` | string \| null | uid dueño (solo cupón Maestro) |
| `expires_at` | Timestamp \| null | Expiración automática |
| `creado` | Timestamp | Fecha de creación |

### 8.3 Colecciones auxiliares (backend)

- **`buzon/{id}`**: sugerencias/quejas. Campos: `user_id` (uid o `"Anonimo"`), `mensaje` (≤ 2 000 caracteres), `fecha`.
- **`articulos_blog/{slug}`**: artículos. Campos: `titulo`, `contenido` (HTML), `fecha`, `slug`. El slug (`titulo-con-guiones-NNNN`) es el id del documento.

### 8.4 `red_rescate/{id}` (la escribe el backend; el navegador solo la lee)

El id del documento es la **clave** que genera el navegador al publicar (`r` + 24 caracteres hexadecimales; el servidor acepta `[A-Za-z0-9_-]{16,64}`): un reintento con los mismos datos no duplica el reporte. Los reportes anteriores (creados con el SDK del navegador, como "Miaurranito") tienen ids automáticos de Firestore y se manejan exactamente igual.

Los 17 campos: `id`, `nombre_mascota` (≤ 60), `especie` (`perro`, `gato`, `ave`, `conejo`, `otro`), `estado` (`perdido`, `encontrado`), `zona` (una de las 16 alcaldías), `descripcion` (≤ 600), `contacto` (≤ 120), `foto_url` (URL pública de Storage o `null`), `publicado_por_uid`, `publicado_por_nombre` (nombre de la cuenta; "Rescatista" si no tiene), `fecha` (hora del servidor), `fecha_iso` (ISO 8601 con milisegundos y `Z`), `activo`, `estado_moderacion` (`publicado` | `cuarentena`), `motivo_ia`, `aprobado`, `moderado` (`false` si la IA no pudo revisar el texto).

Los añade el servidor después: `editado_en` y `editado_por` (`autor` | `administrador`) en cada edición; **al entrar en cuarentena**, `origen_cuarentena` (`ia` | `denuncias` | `autor_bloqueado`) y `cuarentena_en` (y, si es por denuncias, `denuncias_total`, `denuncias_motivos` y `resumen_denuncias`; si es por la IA, la explicación va en `motivo_ia`); **al aprobarlo un administrador**, `aprobado_por` (`administrador`, sin correo ni uid: el documento es público), `aprobado_en`, `revisado_por_admin` y `revisado_en`, y se borran los campos de cuarentena. Las fotos viven en Storage como `red_rescate/<id>-<sufijo aleatorio>.<jpg|png|webp|gif>`, con caché inmutable de 1 año.

### 8.5 `pagos_mp/{payment_id}` (la escribe el backend)

Pagos de Mercado Pago ya procesados (idempotencia del webhook, §9): el id del documento es el `payment_id`. Campos: `payment_id`, `usuario` (uid del comprador), `monto`, `procesado` (hora del servidor), `vence` (cuándo termina el VIP que activó) y `pago_real` (`true`: el VIP viene de un pago confirmado por la API de Mercado Pago). Se crea **dentro de la misma transacción** que activa el VIP y que marca `pago_real` en `usuarios/{uid}`; si el documento ya existe, la notificación es una repetición y no vuelve a activar nada.

### 8.6 `suscriptores_blog/{id}` (lo escribe el navegador)

`email`, `timestamp` (hora del servidor) y, opcionalmente, `fuente`.

---

## 9. Sistema de Pagos (MercadoPago)

### 9.1 Flujo de Checkout

```
Frontend → POST /payment_links         Authorization: Bearer <ID token>
  │          (también llegan los mismos links dentro de la respuesta `quota_exceeded` de /chat)
  │
  Backend → MercadoPago SDK → preference.create (dos veces: Pase 24h y Mes VIP)
  │    items: [{ title, quantity:1, unit_price: 39.0 | 99.0, currency_id:'MXN' }]
  │    external_reference: <uid de Firebase>
  │    back_urls.success: https://reginavalentina.com?status=approved   · auto_return: approved
  │    notification_url: <URL de Cloud Run>/webhook
  │
  └─ Devuelve { payment_link_day, payment_link_month }  (init_point de cada preferencia)

Usuario completa el pago en MercadoPago
  │
  MercadoPago → POST /webhook { data: { id: payment_id } }   (o ?data.id= / ?id=)
  │
  Backend (sin sesión de Firebase: lo llaman los servidores de MP):
    0. Si existe MERCADOPAGO_WEBHOOK_SECRET: se valida x-signature (§9.2); una firma presente pero incorrecta → 401
    1. SDK.payment().get(payment_id)           ← la autenticidad se comprueba con la API de MP
    2. Si status == "approved" (con id numérico y external_reference = un uid válido), UNA transacción de Firestore:
         · si pagos_mp/{payment_id} ya existe        → DUPLICADO: no toca nada
         · si usuarios/{external_reference} no existe → no registra el pago (un reintento posterior aún puede activarlo)
         · si no: crea pagos_mp/{payment_id} y activa el VIP:
             is_premium = True · message_count = 0 · pago_real = True (también en pagos_mp)
             premium_until = ahora + 24 h (monto 39) | 30 días (monto 99) | 1 día (otro monto)
    3. Responde 200 { status: 'recibido' } (con `duplicado: true` si era una repetición). Si algo inesperado falla
       (una excepción: Firestore, un error de red con la API de MP) responde 500 { status: 'error' } para que MP REINTENTE:
       es seguro porque el registro es idempotente. Si la API de MP RESPONDE con un 5xx, 408 o 429 al consultar el pago
       (fallo pasajero de sus servidores o límite de uso) se responde 503 { status: 'reintentar' } y MP reintenta la
       notificación; con cualquier otro estado distinto de 200 (404 si el id no existe, 401…) solo se deja una
       advertencia en el log y se responde 200, porque reintentar no lo arregla

Usuario vuelve a reginavalentina.com?status=approved
  └─ el frontend manda "__PAGO_CONFIRMADO__" a /chat (solo confirma la compra al usuario; `pago_real` ya lo marcó el webhook)
```

**Idempotencia.** Mercado Pago suele avisar el mismo pago dos o tres veces casi al mismo tiempo (y reintenta si no recibe 200). La transacción (hasta 10 intentos) garantiza que solo una notificación activa el VIP: reenviar el id de un pago ya procesado ya no prolonga el plazo.

**Sin auto-renovación**: MercadoPago no gestiona suscripciones recurrentes en este setup. El usuario debe re-comprar al expirar.

Detalle: `pago_real` lo marca el **webhook**, solo después de que la API de Mercado Pago confirme el pago, y es lo que usa el panel para contar pagos reales y el MRR; un cupón o un regalo del administrador **no** lo marca. El mensaje `__PAGO_CONFIRMADO__` del navegador ya no puede declarar un pago.

### 9.2 Firma del webhook (`x-signature`)

Mercado Pago firma cada notificación con la «clave secreta» de la aplicación. El webhook la valida **solo si existe `MERCADOPAGO_WEBHOOK_SECRET`** (sin ella funciona como siempre, así que cargar la clave es un paso aparte y no rompe nada). La cabecera trae `ts=<segundos>,v1=<hex>` y la firma es **HMAC-SHA256** de `id:<data.id>;request-id:<x-request-id>;ts:<ts>;` (los pares que faltan se omiten), el mismo algoritmo del SDK oficial. Resultado: firma válida → se procesa; **inválida → 401** `firma_invalida`; **ausente** (las IPN antiguas no la traen) → se acepta y se deja una advertencia en el log, salvo con `MERCADOPAGO_WEBHOOK_ESTRICTO=1`, que también la rechaza con 401. Aun sin firma el pago no se puede falsificar: su estado y su usuario salen siempre de la consulta a la API de Mercado Pago, nunca del cuerpo del aviso.

**Cómo se cargó (la clave solo la puede copiar el Director desde el panel de Mercado Pago; Claude nunca la imprime):**

```bash
# 1) La clave vive en Secret Manager como `MP_WEBHOOK_SECRET` (la guardó el Director el 2026-11-22). Para una alta desde cero o una rotación
#    (`gcloud secrets versions add MP_WEBHOOK_SECRET --data-file=- ...`): guárdala SIN BOM ni salto de línea desde Git Bash (en PowerShell 5
#    las tuberías agregan BOM/UTF-16, así quedó el secreto de la voz); el código también limpia BOM y espacios
printf %s "<clave secreta>" | gcloud secrets create MP_WEBHOOK_SECRET --data-file=- --project=academia-robles-cloudrun
# 2) Darle acceso SOLO a ese secreto a la cuenta de servicio dedicada (no a nivel de proyecto)
gcloud secrets add-iam-policy-binding MP_WEBHOOK_SECRET --project=academia-robles-cloudrun \
  --member=serviceAccount:regina-valentina-sa@academia-robles-cloudrun.iam.gserviceaccount.com --role=roles/secretmanager.secretAccessor
# 3) Montarla con el nombre que espera el código (el del secreto y el de la variable no coinciden; los despliegues del CI conservan los secretos del servicio)
gcloud run services update regina-valentina --project=academia-robles-cloudrun --region=us-central1 \
  --update-secrets=MERCADOPAGO_WEBHOOK_SECRET=MP_WEBHOOK_SECRET:latest
```

**Estado al 2026-12-09: la firma se valida en producción.** Ese día se conectó `MP_WEBHOOK_SECRET` con los pasos 2 y 3 (la revisión `regina-valentina-00034-nxg` lo monta junto con la concurrencia 10). Antes se leyó **una sola vez, en memoria y sin imprimirla**, solo para comprobar su formato: la versión más reciente (`latest`; el secreto tiene dos habilitadas) no trae BOM (ni UTF-8 ni UTF-16), ni bytes nulos, ni espacios ni saltos de línea al principio o al final, y la limpieza del código no le quita nada. Comprobado en producción: una notificación con firma **incorrecta** respondió **401** `firma_invalida`, una **sin firma** respondió **200** (el modo estricto no está activo) y `MERCADOPAGO_WEBHOOK_ESTRICTO` no está definido.

**Qué falta (solo el Director):** pulsar «Simular notificación» en Mercado Pago Developers → Webhooks. Con la clave correcta, el aviso debe responder 200 y dejar en el log `Mercado Pago respondió status=404 al consultar el pago …` (el pago de prueba no existe: es lo esperado). Si el log dice `Notificación rechazada: firma invalida`, la clave guardada no es la del panel. **Hasta que se haga esa prueba, un aviso REAL firmado con otra clave se rechazaría con 401** (Mercado Pago lo reintenta, pero el pago no se confirmaría por el webhook). Para leer el log y, si hace falta, revertir:

```bash
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="regina-valentina" AND (httpRequest.requestUrl:"/webhook" OR textPayload:"[WEBHOOK")' --project=academia-robles-cloudrun --freshness=10m --limit=15 --format="value(timestamp,httpRequest.status,textPayload)"
# Reversa (vuelve a aceptar los avisos sin validar la firma; sale una revisión nueva en unos segundos):
gcloud run services update regina-valentina --project=academia-robles-cloudrun --region=us-central1 --remove-secrets=MERCADOPAGO_WEBHOOK_SECRET
```

No actives `MERCADOPAGO_WEBHOOK_ESTRICTO` hasta confirmar que todos los avisos llegan firmados.

---

## 10. Panel de Administración (Centro de Mando)

### 10.1 Acceso

El botón "Centro de Mando" (`#btn-centro-mando`, visible solo para administradores) llama a `abrirCentroDeMando()`, que abre una ventana y envía un **formulario POST** a `/panel-robles` con el **ID token** de la sesión en el campo `id_token` (en el cuerpo, **nunca en la URL**: no queda en historiales, referers ni logs).

El backend valida el token con `verify_id_token` y exige que la cuenta sea administrador:
- **Director**: siempre, por su correo **verificado** (`direccion@roblesbienestar.com`).
- **Otros administradores**: solo si `usuarios/{uid}.is_admin == true`. No hay un endpoint para nombrarlos; se marca ese campo a mano en la consola de Firestore.

Un `GET /panel-robles` (o cualquier acceso sin token válido de administrador) responde **403/401 "Denegado"**. El antiguo modo `?admin_id=<uid>` **ya no existe**.

La página del panel incluye el token y datos de usuarios, así que se sirve con `Cache-Control: no-store` y `Referrer-Policy: no-referrer`. Las acciones del panel llaman a `/admin/*` con ese mismo token como `Authorization: Bearer`; como el ID token dura 1 hora, al vencer el panel avisa que hay que cerrarlo y volverlo a abrir desde el menú.

### 10.2 Capacidades

| Función | Endpoint | Descripción |
|---------|----------|-------------|
| Dashboard BI | `POST /panel-robles` | MRR (pagos reales × $99), embudo de conversión, top regiones, buzón, lista de usuarios, cupones y artículos |
| Crear código promo | `POST /admin/crear_codigo` | Crea un cupón estándar (`codigo`, `dias`, `usos`); si ya existe → error |
| Otorgar VIP | `POST /admin/hacer_premium` | `target_user_id` (uid) y `dias`; marca `pago_real = False` |
| Banear/desbanear | `POST /admin/banear` / `desbanear` | Suspende o reactiva una cuenta (no puedes vetarte a ti mismo) |
| Purgar fantasmas | `POST /admin/purgar_fantasmas` | Borra cuentas con 0 mensajes y sin correo (en lotes de 400) |
| Generar artículo | `POST /admin/generar_articulo` | Gemini escribe un post sobre el `tema` dado |
| Autopiloto blog | `POST /admin/autopiloto_blog` | Artículo de tendencias; clave `AUTOPILOTO_KEY` **o** sesión de administrador |
| Borrar artículo | `POST /admin/borrar_articulo` | Elimina el post (`post_id` = slug) |
| Exportar CSV | `GET /admin/exportar_csv` | Descarga la base de usuarios (con Bearer) |
| Ver cuarentena | *(lectura directa de Firestore y `POST /rescate/reportes/<id>/aprobar`, desde `rescate.html`)* | Moderación de la Red de Rescate (§6.6) |

---

## 11. Accesibilidad

El frontend implementa 4 modos de accesibilidad persistidos en `localStorage`:

| Modo | Activación CSS | Efecto |
|------|---------------|--------|
| Dyslexia Mode | `body.dyslexia-mode` | Fuente OpenDyslexic, espaciado aumentado |
| Large Text | `body.large-text-mode` | 1.45rem mensajes, 1.35rem input |
| High Contrast | `body.high-contrast-mode` | Fondo negro, texto blanco, bordes amarillo |
| LSM (Lengua de Señas Mexicana) | `body.lsm-mode` | Fuente Gallaudet, 2.2rem |

Cada toggle persiste su estado entre sesiones. Los modos son acumulables (ej. Dyslexia + High Contrast).

---

## 12. Consideraciones de Seguridad

### 12.1 Fortalezas

- **WIF en CI/CD**: Cero claves estáticas de cuenta de servicio en el repo; el backend usa credenciales por defecto (ADC), sin llaves JSON.
- **Identidad verificada en el servidor**: la sesión sale de `verify_id_token`; el `user_id`, `email` o `admin_id` que mande el cliente en el cuerpo o la URL **no sirven** para identificarse.
- **Admin gate en el servidor**: `@requiere_admin` valida con el correo verificado del token (y `is_admin` en Firestore), nunca con el frontend. El token del Centro de Mando viaja en el cuerpo del POST, no en la URL.
- **Firestore cerrado por defecto**: las reglas niegan todo salvo `red_rescate` y `suscriptores_blog`, y el backend (Admin SDK) es el único que toca `usuarios`, `cupones`, `articulos_blog` y `buzon`.
- **Operaciones críticas en transacción**: canje de cupones, cupón Maestro y bono de racha no se duplican aunque lleguen peticiones simultáneas; los contadores usan `Increment`.
- **Cupón anti-fraude**: `/generar_cupon_maestro` valida puntos desde la base, no desde parámetros del request.
- **Pagos verificados**: el webhook consulta cada pago a la API de Mercado Pago con el token del servidor; no confía en el cuerpo recibido.
- **CORS whitelist**: Solo dominios conocidos pueden llamar al backend desde un navegador.
- **Sin cookies de sesión**: la autenticación va en la cabecera `Authorization`, por lo que el CSRF clásico no aplica.
- **La Red de Rescate se escribe solo desde el servidor**: publicar exige Google, la moderación con Claude la decide el backend (no el navegador), el autor sale del token, la hora la pone el servidor y las fotos se validan por sus bytes y se guardan en una carpeta acotada. Editar y borrar solo puede el autor o un administrador, y las reglas de Firestore y Storage niegan toda escritura desde navegadores.
- **Mínimo privilegio en la nube**: el servicio corre con una cuenta propia que solo lee sus 6 secretos y solo toca Firestore, Auth (lectura) y la carpeta `red_rescate/` del bucket (§7.5).
- **Webhook idempotente y firmado**: cada pago aprobado se registra en una transacción; repetirlo no prolonga el VIP. Valida `x-signature` en cuanto se carga `MERCADOPAGO_WEBHOOK_SECRET` (§9.2), marca `pago_real` solo tras confirmar el pago con la API de Mercado Pago y responde 503 cuando MP falla para que reintente.
- **Fotos revisadas por IA antes de publicarse**: texto + foto en una sola llamada multimodal; una foto que no se pudo revisar jamás se publica (§6.3).
- **Moderación comunitaria con freno**: denuncias de cuentas de Google distintas (una por cuenta, en transacción), auto-cuarentena al llegar a 5, bloqueo de autores solo por la administración y sin recaída tras aprobar (§6.8).
- **Control de costo**: límite de frecuencia por usuario o IP, topes de tokens y de tiempo en toda llamada a una IA, ningún bucle ni reintento sin fin, presupuestos con alertas por correo y `min-instances=0` (§4.5).
- **`/moderate` e `/ilustrar` exigen sesión** (ID token verificado).

### 12.2 Deuda de Seguridad Conocida

**Cerrado en el cierre de pendientes y en la tercera ronda (ya no es deuda):** `/moderate` e `/ilustrar` exigen sesión; la moderación de la Red la decide el servidor (el navegador ya no escribe reportes); el webhook de Mercado Pago es idempotente, **valida su firma cuando la clave está cargada**, **marca `pago_real` él mismo** y **hace que MP reintente ante un 5xx**; el servicio corre con una cuenta de servicio dedicada; el SDK de Gemini está migrado a `google-genai`; las **fotos se moderan con IA**; hay **límite de frecuencia** y topes de tokens y de tiempo en todas las llamadas a IA; gunicorn atiende **8 peticiones a la vez** por instancia; y las pruebas viven en el repositorio. **Cerrado en la cuarta ronda (2026-12-08):** una edición ya no puede publicar una foto o un texto que la IA retuvo sin volver a revisarlo; una imagen **animada** (GIF, WEBP o APNG) ya no puede esconder cuadros que nadie revisó; el texto de un reporte ya no puede cerrar la etiqueta que lo encierra para la IA; el análisis interno de la IA (`motivo_ia`) ya no queda en un reporte publicado; y el límite de frecuencia ya no se vacía entero ni cuenta cada dirección IPv6 por separado. **Cerrado en la quinta ronda (2026-12-09):** el webhook ya **valida la firma** en producción (la clave está montada); la lectura de `red_rescate` ya no puede pedir la colección entera (cota de paginación `limit <= 150` en las reglas); la concurrencia de Cloud Run (10) quedó alineada con los 8 hilos de gunicorn; y `robles-gateway-sa` ya no tiene permisos sobre Firestore de `regina-valentina-app`.

- **Límite de frecuencia solo por instancia y en memoria**: frena bucles, scripts y cuentas abusivas, pero cada instancia (hasta 5) cuenta aparte y se reinicia con cada arranque en frío; un atacante con muchas cuentas y muchas IP no queda detenido. Faltan un almacén compartido o Cloud Armor, y evaluar Firebase App Check (§4.5).
- **La firma del webhook ya se valida, pero falta la prueba con el panel de Mercado Pago:** la clave está montada (§9.2), pero hasta que el Director pulse «Simular notificación» no se sabe que es la misma que usa Mercado Pago (si no lo fuera, los avisos reales firmados darían 401; la reversa es `--remove-secrets`). Con `MERCADOPAGO_WEBHOOK_ESTRICTO` apagado, un aviso **sin** firma (las IPN antiguas) se sigue aceptando; el pago igual se confirma contra la API de Mercado Pago, así que no se puede falsificar.
- **Reintentos del webhook:** MP reintenta un aviso cuando recibe 500 o 503; un 404 de la API de MP (id inexistente, como la notificación de prueba del panel) se da por entregado. Si MP deja de reintentar antes de que su API se recupere, un administrador puede activar el VIP a mano (`/admin/hacer_premium`).
- **`pago_real` es solo de métricas:** lo marca el webhook tras confirmar el pago; no concede ni quita VIP.
- **Las fotos dependen de la disponibilidad de Gemini:** si el servicio de IA falla, expira o sus filtros de seguridad bloquean la imagen, la foto no se publica (queda en cuarentena para que un administrador la apruebe a mano). Es la decisión segura —una imagen explícita visible no se deshace—, pero con Gemini caído todo reporte **con foto** necesita revisión manual.
- **Administradores de la Red en cuatro sitios** (§6.4): `ADMIN_EMAILS` y `esAdmin()` solo muestran/leen; la moderación real depende de `DIRECTOR_EMAIL`, `RESCATE_ADMINS` e `is_admin`. Si se agrega un administrador en un sitio y no en el otro, verá la cuarentena pero el servidor le negará aprobar.
- **Cuenta de servicio anterior**: `robles-gateway-sa` ya no tiene permisos en `regina-valentina-app` (se le retiró `roles/datastore.user` el 2026-12-09, §7.5). En `academia-robles-cloudrun` conserva sus roles **a propósito**: la usa el servicio Cloud Run `robles-gateway`, no hay registros de auditoría de acceso a datos para comprobar qué más la usa y el código de ese servicio no está en este repositorio. Retirarle esos roles exige que el Director confirme que ningún otro servicio los necesita.
- **Token no revocable al instante**: `verify_id_token` no consulta revocaciones (`check_revoked`); un token vencido o de una cuenta vetada solo se frena donde el código revisa `is_banned` (hoy `/chat` y `/reclamar_racha`). Una cuenta vetada todavía puede editar o borrar sus propios reportes de la Red hasta que venza el token (1 h).
- **Sin copias de seguridad configuradas** en Firestore (exportaciones programadas o recuperación a un punto en el tiempo). Las fotos borradas de Storage se conservan 7 días (política de eliminación temporal del bucket).
- **La cota de paginación acota el tamaño de cada consulta, no cuántas se hacen:** desde el 2026-12-09 `firestore.rules` exige `limit <= 150` al listar `red_rescate` (§6.4), así que ya no se puede volcar la colección entera de un tirón; pero un script todavía puede pedir 150 documentos muchas veces y gastar lecturas de Firestore. Hoy son muy pocos documentos y el feed pide 120. Para frenar eso falta App Check o un tope de cuota. Las reglas se despliegan a mano, no por el CI.
- **Brigadas contra un reporte legítimo:** denunciar es gratis y basta con 5 cuentas de Google distintas para que un reporte pase a cuarentena (§6.8). Las cuentas de Google no cuestan nada, así que un grupo decidido puede ocultar un reporte hasta que la administración lo revise; la defensa es ese panel (al aprobarlo, el reporte no recae) y el bloqueo de autores, no el umbral.
- **Una foto en cuarentena sigue en Storage:** `storage.rules` deja leer (`get`) cualquier foto de `red_rescate/` por su dirección exacta, y esa dirección lleva el id del reporte y 8 caracteres al azar: solo la conocen el autor y la administración, pero es una dirección no listada, no un permiso. Para una foto que la IA marcó como explícita, el borrado queda en manos de la administración (al borrar el reporte se borra la foto).
- **Tracebacks**: algunos endpoints (`/guardar_resumen`, `generar_articulo`, `autopiloto_blog`) devuelven `str(exception)` al frontend en caso de error — expone información de implementación. Las rutas de la Red de Rescate devuelven siempre un mensaje genérico en español (`error_interno`) y dejan el detalle solo en el log.

---

## 13. Glosario Rápido

| Término | Significado en este ecosistema |
|---------|-------------------------------|
| **UID** | Firebase User ID — id del documento `usuarios/{uid}` |
| **ID token** | Credencial JWT de Firebase (dura 1 h) que el navegador manda en `Authorization: Bearer`; el backend la valida con `verify_id_token` |
| **VIP** | Estado premium activo (`is_premium=True`) |
| **Logro** | Etiqueta `[LOGRO: X \| PUNTOS: N]` en respuesta LLM (máx. 5 puntos) |
| **Racha** | Días seguidos usando la app; al subir se reclama un bono real de +5 pts en `/reclamar_racha` |
| **Cupón Maestro** | Cupón de tipo `gran_premio`, 1 uso, 7 días, recompensa máxima |
| **Fantasma** | Usuario con 0 mensajes y sin email (purgar con seguridad) |
| **Bocina** | Botón de reproducción TTS en burbuja de chat |
| **Paywall voluntario** | Prompt de upgrade que aparece al agotar 3 mensajes free |
| **WIF** | Workload Identity Federation — autenticación GCP sin claves estáticas |
| **ADC** | Application Default Credentials — la cuenta de servicio del entorno, sin llaves |
| **COOP** | `Cross-Origin-Opener-Policy`; con `same-origin-allow-popups` la ventana de Google puede responder a la página |
| **Cuarentena** | Estado de reporte de rescate pendiente de revisión manual (solo lo ven administradores) |
| **Juramento de la Comunidad** | Compromiso que se acepta una vez por dispositivo justo antes de publicar un reporte |
| **Navegador integrado** | El navegador interno de WhatsApp, Facebook o Instagram, donde las ventanas emergentes de Google suelen bloquearse |
| **Clave del reporte** | Identificador al azar que genera el navegador al publicar; es el id del documento y vuelve idempotente el reintento |
| **Cuenta de servicio dedicada** | `regina-valentina-sa`: la identidad con la que corre Cloud Run, con solo los permisos que necesita (§7.5) |
| **Idempotencia (webhook)** | Procesar dos veces la misma notificación de pago deja el mismo resultado que procesarla una vez |
| **Aligerar (foto)** | Reducir la foto en el navegador antes de subirla (lado mayor ≤ 1200 px, JPEG 0.86) |
| **Foto fija / animada** | Una imagen de un solo cuadro (JPG, PNG, WEBP o GIF sin animación) es la única que la Red acepta: la IA solo mira el primer cuadro, así que una GIF/WEBP/APNG animada podría esconder cuadros sin revisar. El navegador convierte los GIF en foto fija; el servidor rechaza lo animado con 415 `foto_animada` |
| **ClienteClaude** | Cliente HTTPS mínimo de la API de mensajes de Anthropic que usa el backend en lugar de su SDK (importarlo costaba ~37 s en un arranque en frío) |
| **Precalentar** | `GET /precalentar`: despierta la instancia de Cloud Run mientras la persona escribe, para que su arranque en frío no ocurra al guardar |
| **Moderación multimodal** | Una sola llamada a Gemini Flash que evalúa a la vez el texto y la foto de un reporte |
| **Denuncia / Auto-cuarentena** | Un reporte de la comunidad sobre un reporte ajeno; al juntar 5 cuentas distintas, el reporte denunciado se oculta solo hasta que la administración lo revise |
| **Autor bloqueado** | Cuenta (por uid) que la administración dejó sin poder publicar, editar ni reportar en la Red de Rescate |
| **Origen de la cuarentena** | Por qué un reporte está oculto: `ia`, `denuncias` o `autor_bloqueado` |
| **FinOps** | Control del gasto en la nube y en las IA: límites de frecuencia, topes de tokens y de tiempo, presupuestos con alertas |

---

## 14. Roadmap Técnico Recomendado

*(Cerrados: moderación y escritura de reportes en el servidor, sesión obligatoria en `/moderate` e `/ilustrar`, idempotencia del webhook, cuenta de servicio dedicada, migración a `google-genai`, hilos en gunicorn, moderación de fotos con IA, límite de frecuencia básico, `pago_real` en el webhook, reintentos de MP ante un 5xx, la suite de pruebas en el repositorio y, el 2026-12-09, la clave del webhook montada, la concurrencia de Cloud Run en 10, la cota de paginación del feed y el retiro del rol residual de `robles-gateway-sa` en `regina-valentina-app`.)*

1. **Probar la firma del webhook con «Simular notificación»** (Mercado Pago Developers → Webhooks; log y reversa en §9.2) y, cuando todos los avisos lleguen firmados, activar `MERCADOPAGO_WEBHOOK_ESTRICTO=1`. Solo el Director puede hacerlo desde su panel de Mercado Pago (la clave ya está cargada).
2. **Rate limiting compartido**: el límite actual es por instancia y en memoria; para algo más firme, almacén compartido o Cloud Armor, y evaluar Firebase App Check (la cota `limit <= 150` de las reglas acota el tamaño de cada lectura, no cuántas se hacen, §12.2).
3. **Retirar los roles que le quedan a la cuenta anterior** (`robles-gateway-sa`, en `academia-robles-cloudrun`) solo cuando el Director confirme que el servicio `robles-gateway` y cualquier otro ya no los necesitan; evaluar `check_revoked` en `verify_id_token` (ya tiene `firebaseauth.viewer`).
4. **Administradores de la Red en un solo sitio**: hoy hay que mantener sincronizados `ADMIN_EMAILS`, `esAdmin()`, `DIRECTOR_EMAIL`, `RESCATE_ADMINS` e `is_admin` (§6.4); `RESCATE_ADMINS` sigue sin definirse en producción.
5. **Despliegue de reglas e índices en el CI**: un job con alcance acotado (`--only firestore,storage`) para que `firestore.rules`, `firestore.indexes.json` y `storage.rules` no dependan de un paso manual (hay que darle a la cuenta de CI un rol de reglas de Firebase). Opcional: ejecutar `python tests/run_all.py --rapido` y la batería del backend en el CI antes de desplegar.
6. **Blueprints Flask**: `app.py` ya tiene casi 3 000 líneas; dividirlo en módulos: `auth.py`, `chat.py`, `admin.py`, `blog.py`, `pagos.py`, `rescate.py`.
7. **Copias de seguridad**: exportaciones programadas de Firestore o recuperación a un punto en el tiempo.
8. **Error handling centralizado**: Blueprint de errores Flask que devuelva JSON estructurado sin tracebacks.
9. **Logging estructurado**: Reemplazar `print()` con `logging` de Python + Cloud Logging sink.
10. **PWA offline**: Implementar Service Worker con cache strategy para `index.html` y assets estáticos.

*(Los puntos de V1266 "migrar a PostgreSQL" y "Alembic" quedaron superados al adoptar Firestore.)*

---

## 15. Reglas de Operación (para quien herede el proyecto)

1. **Perímetro de GCP:** usa siempre `--project=academia-robles-cloudrun` (Cloud Run, Secret Manager) o `--project=regina-valentina-app` (Hosting, Firestore, Auth, Storage). No consultes ni modifiques ningún otro proyecto.
2. **Cold start:** conserva `min-instances = 0`. No agregues instancias mínimas, tareas de fondo ni bucles en segundo plano.
3. **Preservar siempre:** Mercado Pago (incluida la limpieza del BOM `.replace('\ufeff', '').strip()` del token; la llave de TTS lleva la misma limpieza), la voz premium TTS, el análisis de fotos con Gemini y Claude Sonnet 4.6, la Red de Rescate gratuita y lo ya guardado en `red_rescate` y Firebase Storage.
4. **Secretos:** nunca leas ni subas `backend/.env`. Las llaves viven en Secret Manager; Firestore no necesita llave.
5. **Reglas, índices y Storage** no salen con `git push`: despliégalos con `firebase deploy --only firestore,storage --project regina-valentina-app`. Orden al cambiar el CRUD de la Red: primero el backend, luego el frontend y por último las reglas (§7.4).
6. **`grpcio` está fijado en `1.78.0`** (la `1.78.1` fue retirada). Verifica contra Cloud Run real antes de subirlo.
7. **Lista de administración** en cuatro sitios (§6.4): `ADMIN_EMAILS` (rescate.html), `esAdmin()` (firestore.rules) y, en el backend, `DIRECTOR_EMAIL` + `RESCATE_ADMINS` + `is_admin`. Mantenlos sincronizados.
8. **Cuenta de servicio:** el servicio corre con `regina-valentina-sa`. Un despliegue manual debe pasar `--service-account=regina-valentina-sa@academia-robles-cloudrun.iam.gserviceaccount.com` y no cambiar `--min-instances`; y un recurso nuevo que necesite el backend exige concederle el rol a esa cuenta (§7.5).
9. **Secretos con BOM:** `GOOGLE_TTS_API_KEY` ya tiene una versión limpia (la 4; la 3, con BOM, está deshabilitada); si guardas un secreto desde Windows, revisa que no empiece con BOM (bytes EF BB BF) antes de confiar en él. La limpieza en el código se queda.
10. **Antes de publicar un cambio:** corre `python tests/run_all.py` (y `--e2e` si tocaste `rescate.html`); después de que los dos workflows terminen en verde, `node tests/e2e/run_prod_ui.js` (con el servicio dormido: mide el arranque en frío) y luego `node tests/e2e/run_prod_smoke.js` (§7.6). Los reportes reales (p. ej. «Miaurranito») no se tocan ni en pruebas.
11. **FinOps:** no quites el límite de frecuencia, los topes de tokens ni los tiempos de espera de las llamadas a IA (§4.5); toda llamada nueva a un modelo debe nacer con su `max_tokens` y su `timeout`. Sin bucles ni tareas en segundo plano. Vigila también la consola de Anthropic: su factura no pasa por Google Cloud.
12. **Fotos de la Red:** conserva el aligerado en el navegador, `/precalentar` y la caché inmutable (§6.9); una foto que la IA no pudo revisar nunca se publica, y una imagen **animada** (GIF, WEBP, APNG) nunca se acepta: Gemini solo mira su primer cuadro, así que el navegador convierte los GIF en foto fija y el servidor rechaza el resto (§6.3).
13. **No reinstales el SDK `anthropic`:** `backend/requirements.txt` no lo lista a propósito. Importarlo cuesta ~37 s en un arranque en frío de Cloud Run (3 756 módulos) y es lo que hacía esperar casi un minuto a quien publicaba un reporte. Claude se llama con `ClienteClaude` (HTTPS directo, §6.9). Si algún día hace falta algo que ese cliente no cubre (streaming, herramientas), mide primero cuánto tarda en importarse en frío.
14. **Python 3.11 de la imagen, no el 3.12 de tu equipo:** `backend/Dockerfile` usa `python:3.11-slim`. En 3.12 una f-string acepta barras invertidas y comillas repetidas dentro de las llaves; en 3.11 es un `SyntaxError` y el contenedor ni arranca. `python tests/run_all.py` incluye `tests/check_python_imagen.py` para detectarlo antes de desplegar: no lo saltes.

---

*Documento actualizado por Claude Sonnet 5.5 — Diciembre 2026 (Mesa Redonda V2026 · tercera ronda: fotos, moderación visual, denuncias, FinOps y pruebas · cuarta ronda, 2026-12-08: arranque en frío real, revisión independiente y fotos animadas) — Academia Robles Bienestar*
*No editar manualmente. Para actualizar, pide a la IA que regenere desde el estado actual del código.*
