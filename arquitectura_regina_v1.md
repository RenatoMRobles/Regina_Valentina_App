# Arquitectura Regina Valentina — Blueprint Técnico v1 (actualizado V2026)

> **Destinado a:** Vera, Elena y cualquier IA futura que tome el relevo de este ecosistema.
> **Propósito:** Mapa técnico completo del sistema. Léelo de principio a fin antes de tocar una sola línea de código.
> **Versión del documento:** V2026 — Diciembre 2026. Mesa Redonda V2026: persistencia permanente en Firestore, sesión verificada con `verify_id_token`, Red de Rescate pública y cierre de pendientes. Sustituye al plano V1266 (Mayo 2026), que describía SQLite.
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
            │ REST/JSON + ID token        │ Firebase SDK (reglas)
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
│   ├── rescate.html                 ← Red de Rescate (~4 600 líneas): feed público + publicación con Google
│   ├── terminos.html                ← Términos y Condiciones (615 líneas)
│   ├── manifest.json                ← PWA manifest (nombre, íconos, display)
│   └── ReginaValentinaRostro.png   ← Foto de Regina (og:image, branding)
│
├── backend/
│   ├── app.py                       ← Servidor Flask completo (~1 635 líneas) incl. la capa de Firestore
│   ├── requirements.txt             ← 48 líneas de dependencias (fijadas, salvo gunicorn y anthropic)
│   ├── Dockerfile                   ← Imagen python:3.11-slim, gunicorn, puerto 8080
│   ├── .env.example                 ← Plantilla de variables de entorno (sin secretos)
│   └── .gcloudignore                ← Excluye .env, venv, __pycache__ del build
│
├── .github/workflows/
│   ├── deploy-backend.yml           ← CI/CD: Cloud Run (trigger: backend/**)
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
- **El backend es un solo `app.py`** con todos los endpoints y la lógica de negocio. Cuando supere ~2 000 líneas, se recomienda dividirlo en Blueprints Flask (hoy tiene ~1 635).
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

Base `(default)`, ubicación `us-central1`, modo Native. El backend entra con credenciales de servicio (Admin SDK) y **no pasa por las reglas**; los navegadores sí, y las reglas solo les abren dos colecciones.

| Colección | Documento (id) | Propósito | Escrito por |
|-----------|----------------|-----------|-------------|
| `usuarios` | uid de Firebase | Cuenta: VIP, intentos, puntos, historial, resumen y racha | **Backend** |
| `cupones` | el propio código (`MAESTRO-XXXXXXXX`, `VIP30`…) | Códigos promocionales y cupones de Maestro | **Backend** |
| `articulos_blog` | slug del artículo | Artículos del blog (generados con Gemini) | **Backend** |
| `buzon` | id automático | Sugerencias y quejas | **Backend** |
| `red_rescate` | id del reporte | Reportes de mascotas perdidas/encontradas | **Navegador** (`rescate.html`, bajo reglas) |
| `suscriptores_blog` | id automático | Newsletter (correo + fecha) | **Navegador** (blog, solo crear, bajo reglas) |

Las cuatro colecciones del backend están **cerradas a los navegadores** por la regla final de "denegar todo". El backend **no toca** `red_rescate` ni `suscriptores_blog`.

Archivos de seguridad (versionados en la raíz del repo):

| Archivo | Qué hace | Despliegue |
|---------|----------|------------|
| `firestore.rules` | Reglas de Firestore (detalle en §6.4) | Manual: `firebase deploy --only firestore --project regina-valentina-app` |
| `firestore.indexes.json` | Índice compuesto `activo ↑, estado_moderacion ↑, fecha ↓` sobre `red_rescate` (lo exige la consulta del feed público) | Manual (mismo comando) |
| `storage.rules` | Reglas de Storage para las fotos de rescate | Manual: `firebase deploy --only storage --project regina-valentina-app` |

> **Ojo:** el CI/CD solo despliega Cloud Run y Hosting. Un cambio en `firestore.rules`, `firestore.indexes.json` o `storage.rules` **no sale solo**: hay que desplegarlo a mano.

### 3.4 Firebase Admin SDK (backend)

- `firebase_admin.initialize_app(options={'projectId': 'regina-valentina-app'})` se ejecuta **la primera vez que hace falta**, no al importar el módulo (arranque en frío ligero). Igual el cliente de Firestore (`fs()`).
- **Credenciales:** Application Default Credentials, es decir, la cuenta de servicio con la que corre el servicio de Cloud Run (`robles-gateway-sa@academia-robles-cloudrun.iam.gserviceaccount.com`). Tiene `roles/datastore.user` sobre el proyecto `regina-valentina-app`. **No hay llaves JSON** en el repositorio ni en la imagen.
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
  │       "gemini"  → google.generativeai (gemini-2.5-flash)        ← por defecto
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

### 4.3 Variables de entorno del backend (Cloud Run + Secret Manager)

```
GEMINI_API_KEY            → Google AI Studio
ANTHROPIC_API_KEY         → Anthropic Console
TTS_API_KEY               → Google Cloud TTS API
MERCADOPAGO_ACCESS_TOKEN  → MercadoPago Dashboard
AUTOPILOTO_KEY            → OPCIONAL. Clave para que un programador externo de tareas
                            (p. ej. Cloud Scheduler) llame a POST /admin/autopiloto_blog con {"key": "..."}.
                            Si no está definida esa vía queda CERRADA; el botón del Centro de Mando
                            sigue funcionando con la sesión de administrador.
SECRET_KEY                → Reservada: hoy ninguna ruta la lee (el servicio la tiene configurada)
```

Firestore y Firebase Auth **no llevan variable**: usan las credenciales de la cuenta de servicio (§3.4).

**Nunca** se commitean al repositorio. En dev local, se cargan desde `backend/.env` (excluido por `.gitignore`; plantilla en `backend/.env.example`). En producción, Cloud Run los inyecta desde Secret Manager.

> **Invariante de Mercado Pago:** el token se lee como `os.environ.get('MERCADOPAGO_ACCESS_TOKEN', '').replace('\ufeff', '').strip()`. Ese `\ufeff` es el **BOM** (marca de orden de bytes, carácter invisible U+FEFF) que se cuela cuando el secreto se guarda desde Windows. Quitarlo es lo que mantiene vivo el checkout: **no "normalizar" ni simplificar esa línea.**
>
> **Lo mismo vale para `TTS_API_KEY`:** el secreto de la voz también se guardó con BOM y Google lo rechazaba como `API key not valid` (la voz premium caía en silencio a la voz nativa del navegador). Ahora se lee como `(os.environ.get('TTS_API_KEY') or '').replace('\ufeff', '').strip()`. Si agregas otro secreto, aplícale la misma limpieza.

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
| `/moderate` | POST | Pública (sin sesión; ver §6 y §12.2) |
| `/ilustrar` | POST | Pública (sin sesión; ver §12.2) |
| `/webhook` | POST, GET | Mercado Pago (cada pago se verifica contra la API de MP; ver §9) |
| `/blog`, `/blog/<slug>` | GET | Pública |
| `/panel-robles` | GET, POST | GET → 403; POST con `id_token` de administrador |
| `/admin/crear_codigo`, `hacer_premium`, `banear`, `desbanear`, `purgar_fantasmas`, `borrar_articulo`, `generar_articulo`, `exportar_csv` | POST (CSV: GET) | Administrador (Bearer) |
| `/admin/autopiloto_blog` | POST | Clave `AUTOPILOTO_KEY` **o** sesión de administrador |

CORS: solo `reginavalentina.com`, `www.reginavalentina.com` y `localhost`/`127.0.0.1`; cabeceras permitidas `Content-Type` y `Authorization`.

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

**Publicar sí exige sesión de Google.** Solo cuando alguien intenta publicar (o usar una acción que requiere cuenta) aparece el diálogo de acceso, que se puede cerrar de cuatro formas ("Ahora no", cerrar, fondo, tecla Esc). La sesión de Firebase es la misma que la del chat: si ya entraste en `reginavalentina.com`, aquí ya estás dentro (sincronización automática).

### 6.3 Flujo de Publicación con Moderación

```
Usuario llena el formulario (nombre, especie, estado, alcaldía, descripción, contacto, foto opcional)
  │
  ├─ 1. Validación local de los campos
  ├─ 2. requestAccess()  → sesión de Google (si no hay, abre el diálogo; si la cierra, se cancela sin error)
  ├─ 3. ensureOath()     → Juramento de la Comunidad (UNA vez por dispositivo, justo antes de publicar;
  │                         clave localStorage `rescate_juramento_aceptado`; se puede declinar)
  └─ 4. publishReport()
        │
        ├─ POST /moderate  { text: descripción }
        │     Backend → Claude Haiku 4.5 (modelo rápido y económico)
        │     Responde { approved, motivo_ia, estado_moderacion: 'publicado' | 'cuarentena' }
        │     Si la IA falla o no responde → se APRUEBA (fail-open) para no frenar rescates reales
        │
        ├─ Foto opcional → Storage  red_rescate/<idDelReporte>.<ext>
        │     Si la subida falla, se ofrece "publicar sin foto" o cancelar (el formulario se conserva)
        │
        └─ Firestore  red_rescate/{id}.set(...)   (17 campos; ver §8.4)
              ├─ estado_moderacion = 'publicado'  → visible para todos
              └─ estado_moderacion = 'cuarentena' → solo lo ven los administradores, que lo aprueban o lo borran
```

### 6.4 Seguridad: reglas de Firestore y de Storage

**`firestore.rules` → `red_rescate/{id}`**

| Operación | Quién | Condición |
|-----------|-------|-----------|
| `get`, `list` | Cualquiera (sin sesión) | Solo reportes con `activo == true` **y** `estado_moderacion == 'publicado'`. Los de cuarentena únicamente los ve un administrador |
| `create` | Sesión con **Google vinculado** (`'google.com' in request.auth.token.firebase.identities`) | Documento completo y válido: solo las 17 claves permitidas, las obligatorias presentes, `especie` y `estado` dentro de sus listas, tamaños acotados, `publicado_por_uid == request.auth.uid`, `fecha == request.time`, `activo == true`, `estado_moderacion ∈ {publicado, cuarentena}` y `foto_url` (si existe) apuntando **solo** a la carpeta `red_rescate/` del bucket del proyecto |
| `update` | Administrador | Solo puede tocar `estado_moderacion`, `aprobado`, `aprobado_por`, `aprobado_en` |
| `delete` | Administrador | — |

`esAdmin()` exige `email_verified == true` y que el correo esté en la lista de administración (los dos correos de `ADMIN_EMAILS`).

**`firestore.rules` → `suscriptores_blog/{id}`:** cualquiera puede **crear** (correo válido de hasta 254 caracteres, `timestamp == request.time`); nadie puede leer, modificar ni borrar desde el navegador. **Todo lo demás** (`usuarios`, `cupones`, `articulos_blog`, `buzon`…) está denegado a los navegadores.

**`storage.rules` → `red_rescate/{archivo}`:** lectura pública (las fotos salen en el feed); `create` solo con Google vinculado, tipo `image/*` y hasta 8 MB; sin `update` ni `delete`; todo lo demás cerrado.

**Índice:** `firestore.indexes.json` define el compuesto `activo ↑ · estado_moderacion ↑ · fecha ↓`, que la consulta del feed (`limit 120`) necesita.

> **Mantener sincronizada la lista de administradores en tres sitios:** `ADMIN_EMAILS` en `frontend/rescate.html`, `esAdmin()` en `firestore.rules` y `DIRECTOR_EMAIL` (+ `is_admin`) en `backend/app.py`.

### 6.5 Navegadores integrados (WhatsApp, Facebook, Instagram)

Mucha gente llega desde un enlace compartido y abre la página dentro de la app de mensajería, donde las ventanas emergentes de Google suelen bloquearse. Por eso:

- La **lectura no depende** de la sesión ni de ventanas emergentes.
- Se detecta el navegador integrado (`isInAppBrowser()`) y se muestra un aviso discreto (se puede cerrar; recuerda el cierre en `sessionStorage`) y, dentro del diálogo de acceso, una nota amable que sugiere abrir en Chrome/Safari **para publicar**.
- Firestore se inicia con `experimentalAutoDetectLongPolling` para que el feed viva también en redes que rompen WebSocket; si la primera respuesta llega vacía desde caché se muestra "Conectando con la Red…" (con botón Reintentar) en vez de un feed vacío engañoso.
- Copiar contacto usa `navigator.clipboard` con respaldo `execCommand`.

### 6.6 Panel de auditoría (administradores)

Los administradores ven un botón de auditoría en `rescate.html`: lista los reportes en cuarentena, y permite **aprobar** (`approvePost`: pasa a `publicado` y registra `aprobado_por` / `aprobado_en`) o **eliminar** (`deletePost`). Todo ocurre directamente contra Firestore y está respaldado por las reglas anteriores (no depende solo del botón oculto).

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
  │     3. Cloud Build construye la imagen Docker (backend/Dockerfile)
  │     4. Cloud Run despliega una nueva revisión (sin tiempo de inactividad)
  │        (variables, secretos y min-instances se conservan de la configuración del servicio)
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
- **Arranque en frío típico: 15–25 s** (el histórico de 14 días va de 13 a ~33 s): suman el arranque del contenedor y la importación de los SDK (medido en una laptop rápida: ~5 s en total, de los que `anthropic` ≈ 3.6 s, Gemini ≈ 0.7 s y las piezas de Firestore ≈ 0.2 s). Firestore casi no pesa en el arranque porque su cliente se crea en la primera petición que lo usa.
- `--workers 1`: heredado de la época de SQLite. Con Firestore ya no hay una restricción de escritura concurrente; se mantiene 1 worker por simplicidad y para no duplicar clientes gRPC por instancia. Como el worker es síncrono (sin `--threads`), una instancia atiende una petición a la vez; ver Roadmap.
- **`grpcio` fijado en `1.78.0`:** la versión `1.78.1` fue **retirada de PyPI (yanked)** porque se queda colgada (no da error) al usar credenciales por defecto dentro de Cloud Run/Functions (grpc/grpc#41725). **No subirla sin probar** una llamada real a Firestore desde Cloud Run.
- Dependencias de Firestore y sesión: `firebase-admin 7.7.0`, `google-cloud-firestore 2.27.0`, `google-cloud-storage 3.4.1`, `PyJWT 2.15.1`, `CacheControl 0.15.0`. La pila de SQLAlchemy ya no está.

### 7.4 Ventana de despliegue (frontend y backend salen por separado)

Frontend y backend se despliegan en workflows distintos y pueden tardar minutos de diferencia. El frontend nuevo todavía manda `user_id` en algunos cuerpos para seguir funcionando contra el backend anterior; el backend nuevo exige el ID token y por eso un `index.html` viejo que siguiera en caché del navegador recibe `401` hasta que se recarga la página (el cliente nuevo ya cierra sesión y vuelve a la compuerta cuando eso pasa).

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

### 8.4 `red_rescate/{id}` (lo escribe el navegador)

Los 17 campos que permiten las reglas: `id`, `nombre_mascota`, `especie` (`perro`, `gato`, `ave`, `conejo`, `otro`), `estado` (`perdido`, `encontrado`), `zona` (alcaldía), `descripcion` (≤ 600), `contacto` (≤ 120), `foto_url`, `publicado_por_uid`, `publicado_por_nombre`, `fecha` (= hora del servidor), `fecha_iso`, `activo`, `estado_moderacion` (`publicado` | `cuarentena`), `motivo_ia`, `aprobado`, `moderado`. Los de aprobación (`aprobado_por`, `aprobado_en`) los añade un administrador.

### 8.5 `suscriptores_blog/{id}` (lo escribe el navegador)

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
    2. Si status == "approved" y usuarios/{external_reference} existe:
         is_premium = True · message_count = 0
         premium_until = ahora + 24 h (monto 39) | 30 días (monto 99) | 1 día (otro monto)
    3. Responde siempre 200 { status: 'recibido' } (MP reintenta si no recibe 200)

Usuario vuelve a reginavalentina.com?status=approved
  └─ el frontend manda "__PAGO_CONFIRMADO__" a /chat → el backend marca pago_real = True
```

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
| Ver cuarentena | *(Firestore, desde `rescate.html`)* | Moderación de la Red de Rescate (§6.6) |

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
- **Publicar en la Red de Rescate exige Google** y reglas que fijan autor, fecha del servidor y carpeta de la foto.

### 12.2 Deuda de Seguridad Conocida

- **Sin rate limiting por IP**: `/chat` depende de la cuota por usuario, pero no bloquea spam desde múltiples cuentas.
- **`/moderate` y `/ilustrar` son públicos**: cualquiera puede invocarlos y gastar cuota de Claude Haiku o del generador de imágenes. Falta exigir sesión (o App Check) y un límite de uso.
- **La moderación la decide el cliente**: `estado_moderacion` llega desde `rescate.html` y las reglas aceptan `publicado` o `cuarentena`; una persona con sesión de Google y conocimientos técnicos podría saltarse `/moderate` y publicar directo. La solución robusta es que el backend (Admin SDK) modere y publique. Mitigación actual: exige Google, deja rastro (`publicado_por_uid`) y los administradores pueden borrar.
- **Webhook sin idempotencia ni firma**: cada notificación de un pago aprobado vuelve a fijar `premium_until = ahora + plazo`. Alguien con el id de su propio pago aprobado podría reenviarlo para prolongar su VIP. Recomendado: guardar los ids de pago ya procesados (`pagos/{payment_id}` con `create()`) y validar la cabecera `x-signature` de Mercado Pago.
- **`pago_real` autodeclarado**: lo marca `/chat` ante el texto `__PAGO_CONFIRMADO__` que manda el navegador; solo afecta a métricas del panel (MRR), no concede VIP. Recomendado: marcarlo en el webhook.
- **Cuenta de servicio compartida**: el servicio corre con `robles-gateway-sa`, que tiene `roles/datastore.user` sobre el proyecto de Firebase. Conviene una cuenta de servicio dedicada a este servicio con solo ese rol.
- **Token no revocable al instante**: `verify_id_token` no consulta revocaciones; un token vencido o de una cuenta vetada solo se frena donde el código revisa `is_banned` (hoy `/chat` y `/reclamar_racha`).
- **Sin copias de seguridad configuradas** en Firestore (exportaciones programadas o recuperación a un punto en el tiempo).
- **Tracebacks**: algunos endpoints (`/guardar_resumen`, `generar_articulo`, `autopiloto_blog`) devuelven `str(exception)` al frontend en caso de error — expone información de implementación.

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

---

## 14. Roadmap Técnico Recomendado

1. **Moderación y publicación en el servidor**: que el backend (Admin SDK) modere y escriba los reportes de `red_rescate`, y cerrar `create` en las reglas; exigir sesión en `/moderate` y `/ilustrar`.
2. **Webhook robusto**: ids de pago procesados (idempotencia), validación de `x-signature` y `pago_real` marcado ahí.
3. **Cuenta de servicio dedicada** para Cloud Run con solo `roles/datastore.user` sobre el proyecto de Firebase.
4. **Rate limiting**: `Flask-Limiter` (con almacén compartido) o Cloud Armor para proteger `/chat`, `/registro_google`, `/moderate` e `/ilustrar`; evaluar Firebase App Check.
5. **Concurrencia por instancia**: probar `--threads` (p. ej. 8) en gunicorn para atender varias peticiones por instancia; hoy el worker síncrono atiende una a la vez.
6. **Despliegue de reglas e índices en el CI**: un job con alcance acotado (`--only firestore,storage`) para que `firestore.rules`, `firestore.indexes.json` y `storage.rules` no dependan de un paso manual.
7. **Blueprints Flask**: Dividir `app.py` en módulos: `auth.py`, `chat.py`, `admin.py`, `blog.py`, `pagos.py`.
8. **Test suite en el repo**: tests de integración para `/chat` (gamificación), `/reclamar_racha`, `/canjear_codigo`, `/webhook` (pagos) y las reglas de Firestore/Storage (hoy se probaron fuera del repo).
9. **Copias de seguridad**: exportaciones programadas de Firestore o recuperación a un punto en el tiempo.
10. **Error handling centralizado**: Blueprint de errores Flask que devuelva JSON estructurado sin tracebacks.
11. **Logging estructurado**: Reemplazar `print()` con `logging` de Python + Cloud Logging sink.
12. **PWA offline**: Implementar Service Worker con cache strategy para `index.html` y assets estáticos.
13. **Migrar el SDK de Gemini**: `google-generativeai` ya no recibe actualizaciones (cada arranque imprime un `FutureWarning` que lo avisa); el reemplazo oficial es `google-genai`. Al hacerlo hay que reprobar el chat con foto, `/guardar_resumen` y la generación de artículos.

*(Los puntos de V1266 "migrar a PostgreSQL" y "Alembic" quedaron superados al adoptar Firestore.)*

---

## 15. Reglas de Operación (para quien herede el proyecto)

1. **Perímetro de GCP:** usa siempre `--project=academia-robles-cloudrun` (Cloud Run, Secret Manager) o `--project=regina-valentina-app` (Hosting, Firestore, Auth, Storage). No consultes ni modifiques ningún otro proyecto.
2. **Cold start:** conserva `min-instances = 0`. No agregues instancias mínimas, tareas de fondo ni bucles en segundo plano.
3. **Preservar siempre:** Mercado Pago (incluida la limpieza del BOM `.replace('\ufeff', '').strip()` del token; la llave de TTS lleva la misma limpieza), la voz premium TTS, el análisis de fotos con Gemini y Claude Sonnet 4.6, la Red de Rescate gratuita y lo ya guardado en `red_rescate` y Firebase Storage.
4. **Secretos:** nunca leas ni subas `backend/.env`. Las llaves viven en Secret Manager; Firestore no necesita llave.
5. **Reglas, índices y Storage** no salen con `git push`: despliégalos con `firebase deploy --only firestore,storage --project regina-valentina-app`.
6. **`grpcio` está fijado en `1.78.0`** (la `1.78.1` fue retirada). Verifica contra Cloud Run real antes de subirlo.
7. **Lista de administración** en tres sitios (§6.4): mantenlos sincronizados.

---

*Documento actualizado por Claude Sonnet 5.5 — Diciembre 2026 (Mesa Redonda V2026) — Academia Robles Bienestar*
*No editar manualmente. Para actualizar, pide a la IA que regenere desde el estado actual del código.*
