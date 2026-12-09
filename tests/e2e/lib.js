// Biblioteca del E2E con Chrome real de frontend/rescate.html (ver tests/README.md).
//
// Perímetro: Firestore, Storage y Auth SOLO del proyecto regina-valentina-app. Los reportes de prueba usan ids `zz_test_*`
// (o los crea el backend de prueba para usuarios `zz-test-*@example.com`) y se borran al final; las pruebas verifican además
// que los reportes REALES (p. ej. "Miaurranito") sigan exactamente igual (mismo updateTime).
//
// Configuración por variables de entorno (todas opcionales):
//   CHROME_PATH  ruta de chrome/chromium           (por omisión se busca en las rutas habituales de Windows, macOS y Linux)
//   PYTHON       intérprete con las dependencias de backend/requirements.txt (por omisión `python`)
const crypto = require('crypto');
const http = require('http');
const fs = require('fs');
const path = require('path');
const { execSync, spawn } = require('child_process');
const puppeteer = require('puppeteer-core');

const REPO = path.resolve(__dirname, '..', '..');
const ROOT = path.join(REPO, 'frontend');
const SALIDA = path.join(REPO, 'tests', '_salida');   // capturas, imágenes generadas y registros de las pruebas: dentro del repositorio y fuera de git (.gitignore)
const PROJECT = 'regina-valentina-app';
const API_KEY = 'AIzaSyBLFAnOOc51GdRHoCMUyUO_SmuR8Vnen24';   // clave web pública (la misma del frontend)
const BUCKET = 'regina-valentina-app.firebasestorage.app';
const FS_BASE = `https://firestore.googleapis.com/v1/projects/${PROJECT}/databases/(default)/documents`;
const PY = process.env.PYTHON || 'python';
const SHIM = path.join(__dirname, 'serve_test_backend.py');

function findBrowser() {
    const candidates = [process.env.CHROME_PATH,
        'C:/Program Files/Google/Chrome/Application/chrome.exe',
        'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
        '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
        '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'].filter(Boolean);
    const found = candidates.find(p => fs.existsSync(p));
    if (!found) throw new Error('No encontré Chrome: define CHROME_PATH con la ruta del ejecutable.');
    return found;
}

const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css',
                '.png': 'image/png', '.jpg': 'image/jpeg', '.svg': 'image/svg+xml', '.ico': 'image/x-icon',
                '.json': 'application/json', '.webmanifest': 'application/manifest+json' };

function startServer(fixedPort = 0) {
    return new Promise((resolve) => {
        const server = http.createServer((req, res) => {
            let p = decodeURIComponent(new URL(req.url, 'http://x').pathname);
            if (p === '/') p = '/index.html';
            const file = path.normalize(path.join(ROOT, p));
            if (!file.startsWith(path.normalize(ROOT))) { res.writeHead(403); res.end(); return; }
            fs.readFile(file, (err, data) => {
                if (err) { res.writeHead(404); res.end('404'); return; }
                res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream' });
                res.end(data);
            });
        });
        server.listen(fixedPort, '127.0.0.1', () => resolve({ server, port: server.address().port }));
    });
}

/** Token de acceso de gcloud que se RENUEVA SOLO. Un token dura 1 hora y el que gcloud tiene guardado puede estar casi vencido cuando
 *  arranca la prueba: una corrida larga (el E2E dura ~7 min) que cruza esa caducidad empieza a recibir 401 y su limpieza no puede borrar lo
 *  que creó (2026-12-08: quedaron 24 reportes de prueba visibles en el feed público). Se usa como texto (`Bearer ${token}`): cada
 *  conversión a cadena vuelve a pedirle el token a gcloud si el que tiene pasa de 60 s (gcloud devuelve el guardado mientras le quede vida
 *  y renueva el suyo antes de que caduque). */
class TokenGcloud {
    constructor() { this._valor = null; this._pedido = 0; }
    toString() {
        if (!this._valor || Date.now() - this._pedido > 60000) {
            this._valor = execSync('gcloud auth print-access-token', { encoding: 'utf8', shell: true, stdio: ['ignore', 'pipe', 'pipe'] }).trim();
            this._pedido = Date.now();
        }
        return this._valor;
    }
    valueOf() { return this.toString(); }
    [Symbol.toPrimitive]() { return this.toString(); }
}
function gcloudToken() {
    const token = new TokenGcloud();
    token.toString();   // falla aquí, al arrancar, si gcloud no tiene sesión
    return token;
}

async function fsRequest(method, urlPath, body, token) {
    const res = await fetch(`${FS_BASE}${urlPath}`, {
        method,
        headers: { Authorization: `Bearer ${token}`, 'x-goog-user-project': PROJECT, 'Content-Type': 'application/json' },
        body: body ? JSON.stringify(body) : undefined,
    });
    const text = await res.text();
    if (!res.ok && !(method === 'DELETE' && res.status === 404)) throw new Error(`${method} ${urlPath} -> ${res.status} ${text.slice(0, 300)}`);
    return text ? JSON.parse(text) : {};
}

const S = (v) => ({ stringValue: v });
const B = (v) => ({ booleanValue: v });

/** Crea un reporte de prueba directamente (credenciales de administración: no pasa por las reglas). */
async function createReport(token, id, f) {
    const fields = {
        id: S(id),
        nombre_mascota: S(f.nombre), especie: S(f.especie), estado: S(f.estado), zona: S(f.zona),
        descripcion: S(f.descripcion || 'Descripción de prueba'), contacto: S(f.contacto),
        foto_url: f.foto_url ? S(f.foto_url) : { nullValue: null },
        publicado_por_uid: S(f.uid || 'zz_test_uid'), publicado_por_nombre: S('Prueba Automática'),
        fecha: { timestampValue: new Date(Date.now() - (f.minutosAtras || 0) * 60000).toISOString() },
        fecha_iso: S(new Date().toISOString()),
        activo: B(f.activo !== false), estado_moderacion: S(f.moderacion || 'publicado'),
        motivo_ia: f.motivo_ia ? S(f.motivo_ia) : { nullValue: null }, aprobado: B(!f.moderacion || f.moderacion === 'publicado'), moderado: B(true),
    };
    for (const [k, v] of Object.entries(f.extra || {})) {
        fields[k] = typeof v === 'number' ? { integerValue: String(v) } : typeof v === 'boolean' ? B(v) : S(String(v));
    }
    await fsRequest('POST', `/red_rescate?documentId=${id}`, { fields }, token);
}

async function deleteReport(token, id) { await fsRequest('DELETE', `/red_rescate/${id}`, null, token); }

/** Lista los ids de documentos de red_rescate (para verificar que no quede nada de la prueba). */
async function listReportIds(token) {
    const out = [];
    let pageToken = '';
    do {
        const r = await fsRequest('GET', `/red_rescate?pageSize=100${pageToken ? `&pageToken=${pageToken}` : ''}`, null, token);
        (r.documents || []).forEach(d => out.push(d.name.split('/').pop()));
        pageToken = r.nextPageToken || '';
    } while (pageToken);
    return out;
}

async function identityPost(endpoint, body) {
    const res = await fetch(`https://identitytoolkit.googleapis.com/v1/${endpoint}?key=${API_KEY}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    const j = await res.json();
    if (!res.ok) throw new Error(`${endpoint} -> ${res.status} ${JSON.stringify(j).slice(0, 300)}`);
    return j;
}

/** Usuario desechable de correo y contraseña (el proveedor ya estaba habilitado). */
async function createThrowawayUser(prefix = 'zz-test') {
    const tag = Math.random().toString(16).slice(2, 10);
    const email = `${prefix}-${tag}@example.com`;
    const password = `Zz-${tag}-${Date.now()}`;
    let lastErr;
    for (let n = 0; n < 4; n++) {   // Auth devuelve a veces un 503 transitorio
        try {
            const r = await identityPost('accounts:signUp', { email, password, returnSecureToken: true });
            return { email, password, idToken: r.idToken, uid: r.localId };
        } catch (err) { lastErr = err; await new Promise(r => setTimeout(r, 1500 * (n + 1))); }
    }
    throw lastErr;
}

async function deleteThrowawayUser(user) {
    // El propio usuario se borra con su idToken (sin credenciales de administración)
    const fresh = await identityPost('accounts:signInWithPassword', { email: user.email, password: user.password, returnSecureToken: true });
    await identityPost('accounts:delete', { idToken: fresh.idToken });
}

async function launch() {
    return puppeteer.launch({
        executablePath: findBrowser(),
        headless: true,
        args: ['--no-first-run', '--no-default-browser-check', '--disable-features=Translate', '--lang=es-MX'],
        defaultViewport: { width: 1280, height: 900 },
    });
}

/** Registro de resultados con salida compacta */
function makeReporter() {
    const results = [];
    return {
        check(name, ok, detail = '') {
            results.push({ name, ok: !!ok, detail });
            console.log(`${ok ? '  OK ' : ' FALLA'}  ${name}${ok || !detail ? '' : `  → ${detail}`}`);
        },
        section(title) { console.log(`\n── ${title}`); },
        summary() {
            const bad = results.filter(r => !r.ok);
            console.log(`\n${results.length - bad.length}/${results.length} verificaciones correctas`);
            if (bad.length) { console.log('FALLARON:'); bad.forEach(b => console.log(`  - ${b.name}${b.detail ? ` → ${b.detail}` : ''}`)); }
            return bad.length === 0;
        },
    };
}

const sleep = (ms) => new Promise(r => setTimeout(r, ms));

/** Marca el correo del usuario como verificado (administración de Auth) para que su ID token traiga email_verified=true. */
async function markEmailVerified(user, oauthToken) {
    const res = await fetch(`https://identitytoolkit.googleapis.com/v1/projects/${PROJECT}/accounts:update`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${oauthToken}`, 'x-goog-user-project': PROJECT, 'Content-Type': 'application/json' },
        body: JSON.stringify({ localId: user.uid, emailVerified: true }),
    });
    if (!res.ok) throw new Error(`accounts:update -> ${res.status}`);
}

function fromFs(v) {
    if (v === undefined) return undefined;
    if ('stringValue' in v) return v.stringValue;
    if ('booleanValue' in v) return v.booleanValue;
    if ('integerValue' in v) return Number(v.integerValue);
    if ('timestampValue' in v) return { timestamp: v.timestampValue };
    if ('nullValue' in v) return null;
    if ('mapValue' in v) return Object.fromEntries(Object.entries(v.mapValue.fields || {}).map(([k, x]) => [k, fromFs(x)]));
    return v;
}

/** Documento de red_rescate como objeto plano, o null si no existe. Incluye __updateTime. */
async function getReport(token, id) {
    const res = await fetch(`${FS_BASE}/red_rescate/${id}`, { headers: { Authorization: `Bearer ${token}`, 'x-goog-user-project': PROJECT } });
    if (res.status === 404) return null;
    if (!res.ok) throw new Error(`getReport ${id} -> ${res.status}`);
    const d = await res.json();
    const out = { __updateTime: d.updateTime };
    for (const [k, v] of Object.entries(d.fields || {})) out[k] = fromFs(v);
    return out;
}

/** Todos los documentos de red_rescate con su updateTime (para comprobar que los reales no se tocaron). */
async function listReportsFull(token) {
    const out = [];
    let pageToken = '';
    do {
        const r = await fsRequest('GET', `/red_rescate?pageSize=100${pageToken ? `&pageToken=${pageToken}` : ''}`, null, token);
        for (const d of (r.documents || [])) {
            const o = { __id: d.name.split('/').pop(), __updateTime: d.updateTime };
            for (const [k, v] of Object.entries(d.fields || {})) o[k] = fromFs(v);
            out.push(o);
        }
        pageToken = r.nextPageToken || '';
    } while (pageToken);
    return out;
}

async function storageRequest(method, urlPath, token) {
    const res = await fetch(`https://storage.googleapis.com/storage/v1/b/${BUCKET}${urlPath}`, {
        method, headers: { Authorization: `Bearer ${token}`, 'x-goog-user-project': PROJECT },
    });
    if (!res.ok && !(method === 'DELETE' && res.status === 404)) throw new Error(`storage ${method} ${urlPath} -> ${res.status}`);
    return method === 'DELETE' ? {} : res.json();
}

/** Nombres de objetos de Storage con un prefijo (p. ej. red_rescate/<idDelReporte>-). */
async function listObjects(token, prefix) {
    const r = await storageRequest('GET', `/o?prefix=${encodeURIComponent(prefix)}&fields=items(name,contentType,size)`, token);
    return (r.items || []).map(i => i.name);
}
async function objectInfo(token, name) {
    const res = await fetch(`https://storage.googleapis.com/storage/v1/b/${BUCKET}/o/${encodeURIComponent(name)}`, { headers: { Authorization: `Bearer ${token}`, 'x-goog-user-project': PROJECT } });
    return res.ok ? res.json() : null;
}
async function deleteObject(token, name) { await storageRequest('DELETE', `/o/${encodeURIComponent(name)}`, token); }

/** Nombre del objeto al que apunta una foto_url de Firebase Storage (o null). */
function objectOfUrl(url) {
    const m = /\/o\/([^?]+)/.exec(String(url || ''));
    return m ? decodeURIComponent(m[1]) : null;
}

/** Arranca el backend real (backend/app.py) en 127.0.0.1:5000 con Firestore/Storage/Auth reales y las IA simuladas. */
async function startBackend(extraEnv = {}) {
    const logPath = path.join(SALIDA, 'backend_shim.log');
    fs.mkdirSync(path.dirname(logPath), { recursive: true });
    const logFd = fs.openSync(logPath, 'w');
    const child = spawn(PY, ['-I', '-X', 'utf8', SHIM], { env: { ...process.env, ...extraEnv }, stdio: ['ignore', logFd, logFd] });
    child.on('exit', (code) => { child._exited = code; });
    for (let i = 0; i < 120; i++) {
        if (child._exited !== undefined) throw new Error('el backend de prueba terminó con código ' + child._exited + ' (ver ' + logPath + ')');
        try {
            const r = await fetch('http://127.0.0.1:5000/');
            if (r.ok) return { child, logPath };
        } catch { /* aún no arranca */ }
        await new Promise(r => setTimeout(r, 500));
    }
    child.kill();
    throw new Error('el backend de prueba no respondió en 60 s (ver ' + logPath + ')');
}
function stopBackend(handle) { try { handle && handle.child && handle.child.kill(); } catch { /* ya terminó */ } }

/** Vacía una colección de prueba (solo con prefijo zz_test_) y devuelve cuántos documentos borró. */
async function wipeTestCollection(token, name) {
    if (!/^zz_test_[0-9a-f]{6}_[a-z]+$/.test(name)) throw new Error('colección no permitida: ' + name);
    let n = 0, pageToken = '';
    do {
        const r = await fsRequest('GET', `/${name}?pageSize=100${pageToken ? `&pageToken=${pageToken}` : ''}`, null, token);
        for (const d of (r.documents || [])) {
            // subcolecciones conocidas (denunciantes) primero
            try {
                const sub = await fsRequest('GET', `/${name}/${d.name.split('/').pop()}/denunciantes?pageSize=100`, null, token);
                for (const s of (sub.documents || [])) { await fsRequest('DELETE', `/${name}/${d.name.split('/').pop()}/denunciantes/${s.name.split('/').pop()}`, null, token); }
            } catch { /* sin subcolección */ }
            await fsRequest('DELETE', `/${name}/${d.name.split('/').pop()}`, null, token); n++;
        }
        pageToken = r.nextPageToken || '';
    } while (pageToken);
    return n;
}


// ═══ Ayudantes de producción (los usan run_prod_smoke.js y run_prod_ui.js) ═══
// ── Firestore (administración, con las credenciales de gcloud) ──
function plainDoc(fields) {
    const conv = (v) => {
        if (v === undefined) return undefined;
        const [k] = Object.keys(v);
        if (k === 'stringValue' || k === 'booleanValue' || k === 'timestampValue') return v[k];
        if (k === 'integerValue') return Number(v[k]);
        if (k === 'doubleValue') return v[k];
        if (k === 'nullValue') return null;
        if (k === 'arrayValue') return (v[k].values || []).map(conv);
        if (k === 'mapValue') return plainDoc(v[k].fields || {});
        return v;
    };
    const o = {};
    for (const [k, v] of Object.entries(fields || {})) o[k] = conv(v);
    return o;
}
async function fsDoc(adminToken, col, id) {
    const res = await fetch(`${FS_BASE}/${col}/${id}`, { headers: { Authorization: `Bearer ${adminToken}`, 'x-goog-user-project': PROJECT } });
    if (res.status !== 200) return { status: res.status, doc: null };
    const d = await res.json();
    return { status: 200, doc: plainDoc(d.fields), updateTime: d.updateTime };
}
// Lectura SIN sesión (como cualquier visitante del feed): la evalúan las reglas de Firestore
async function fsAnon(id) {
    const res = await fetch(`${FS_BASE}/red_rescate/${id}?key=${API_KEY}`);
    return { status: res.status };
}
async function publicFeedIds() {
    const res = await fetch(`https://firestore.googleapis.com/v1/projects/${PROJECT}/databases/(default)/documents:runQuery?key=${API_KEY}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ structuredQuery: {
            from: [{ collectionId: 'red_rescate' }],
            where: { compositeFilter: { op: 'AND', filters: [
                { fieldFilter: { field: { fieldPath: 'activo' }, op: 'EQUAL', value: { booleanValue: true } } },
                { fieldFilter: { field: { fieldPath: 'estado_moderacion' }, op: 'EQUAL', value: { stringValue: 'publicado' } } }] } },
            orderBy: [{ field: { fieldPath: 'fecha' }, direction: 'DESCENDING' }], limit: 120 } }),
    });
    if (res.status !== 200) return { status: res.status, ids: [] };
    return { status: 200, ids: (await res.json()).filter(x => x.document).map(x => x.document.name.split('/').pop()) };
}
async function listIds(adminToken, col) {
    const out = []; let pageToken = '';
    do {
        const r = await fsRequest('GET', `/${col}?pageSize=300${pageToken ? `&pageToken=${pageToken}` : ''}`, null, adminToken);
        (r.documents || []).forEach(d => out.push(d.name.split('/').pop()));
        pageToken = r.nextPageToken || '';
    } while (pageToken);
    return out;
}

// ── Usuarios desechables ──
async function adminIdentity(pathName, body, adminToken) {
    const res = await fetch(`https://identitytoolkit.googleapis.com/v1/projects/${PROJECT}/${pathName}`, {
        method: 'POST', headers: { Authorization: `Bearer ${adminToken}`, 'x-goog-user-project': PROJECT, 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const text = await res.text();
    return { status: res.status, json: (() => { try { return JSON.parse(text); } catch { return null; } })() };
}
/** Usuario con el proveedor google.com vinculado y correo verificado (su ID token trae firebase.identities['google.com']). */
async function createGoogleUser(adminToken, label) {
    const t = crypto.randomBytes(4).toString('hex');
    const uid = `zzgsmoke${t}`, email = `zz-g${label}-${t}@example.com`, password = `Zz-${t}-${Date.now()}`;
    const signerKey = crypto.randomBytes(16);
    const hash = crypto.createHmac('sha256', signerKey).update(password).digest();
    const r = await adminIdentity('accounts:batchCreate', {
        hashAlgorithm: 'HMAC_SHA256', signerKey: signerKey.toString('base64'),
        users: [{ localId: uid, email, emailVerified: true, displayName: `Humo ${label}`, passwordHash: hash.toString('base64'),
                  providerUserInfo: [{ providerId: 'google.com', rawId: `${Date.now()}${t}`, email, displayName: `Humo ${label}` }] }] }, adminToken);
    if (r.status !== 200 || (r.json && r.json.error && r.json.error.length)) throw new Error('no se pudo crear el usuario con Google: ' + r.status);
    const s = await identityPost('accounts:signInWithPassword', { email, password, returnSecureToken: true });
    return { uid, email, password, idToken: s.idToken, google: true };
}
async function deleteGoogleUser(adminToken, user) { return adminIdentity('accounts:delete', { localId: user.uid }, adminToken); }

/** Crea (una sola vez; no pisa lo que ya existe) las imágenes de prueba dentro de `dir`: en el repositorio no hay binarios.
 *  Se dibujan en un canvas de Chrome. Las "de celular" llevan ruido para que pesen como una foto de verdad. */
async function ensureFixtures(browser, dir) {
    fs.mkdirSync(dir, { recursive: true });
    const has = (n) => fs.existsSync(path.join(dir, n));
    const put = (n, data) => { if (!has(n)) fs.writeFileSync(path.join(dir, n), data); };
    const p = await browser.newPage();
    try {
        for (const [nombre, c1, c2, e] of [['foto1', '#1a237e', '#4fc3f7', '🐶'], ['foto2', '#e65100', '#ffd54f', '🐱']]) {
            if (['png', 'jpg', 'webp'].every(x => has(`${nombre}.${x}`))) continue;
            const urls = await p.evaluate((a, b, emoji) => {
                const cv = document.createElement('canvas'); cv.width = 320; cv.height = 240;
                const g = cv.getContext('2d'); const grad = g.createLinearGradient(0, 0, 320, 240);
                grad.addColorStop(0, a); grad.addColorStop(1, b); g.fillStyle = grad; g.fillRect(0, 0, 320, 240);
                g.font = '120px sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(emoji, 160, 125);
                return { png: cv.toDataURL('image/png'), jpg: cv.toDataURL('image/jpeg', 0.85), webp: cv.toDataURL('image/webp', 0.85) };
            }, c1, c2, e);
            for (const [ext, data] of Object.entries(urls)) fs.writeFileSync(path.join(dir, `${nombre}.${ext}`), Buffer.from(data.split(',')[1], 'base64'));
        }
        const faltan = ['grande.jpg', 'gigante.png', 'transparente.png'].filter(n => !has(n));
        for (const nombre of faltan) {
            const b64 = await p.evaluate(async (nombre) => {
                const dibujar = (w, h, ruido, transparente) => {
                    const cv = document.createElement('canvas'); cv.width = w; cv.height = h;
                    const g = cv.getContext('2d');
                    if (transparente) {   // un círculo rojo sobre fondo TRANSPARENTE
                        g.fillStyle = '#d32f2f'; g.beginPath(); g.arc(w / 2, h / 2, h / 3, 0, 7); g.fill();
                    } else {
                        const grad = g.createLinearGradient(0, 0, w, h); grad.addColorStop(0, '#2e7d32'); grad.addColorStop(1, '#ffb300');
                        g.fillStyle = grad; g.fillRect(0, 0, w, h);
                        for (let i = 0; i < 160; i++) {
                            g.fillStyle = `hsl(${(i * 37) % 360} 70% 55% / .55)`; g.beginPath();
                            g.arc(Math.random() * w, Math.random() * h, 20 + Math.random() * (w / 12), 0, 7); g.fill();
                        }
                    }
                    if (ruido) {
                        const im = g.getImageData(0, 0, w, h), d = im.data;
                        for (let i = 0; i < d.length; i += 4) { const n = (Math.random() - 0.5) * ruido; d[i] += n; d[i + 1] += n; d[i + 2] += n; }
                        g.putImageData(im, 0, 0);
                    }
                    return cv;
                };
                const cv = nombre === 'grande.jpg' ? dibujar(4000, 3000, 40) : nombre === 'gigante.png' ? dibujar(2400, 1800, 255) : dibujar(1600, 1200, 0, true);
                const blob = await new Promise(r => cv.toBlob(r, nombre.endsWith('.jpg') ? 'image/jpeg' : 'image/png', 0.92));
                const buf = new Uint8Array(await blob.arrayBuffer());
                let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
                return btoa(bin);
            }, nombre);
            fs.writeFileSync(path.join(dir, nombre), Buffer.from(b64, 'base64'));
        }
    } finally { await p.close(); }
    put('celular.heic', Buffer.from('....ftypheic....'));
    put('notas.txt', 'no soy una imagen');
    if (!has('enorme.png')) {   // más de 8 MB y NO decodificable: el navegador no puede aligerarla
        const grande = Buffer.alloc(8 * 1024 * 1024 + 4096, 7); Buffer.from([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]).copy(grande);
        fs.writeFileSync(path.join(dir, 'enorme.png'), grande);
    }
    // GIF de verdad animado: DOS cuadros de 1×1 px (negro y luego blanco). La Red solo acepta fotos fijas porque la IA mira el primer cuadro.
    put('animado.gif', Buffer.from('R0lGODlhAQABAIAAAAAAAP///yH5BAAKAAAALAAAAAABAAEAAAICRAEAIfkEAAoAAAAsAAAAAAEAAQAAAgJMAQA7', 'base64'));
}

/** Foto REAL de un gato para probar la moderación con IA de verdad (las dibujadas en canvas no sirven: la IA las juzga como lo que
 *  son). Se descarga una vez de Wikimedia Commons ("Cat November 2010-1a.jpg", Alvesgaspar, CC BY-SA 3.0) a `dir`: solo se usa como
 *  entrada de prueba, no se redistribuye. Devuelve las rutas {original, aligerada, png, webp} o null si no hay red. */
async function ensureRealPhotos(browser, dir) {
    fs.mkdirSync(dir, { recursive: true });
    const base = 'https://upload.wikimedia.org/wikipedia/commons';
    const bajar = async (url, nombre) => {
        const ruta = path.join(dir, nombre);
        if (fs.existsSync(ruta) && fs.statSync(ruta).size > 10000) return ruta;
        const r = await fetch(url, { headers: { 'User-Agent': 'ReginaValentinaTests/1.0 (pruebas automaticas)' } });
        const buf = Buffer.from(await r.arrayBuffer());
        if (!r.ok || buf[0] !== 0xFF || buf[1] !== 0xD8) throw new Error(`descarga de ${nombre} -> HTTP ${r.status}`);
        fs.writeFileSync(ruta, buf);
        return ruta;
    };
    try {
        const original = await bajar(`${base}/4/4d/Cat_November_2010-1a.jpg`, 'gato.jpg');
        const aligerada = await bajar(`${base}/thumb/4/4d/Cat_November_2010-1a.jpg/960px-Cat_November_2010-1a.jpg`, 'gato_960.jpg');
        const out = { original, aligerada, chica: path.join(dir, 'gato_chico.jpg'), png: path.join(dir, 'gato_960.png'), webp: path.join(dir, 'gato_960.webp') };
        if (!fs.existsSync(out.chica)) {   // el mismo gato en pequeño (lado mayor 480 px, JPEG 0.8): pesa ~30-40 KB, como la foto del reporte original
            const p = await browser.newPage();
            try {
                const b64 = await p.evaluate(async (b64) => {
                    const img = new Image(); img.src = 'data:image/jpeg;base64,' + b64; await img.decode();
                    const k = 480 / Math.max(img.naturalWidth, img.naturalHeight);
                    const cv = document.createElement('canvas'); cv.width = Math.round(img.naturalWidth * k); cv.height = Math.round(img.naturalHeight * k);
                    cv.getContext('2d').drawImage(img, 0, 0, cv.width, cv.height);
                    return cv.toDataURL('image/jpeg', 0.8).split(',')[1];
                }, fs.readFileSync(aligerada).toString('base64'));
                fs.writeFileSync(out.chica, Buffer.from(b64, 'base64'));
            } finally { await p.close(); }
        }
        if (!fs.existsSync(out.png) || !fs.existsSync(out.webp)) {   // el mismo gato en PNG y WEBP (para probar esos formatos con IA real)
            const p = await browser.newPage();
            try {
                const datos = await p.evaluate(async (b64) => {
                    const img = new Image(); img.src = 'data:image/jpeg;base64,' + b64; await img.decode();
                    const cv = document.createElement('canvas'); cv.width = img.naturalWidth; cv.height = img.naturalHeight; cv.getContext('2d').drawImage(img, 0, 0);
                    return { png: cv.toDataURL('image/png'), webp: cv.toDataURL('image/webp', 0.85) };
                }, fs.readFileSync(aligerada).toString('base64'));
                fs.writeFileSync(out.png, Buffer.from(datos.png.split(',')[1], 'base64'));
                fs.writeFileSync(out.webp, Buffer.from(datos.webp.split(',')[1], 'base64'));
            } finally { await p.close(); }
        }
        return out;
    } catch (err) {
        console.log('   (no pude obtener la foto real de prueba: ' + err.message + ')');
        return null;
    }
}

module.exports = { startServer, gcloudToken, createReport, deleteReport, listReportIds, createThrowawayUser, deleteThrowawayUser,
                   launch, makeReporter, sleep, PROJECT, REPO, ROOT, SALIDA, BUCKET, markEmailVerified, getReport, listReportsFull,
                   listObjects, objectInfo, deleteObject, objectOfUrl, startBackend, stopBackend, wipeTestCollection, fsRequest, fromFs,
                   ensureFixtures, ensureRealPhotos, plainDoc, fsDoc, fsAnon, publicFeedIds, listIds, adminIdentity, createGoogleUser, deleteGoogleUser };
