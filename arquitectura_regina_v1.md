# Arquitectura Regina Valentina — Blueprint Técnico v1 (actualizado V2026)

> **Destinado a:** Vera, Elena y cualquier IA futura que tome el relevo de este ecosistema.
> **Propósito:** Mapa técnico completo del sistema. Léelo de principio a fin antes de tocar una sola línea de código.
> **Versión del documento:** V2026 — Diciembre 2026. Mesa Redonda V2026 (dos rondas): persistencia permanente en Firestore, sesión verificada con `verify_id_token`, Red de Rescate pública con CRUD de reportes en el servidor, `google-genai`, webhook idempotente y cuenta de servicio dedicada. Sustituye al plano V1266 (Mayo 2026), que describía SQLite.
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
│   ├── rescate.html                 ← Red de Rescate (~5 220 líneas): feed público en vivo; publicar, editar y eliminar con Google (vía backend)
│   ├── terminos.html                ← Términos y Condiciones (615 líneas)
│   ├── manifest.json                ← PWA manifest (nombre, íconos, display)
│   └── ReginaValentinaRostro.png   ← Foto de Regina (og:image, branding)
│
├── backend/
│   ├── app.py                       ← Servidor Flask completo (~2 180 líneas) incl. Firestore y el CRUD de la Red de Rescate
│   ├── requirements.txt             ← 46 líneas de dependencias (fijadas, salvo gunicorn y anthropic)
│   ├── Dockerfile                   ← Imagen python:3.11-slim, gunicorn, puerto 8080
│   ├── .env.example                 ← Plantilla de variables de entorno (sin secretos)
│   └── .gcloudignore                ← Excluye .env, venv, __pycache__ del build
│
├── .github/workflows/
│   ├── deploy-backend.yml           ← CI/CD: Cloud Run con cuenta de servicio dedicada y min-instances=0 (trigger: backend/**)
│   └── deploy-frontend.yml          ← CI/CD: Firebase Hosting (trigger: frontend/**, firebase.json, .firebaserc)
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
- **Todo el frontend está en archivos HTML monolíticos** (CSS + JS inline). No hay bundler, no hay `node_modules`. Esta decisión reduce la fricción operacional y permite iteraciones ultrarrápidas.
- **El backend es un solo `app.py`** con todos los endpoints y la lógica de negocio. Ya pasa de las ~2 000 líneas (hoy ~2 180): dividirlo en Blueprints Flask es el siguiente paso recomendado (ver Roadmap).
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
| `suscriptores_blog` | id automático | Newsletter (correo + fecha) | **Navegador** (blog, solo crear, bajo reglas) |

Las cinco colecciones del backend (`usuarios`, `cupones`, `articulos_blog`, `buzon`, `pagos_mp`) están **cerradas a los navegadores** por la regla final de "denegar todo". `red_rescate` es de **lectura pública** y solo la escribe el backend; `suscriptores_blog` es la única colección en la que un navegador escribe (solo crear). El backend no toca `suscriptores_blog`.

Archivos de seguridad (versionados en la raíz del repo):

| Archivo | Qué hace | Despliegue |
|---------|----------|------------|
| `firestore.rules` | Reglas de Firestore (detalle en §6.4) | Manual: `firebase deploy --only firestore --project regina-valentina-app` |
| `firestore.indexes.json` | Índice compuesto `activo ↑, estado_moderacion ↑, fecha ↓` sobre `red_rescate` (lo exige la consulta del feed público) | Manual (mismo comando) |
| `storage.rules` | Reglas de Storage para las fotos de rescate | Manual: `firebase deploy --only storage --project regina-valentina-app` |

> **Ojo:** el CI/CD solo despliega Cloud Run y Hosting. Un cambio en `firestore.rules`, `firestore.indexes.json` o `storage.rules` **no sale solo**: hay que desplegarlo a mano.

### 3.4 Firebase Admin SDK (backend)

- `firebase_admin.initialize_app(options={'projectId': 'regina-valentina-app', 'storageBucket': 'regina-valentina-app.firebasestorage.app'})` se ejecuta **la primera vez que hace falta**, no al importar el módulo (arranque en frío ligero). Igual el cliente de Firestore (`fs()`) y el de Gemini (`gemini_cliente()`).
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
  ├─  1. Valida el ID token → uid y correo verificados (g.sesion)
  ├─  2. Carga usuarios/{uid} (lo crea si no existe)
  ├─  3. Cuenta vetada → mensaje de acceso denegado; VIP vencido → se apaga
  ├─  4. Mensaje especial __PAGO_CONFIRMADO__ → marca pago_real y responde (ver §9)
  ├─  5. Cuota: 3 mensajes de prueba (LIMITE_GRATIS) salvo VIP o Director.
  │      Si se acabó → { status:'quota_exceeded', payment_link_day, payment_link_month }
  ├─  6. Construye el prompt: estado [PRUEBA]/[PREMIUM] + nombre + memoria
  │      (resumen de sesión + últimos 8 turnos, 300 caracteres cada uno)
  │      + persona de Regina (INSTRUCCIONES_REGINA) + mensaje
  ├─  7. Foto adjunta: se decodifica una vez y se prepara para cada cerebro
  │      (Claude acepta jpeg/png/gif/webp de hasta 5 MB en base64; si no, analiza Gemini)
  ├─  8. Selecciona LLM según cerebro_llm:
  │       "gemini"  → google-genai (gemini-2.5-flash)               ← por defecto
  │       "claude"  → anthropic.Anthropic (claude-sonnet-4-6, max_tokens 1500)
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

Modelos en uso (no cambiarlos sin pedirlo): chat `gemini-2.5-flash` y `claude-sonnet-4-6`; moderación de la Red de Rescate `claude-haiku-4-5-20251001`; voz `es-US-Journey-F` y `es-US-Neural2-A`.

Gemini se invoca desde un solo punto, `gemini_generar(contenido)` (un texto, o texto + fotos), sobre un cliente `google-genai` que se crea de forma perezosa en la primera llamada (`gemini_cliente()`) y con un tope de espera de 90 s (por debajo de los 120 s de gunicorn y de Cloud Run). Si el modelo devuelve una respuesta vacía o bloqueada se lanza `ValueError`, igual que hacía `.text` en el SDK anterior, y cada ruta conserva su manejo de error de siempre (en el chat, 503 `llm_no_disponible`). Lo usan el chat (con o sin foto), `/guardar_resumen` y la generación de artículos del blog.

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
```

Firestore y Firebase Auth **no llevan variable**: usan las credenciales de la cuenta de servicio (§3.4).

**Nunca** se commitean al repositorio. En dev local, se cargan desde `backend/.env` (excluido por `.gitignore`; plantilla en `backend/.env.example`). En producción, Cloud Run los inyecta desde Secret Manager.

> **Invariante de Mercado Pago:** el token se lee como `os.environ.get('MERCADOPAGO_ACCESS_TOKEN', '').replace('\ufeff', '').strip()`. Ese `\ufeff` es el **BOM** (marca de orden de bytes, carácter invisible U+FEFF) que se cuela cuando el secreto se guarda desde Windows. Quitarlo es lo que mantiene vivo el checkout: **no "normalizar" ni simplificar esa línea.**
>
> **Lo mismo vale para `TTS_API_KEY`:** el secreto de la voz también se guardó con BOM y Google lo rechazaba como `API key not valid` (la voz premium caía en silencio a la voz nativa del navegador). Ahora se lee como `(os.environ.get('TTS_API_KEY') or '').replace('\ufeff', '').strip()`. Si agregas otro secreto, aplícale la misma limpieza.

> **Secretos ya limpios.** El secreto `GOOGLE_TTS_API_KEY` de Secret Manager tiene una versión nueva y limpia (versión 4: 39 bytes, sin BOM, con la forma de una llave de Google); la versión anterior con BOM sigue guardada por si hay que volver atrás. La limpieza del código se **conserva igualmente** como doble seguro: si alguien vuelve a guardar el secreto desde Windows, la voz premium no se rompe. El secreto de Mercado Pago **no** se tocó (su limpieza en código es la que lo mantiene vivo).

### 4.4 Mapa de rutas del backend

| Ruta | Método | Quién puede llamarla |
|------|--------|----------------------|
| `/` | GET | Pública (indicador de que el servicio está en línea) |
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
| `/webhook` | POST, GET | Mercado Pago (cada pago se verifica contra la API de MP y se procesa una sola vez; ver §9) |
| `/blog`, `/blog/<slug>` | GET | Pública |
| `/panel-robles` | GET, POST | GET → 403; POST con `id_token` de administrador |
| `/admin/crear_codigo`, `hacer_premium`, `banear`, `desbanear`, `purgar_fantasmas`, `borrar_articulo`, `generar_articulo`, `exportar_csv` | POST (CSV: GET) | Administrador (Bearer) |
| `/admin/autopiloto_blog` | POST | Clave `AUTOPILOTO_KEY` **o** sesión de administrador |

CORS: solo `reginavalentina.com`, `www.reginavalentina.com` y `localhost`/`127.0.0.1`; cabeceras permitidas `Content-Type` y `Authorization`; métodos GET, POST, PUT, PATCH, DELETE y OPTIONS (el preflight de PATCH y DELETE se probó).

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

```
Usuario llena el formulario (nombre, especie, estado, alcaldía, descripción, contacto, foto opcional)
  │
  ├─ 1. Validación local de los campos (antes de pedir cuenta o juramento)
  ├─ 2. requestAccess()  → sesión de Google (si no hay, abre el diálogo; si la cierra, se cancela sin error)
  ├─ 3. ensureOath()     → Juramento de la Comunidad (UNA vez por dispositivo, justo antes de publicar;
  │                         clave localStorage `rescate_juramento_aceptado`; se puede declinar)
  └─ 4. publishReport()  → POST /rescate/reportes   (FormData: campos + `clave` + `foto`; XHR con barra de avance)
        │
        Backend (rescate_crear, @requiere_sesion):
        ├─ exige 'google.com' en las identidades del token (403 `requiere_google`) y valida los campos
        │   (listas de especie/estado, las 16 alcaldías, topes 60/600/120, texto limpio de caracteres de control)
        ├─ idempotencia: el id del documento es la `clave` que generó el navegador (r + 24 hex); si la red se corta
        │   y se reintenta con los mismos datos se devuelve el reporte ya guardado (`ya_existia`) en vez de duplicarlo
        ├─ moderación en el servidor: Claude Haiku 4.5 revisa nombre, especie, descripción y contacto
        │     aprueba → `estado_moderacion = 'publicado'` · rechaza → `'cuarentena'` (+ `motivo_ia`)
        │     si la IA no responde → se publica (fail-open) pero queda `moderado = false` para poder revisarlo
        ├─ foto opcional: se identifica por sus bytes (JPEG, PNG, WEBP o GIF; HEIC no) y pesa ≤ 8 MB;
        │   se guarda como `red_rescate/<id>-<sufijo aleatorio>.<ext>` (`if_generation_match=0`, caché inmutable de 1 año)
        │   Si Storage falla → 503 `foto_no_disponible` y el navegador ofrece "Publicar sin foto" (el formulario se conserva)
        └─ Firestore  red_rescate/{id}.create(...)   (los mismos 17 campos de siempre; ver §8.4)
              ├─ estado_moderacion = 'publicado'  → visible para todos
              └─ estado_moderacion = 'cuarentena' → solo lo ven los administradores, que lo aprueban o lo borran
```

**Editar, cambiar de estado y eliminar (botones del autor).** En `rescate.html`, las tarjetas de la cuenta conectada muestran una barra "Tu reporte" con tres botones de tema oscuro: **Marcar como Encontrado** (o **Volver a Perdido**), **Editar** y **Eliminar**. A los visitantes y a las demás cuentas no se les dibuja nada de esto; aun así el servidor vuelve a comprobar el autor, así que ocultar un botón es comodidad, no seguridad.

- **Editar** reutiliza el panel de publicación: banner "Editando: …", título "Editar reporte", botón **Guardar cambios**, **Cancelar edición**, datos y foto actuales cargados (la foto se puede cambiar o quitar, con "Deshacer"). Solo se envía lo que cambió respecto al reporte original. Si el usuario escribía un reporte nuevo, ese borrador se guarda y se restaura al terminar. Cancelar con cambios pide confirmar.
- **Cambio rápido de estado** envía `PATCH {estado}` y actualiza la tarjeta al instante; los botones de esa tarjeta quedan deshabilitados mientras el servidor trabaja (un doble toque envía una sola petición) y el foco de teclado vuelve al mismo botón cuando termina. Si ese reporte está abierto en edición, el campo Estado del panel se pone al día.
- **Eliminar** abre un aviso de confirmación (no el `confirm()` nativo): el foco inicial cae en "Cancelar", Tab no se escapa del aviso y Escape o tocar fuera cancelan. El servidor borra primero la foto (si Storage falla, el reporte sigue en pie y se puede reintentar) y luego el documento.
- **Moderación al editar:** si cambia el nombre, la descripción o el contacto, el texto resultante vuelve a pasar por Claude Haiku y su veredicto manda: un texto rechazado manda el reporte a cuarentena (sale del feed) y uno aprobado puede liberar un reporte que estaba en cuarentena (por ejemplo, cuando el autor corrige lo que se rechazó). Si la IA **no responde**, se conserva el estado de moderación que ya tenía —una falla de la IA nunca publica un reporte que estaba en cuarentena— y el reporte queda con `moderado = false`. Cambiar solo especie, estado o alcaldía no vuelve a moderar.
- **Fotos:** al reemplazar se sube la nueva, se guarda el documento y **después** se borra la anterior, así que un fallo intermedio nunca deja el reporte sin foto (si lo que falla es el borrado de la anterior, queda una línea de advertencia en el log y una foto huérfana sin efecto). Solo se borran objetos del bucket del proyecto bajo `red_rescate/`, nunca una dirección externa.
- **Ediciones simultáneas:** el servidor guarda con `last_update_time` del documento leído; si otra edición ganó (otra pestaña, o autor y administración a la vez) responde **409 `conflicto`** y limpia la foto recién subida.
- **Quién es administrador de la Red** (para editar/borrar/aprobar reportes ajenos): el Director (correo verificado), los correos verificados listados en la variable de entorno `RESCATE_ADMINS` (separados por comas) y las cuentas con `usuarios/{uid}.is_admin = true`. El administrador no ve botones de autor en reportes ajenos: modera desde el panel de auditoría (§6.6).
- Los errores del servidor llegan al usuario en español (`{error, codigo}`): `datos_invalidos` (400), `requiere_google`, `no_autorizado` (403), `no_existe` (404), `conflicto` (409), `foto_grande` (413), `foto_invalida` (415), `foto_no_disponible` (503), `sesion_invalida` (401).

### 6.4 Seguridad: reglas de Firestore y de Storage

Como todas las escrituras las hace el backend con credenciales de servicio (no pasan por las reglas), **las reglas quedaron en solo lectura**.

**`firestore.rules` → `red_rescate/{id}`**

| Operación | Quién | Condición |
|-----------|-------|-----------|
| `get`, `list` | Cualquiera (sin sesión) | Solo reportes con `activo == true` **y** `estado_moderacion == 'publicado'`. Los de cuarentena únicamente los lee un administrador (panel de auditoría) |
| `create`, `update`, `delete` | **Nadie** desde un navegador | `allow ... : if false` (ni siquiera la administración: aprobar y borrar van por el backend) |

`esAdmin()` exige `email_verified == true` y que el correo esté en la lista de administración (los dos correos de `ADMIN_EMAILS`); hoy solo sirve para **leer** la cuarentena.

**`firestore.rules` → `suscriptores_blog/{id}`:** cualquiera puede **crear** (correo válido de hasta 254 caracteres, `timestamp == request.time`); nadie puede leer, modificar ni borrar desde el navegador. **Todo lo demás** (`usuarios`, `cupones`, `articulos_blog`, `buzon`, `pagos_mp`…) está denegado a los navegadores.

**`storage.rules` → `red_rescate/{archivo}`:** `get` público (las fotos salen en el feed por su dirección `https://firebasestorage.googleapis.com/v0/b/<bucket>/o/<objeto>?alt=media`); `list` y toda escritura (`create`, `update`, `delete`) denegados; todo lo demás cerrado. Las fotos las sube y las borra solo el backend.

**Índice:** `firestore.indexes.json` define el compuesto `activo ↑ · estado_moderacion ↑ · fecha ↓`, que la consulta del feed (`limit 120`) necesita.

> **Reglas probadas.** Las reglas se evaluaron con la API de pruebas de Firebase Rules (52 casos: lectura pública, cuarentena, ninguna escritura desde el navegador para visitante, autor, sesión sin Google y administrador, suscripciones, colecciones del backend cerradas, fotos y carpetas ajenas). Esas pruebas viven fuera del repositorio.

> **Lista de administradores en cuatro sitios:** `ADMIN_EMAILS` en `frontend/rescate.html` (muestra el botón de auditoría), `esAdmin()` en `firestore.rules` (lee la cuarentena), y en `backend/app.py` el `DIRECTOR_EMAIL`, la variable `RESCATE_ADMINS` y el campo `is_admin` (moderan de verdad). **Un correo que esté en los dos primeros pero no en el backend puede ver la cuarentena y pulsar Aprobar, y el servidor le responderá 403**: agrégalo a `RESCATE_ADMINS` (o márcalo `is_admin`) para que pueda moderar.

### 6.5 Navegadores integrados (WhatsApp, Facebook, Instagram)

Mucha gente llega desde un enlace compartido y abre la página dentro de la app de mensajería, donde las ventanas emergentes de Google suelen bloquearse. Por eso:

- La **lectura no depende** de la sesión ni de ventanas emergentes.
- Se detecta el navegador integrado (`isInAppBrowser()`) y se muestra un aviso discreto (se puede cerrar; recuerda el cierre en `sessionStorage`) y, dentro del diálogo de acceso, una nota amable que sugiere abrir en Chrome/Safari **para publicar**.
- Firestore se inicia con `experimentalAutoDetectLongPolling` para que el feed viva también en redes que rompen WebSocket; si la primera respuesta llega vacía desde caché se muestra "Conectando con la Red…" (con botón Reintentar) en vez de un feed vacío engañoso.
- Copiar contacto usa `navigator.clipboard` con respaldo `execCommand`.

### 6.6 Panel de auditoría (administradores)

Los administradores ven un botón de auditoría en `rescate.html`: lista los reportes en cuarentena (lectura directa de Firestore, que las reglas permiten solo a administradores) y permite **aprobar** (`approvePost` → `POST /rescate/reportes/<id>/aprobar`: pasa a `publicado` y registra `aprobado_por` / `aprobado_en`) o **eliminar** (`deletePost` → aviso de confirmación → `DELETE /rescate/reportes/<id>`, que borra también la foto). Las dos acciones las ejecuta el backend después de verificar el ID token y que la cuenta sea administradora de la Red (§6.3): el botón oculto no es la seguridad.

### 6.7 Régimen Legal (Cláusula 10 de Términos)

`rescate.html` opera bajo una exención de responsabilidad robusta: la plataforma es un **canal pasivo de información**, no una agencia de rescate. Robles Bienestar no garantiza recuperación ni responde por fraudes entre usuarios. La responsabilidad máxima está contractualmente capeada al último pago del usuario o $0, lo que sea mayor.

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
CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:${PORT:-8080} --workers 1 --timeout 120 app:app"]
```

**Notas importantes**
- **Economía de arranque en frío:** el servicio corre con **`min-instances = 0`** (escala a cero). No se activan instancias mínimas ni se agregan tareas de fondo ni bucles en segundo plano. Por eso `firebase-admin` y el cliente de Firestore se crean de forma perezosa (§3.4). Otros parámetros del servicio: `maxScale 5`, `containerConcurrency 80`, `timeoutSeconds 120`, `startup-cpu-boost` activo.
- **Arranque en frío típico: 15–25 s** (el histórico de 14 días va de 13 a ~33 s): suman el arranque del contenedor y la importación de los SDK (medido en una laptop rápida: ~5 s en total, de los que `anthropic` ≈ 3.6 s y las piezas de Firestore ≈ 0.2 s; `google-genai` se importa y se crea **de forma perezosa en la primera llamada a Gemini** —en esa llamada cuesta ≈ 1.4 s importarlo y ≈ 0.65 s crear el cliente, medido en la misma laptop—, así que ya no pesa en el arranque). Firestore casi no pesa en el arranque porque su cliente se crea en la primera petición que lo usa.
- `--workers 1`: heredado de la época de SQLite. Con Firestore ya no hay una restricción de escritura concurrente; se mantiene 1 worker por simplicidad y para no duplicar clientes gRPC por instancia. Como el worker es síncrono (sin `--threads`), una instancia atiende una petición a la vez; ver Roadmap.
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
| `academia-robles-cloudrun` · Secret Manager | `roles/secretmanager.secretAccessor` | **Solo 5 secretos** (por secreto, no por proyecto): `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `MERCADOPAGO_ACCESS_TOKEN`, `GOOGLE_TTS_API_KEY` (entra como `TTS_API_KEY`) y `JWT_SECRET` (entra como `SECRET_KEY`) | Cloud Run los inyecta como variables de entorno al arrancar |
| `regina-valentina-app` · proyecto | `roles/datastore.user` | Proyecto | Leer y escribir Firestore (`usuarios`, `cupones`, `articulos_blog`, `buzon`, `pagos_mp`, `red_rescate`) |
| `regina-valentina-app` · proyecto | `roles/firebaseauth.viewer` | Proyecto | Solo lectura de Auth. Hoy el código no lo usa (`verify_id_token` valida con los certificados públicos de Google y no necesita ningún permiso); queda disponible por si se activa `check_revoked` |
| `regina-valentina-app` · bucket `regina-valentina-app.firebasestorage.app` | `roles/storage.objectAdmin` **con condición IAM** | Solo objetos bajo `red_rescate/` (`resource.name.startsWith("projects/_/buckets/regina-valentina-app.firebasestorage.app/objects/red_rescate/")`; el bucket usa acceso uniforme) | Subir, reemplazar y borrar las fotos de la Red |

No tiene ningún rol a nivel de proyecto en `academia-robles-cloudrun`. La cuenta de CI/CD (`github-deploy-regina`) ya tenía `roles/iam.serviceAccountUser` en ese proyecto, que es lo que le permite desplegar el servicio "como" esta cuenta.

**Cómo se mantiene.** `deploy-backend.yml` pasa `flags: '--service-account=regina-valentina-sa@… --min-instances=0'` a `deploy-cloudrun`, de modo que **cada despliegue conserva la cuenta dedicada y el escalado a cero**. Si hay que volver atrás: `gcloud run services update regina-valentina --service-account=robles-gateway-sa@academia-robles-cloudrun.iam.gserviceaccount.com --project=academia-robles-cloudrun --region=us-central1` (esa cuenta conserva sus roles).

**Cómo se creó** (todo con `--project` explícito): `gcloud iam service-accounts create regina-valentina-sa --project=academia-robles-cloudrun`; un `gcloud secrets add-iam-policy-binding <secreto> --project=academia-robles-cloudrun --member=serviceAccount:… --role=roles/secretmanager.secretAccessor` por cada secreto; `gcloud projects add-iam-policy-binding regina-valentina-app --project=regina-valentina-app --member=serviceAccount:… --role=roles/datastore.user --condition=None` (y lo mismo con `roles/firebaseauth.viewer`); y `gcloud storage buckets add-iam-policy-binding gs://regina-valentina-app.firebasestorage.app --project=regina-valentina-app --member=serviceAccount:… --role=roles/storage.objectAdmin --condition='title=solo_red_rescate,…'`. Después de conceder, se leyó cada política de vuelta y se confirmó que ningún otro secreto la incluye.

**Qué quedó pendiente a propósito:** `robles-gateway-sa` conserva `roles/datastore.user` en `regina-valentina-app` y `roles/secretmanager.secretAccessor` + `roles/storage.objectViewer` a nivel de proyecto en `academia-robles-cloudrun`. No se retiraron porque pueden usarlos otros servicios del mismo proyecto; si se confirma que no, conviene quitárselos (Roadmap).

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

Los añade el servidor después: `editado_en` y `editado_por` (`autor` | `administrador`) en cada edición; `aprobado_por` y `aprobado_en` cuando un administrador libera un reporte en cuarentena. Las fotos viven en Storage como `red_rescate/<id>-<sufijo aleatorio>.<jpg|png|webp|gif>`.

### 8.5 `pagos_mp/{payment_id}` (la escribe el backend)

Pagos de Mercado Pago ya procesados (idempotencia del webhook, §9): el id del documento es el `payment_id`. Campos: `payment_id`, `usuario` (uid del comprador), `monto`, `procesado` (hora del servidor) y `vence` (cuándo termina el VIP que activó). Se crea **dentro de la misma transacción** que activa el VIP; si el documento ya existe, la notificación es una repetición y no vuelve a activar nada.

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
    1. SDK.payment().get(payment_id)           ← la autenticidad se comprueba con la API de MP
    2. Si status == "approved" (con id numérico y external_reference = un uid válido), UNA transacción de Firestore:
         · si pagos_mp/{payment_id} ya existe        → DUPLICADO: no toca nada
         · si usuarios/{external_reference} no existe → no registra el pago (un reintento posterior aún puede activarlo)
         · si no: crea pagos_mp/{payment_id} y activa el VIP:
             is_premium = True · message_count = 0
             premium_until = ahora + 24 h (monto 39) | 30 días (monto 99) | 1 día (otro monto)
    3. Responde 200 { status: 'recibido' } (con `duplicado: true` si era una repetición). Si algo inesperado falla
       (una excepción: Firestore, un error de red con la API de MP) responde 500 { status: 'error' } para que MP REINTENTE:
       es seguro porque el registro es idempotente. Si la API de MP RESPONDE con un estado distinto de 200 al consultar el
       pago (404 si el id no existe, pero también un 5xx pasajero de MP), solo se deja una advertencia en el log y se
       responde 200: ese aviso no se reintenta (ver §12.2)

Usuario vuelve a reginavalentina.com?status=approved
  └─ el frontend manda "__PAGO_CONFIRMADO__" a /chat → el backend marca pago_real = True
```

**Idempotencia.** Mercado Pago suele avisar el mismo pago dos o tres veces casi al mismo tiempo (y reintenta si no recibe 200). La transacción (hasta 10 intentos) garantiza que solo una notificación activa el VIP: reenviar el id de un pago ya procesado ya no prolonga el plazo.

**Sin auto-renovación**: MercadoPago no gestiona suscripciones recurrentes en este setup. El usuario debe re-comprar al expirar.

Detalle: el webhook **no** marca `pago_real`; ese campo lo marca el chat al recibir `__PAGO_CONFIRMADO__` desde la página de retorno (ver §12.2).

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
- **Mínimo privilegio en la nube**: el servicio corre con una cuenta propia que solo lee sus 5 secretos y solo toca Firestore, Auth (lectura) y la carpeta `red_rescate/` del bucket (§7.5).
- **Webhook idempotente**: cada pago aprobado se registra en una transacción; repetirlo no prolonga el VIP.
- **`/moderate` e `/ilustrar` exigen sesión** (ID token verificado).

### 12.2 Deuda de Seguridad Conocida

**Cerrado en el cierre de pendientes (ya no es deuda):** `/moderate` e `/ilustrar` exigen sesión; la moderación de la Red la decide el servidor (el navegador ya no escribe reportes); el webhook de Mercado Pago es idempotente; el servicio corre con una cuenta de servicio dedicada; el SDK de Gemini está migrado a `google-genai`.

- **Sin rate limiting por IP**: `/chat` depende de la cuota por usuario, pero no bloquea spam desde múltiples cuentas, y `/moderate`, `/ilustrar` y `/rescate/reportes` solo piden una sesión válida (cada llamada puede gastar una consulta a Claude o a Gemini). Falta un límite de uso (Flask-Limiter con almacén compartido, Cloud Armor) y evaluar Firebase App Check.
- **Webhook sin firma**: la autenticidad de cada pago se comprueba consultándolo a la API de Mercado Pago con el token del servidor (nadie puede inventar un pago), y la idempotencia evita que un id repetido prolongue el VIP; pero no se valida la cabecera `x-signature` de Mercado Pago. Recomendado agregarla.
- **Webhook y respuestas de error de la API de Mercado Pago**: si MP responde con un 5xx pasajero al consultar el pago, el webhook contesta 200 y MP no reintenta ese aviso; el pago aprobado no activa el VIP hasta que un administrador lo otorgue a mano (`/admin/hacer_premium`). Las excepciones sí devuelven 500 y se reintentan. Recomendado: responder 500 cuando MP devuelva un 5xx y conservar el 200 para el 404 de un id inexistente.
- **`pago_real` autodeclarado**: lo marca `/chat` ante el texto `__PAGO_CONFIRMADO__` que manda el navegador; solo afecta a métricas del panel (MRR), no concede VIP. Recomendado: marcarlo en el webhook.
- **Las fotos de la Red no se moderan con IA**: solo el texto pasa por Claude Haiku. El servidor verifica que el archivo sea una imagen real (JPEG, PNG, WEBP o GIF, ≤ 8 MB) pero no revisa su contenido; los administradores pueden borrar cualquier reporte. Opciones: Cloud Vision SafeSearch o un modelo con visión.
- **Administradores de la Red en cuatro sitios** (§6.4): `ADMIN_EMAILS` y `esAdmin()` solo muestran/leen; la moderación real depende de `DIRECTOR_EMAIL`, `RESCATE_ADMINS` e `is_admin`. Si se agrega un administrador en un sitio y no en el otro, verá la cuarentena pero el servidor le negará aprobar.
- **Cuenta de servicio anterior**: `robles-gateway-sa` conserva sus roles (§7.5); retirarlos cuando se confirme que ningún otro servicio los usa.
- **Token no revocable al instante**: `verify_id_token` no consulta revocaciones (`check_revoked`); un token vencido o de una cuenta vetada solo se frena donde el código revisa `is_banned` (hoy `/chat` y `/reclamar_racha`). Una cuenta vetada todavía puede editar o borrar sus propios reportes de la Red hasta que venza el token (1 h).
- **Sin copias de seguridad configuradas** en Firestore (exportaciones programadas o recuperación a un punto en el tiempo). Las fotos borradas de Storage se conservan 7 días (política de eliminación temporal del bucket).
- **Una instancia atiende una petición a la vez** (`gunicorn --workers 1` sin `--threads`): una subida de foto de varios segundos bloquea a los demás usuarios de esa instancia; ver Roadmap.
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

---

## 14. Roadmap Técnico Recomendado

*(Cerrados en el cierre de pendientes: moderación y escritura de reportes en el servidor, sesión obligatoria en `/moderate` e `/ilustrar`, idempotencia del webhook, cuenta de servicio dedicada y migración a `google-genai`.)*

1. **Concurrencia por instancia**: probar `--threads` (p. ej. 8) en gunicorn para atender varias peticiones por instancia. Hoy el worker síncrono atiende una a la vez y una subida de foto de la Red (hasta 8 MB) o una moderación lenta bloquean a los demás durante esos segundos.
2. **Webhook**: validar la cabecera `x-signature` de Mercado Pago, marcar `pago_real` ahí (en lugar de que lo declare el navegador) y responder 500 cuando la API de MP devuelva un 5xx al consultar el pago, para que MP reintente.
3. **Rate limiting**: `Flask-Limiter` (con almacén compartido) o Cloud Armor para proteger `/chat`, `/registro_google`, `/moderate`, `/ilustrar` y `/rescate/reportes`; evaluar Firebase App Check.
4. **Moderación de imágenes** de la Red de Rescate (hoy solo se modera el texto): Cloud Vision SafeSearch o un modelo con visión antes de publicar la foto.
5. **Retirar los roles de la cuenta anterior** (`robles-gateway-sa`) en `regina-valentina-app` y en `academia-robles-cloudrun` cuando se confirme que ningún otro servicio los usa; evaluar `check_revoked` en `verify_id_token` (ya tiene `firebaseauth.viewer`).
6. **Despliegue de reglas e índices en el CI**: un job con alcance acotado (`--only firestore,storage`) para que `firestore.rules`, `firestore.indexes.json` y `storage.rules` no dependan de un paso manual (hay que darle a la cuenta de CI un rol de reglas de Firebase).
7. **Blueprints Flask**: `app.py` ya tiene más de 2 000 líneas; dividirlo en módulos: `auth.py`, `chat.py`, `admin.py`, `blog.py`, `pagos.py`, `rescate.py`.
8. **Test suite en el repo**: tests de integración para `/chat` (gamificación), `/reclamar_racha`, `/canjear_codigo`, `/webhook` (idempotencia), el CRUD de `/rescate/reportes` (incluido el rechazo de editar o borrar reportes ajenos) y las reglas de Firestore/Storage (hoy se probaron fuera del repo).
9. **Copias de seguridad**: exportaciones programadas de Firestore o recuperación a un punto en el tiempo.
10. **Error handling centralizado**: Blueprint de errores Flask que devuelva JSON estructurado sin tracebacks.
11. **Logging estructurado**: Reemplazar `print()` con `logging` de Python + Cloud Logging sink.
12. **PWA offline**: Implementar Service Worker con cache strategy para `index.html` y assets estáticos.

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
9. **Secretos con BOM:** `GOOGLE_TTS_API_KEY` ya tiene una versión limpia; si guardas un secreto desde Windows, revisa que no empiece con BOM (bytes EF BB BF) antes de confiar en él. La limpieza en el código se queda.

---

*Documento actualizado por Claude Sonnet 5.5 — Diciembre 2026 (Mesa Redonda V2026 · cierre de pendientes) — Academia Robles Bienestar*
*No editar manualmente. Para actualizar, pide a la IA que regenere desde el estado actual del código.*
