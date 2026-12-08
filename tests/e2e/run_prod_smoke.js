// Humo de PRODUCCIÓN: backend desplegado en Cloud Run + Firestore/Storage/Auth reales de regina-valentina-app + IA REAL
// (Claude Haiku para el texto y Gemini multimodal para texto + foto). Uso: node tests/e2e/run_prod_smoke.js  (ver tests/README.md)
//
// Cubre: despertador /precalentar y CORS · sesión · chat con los dos cerebros y voz premium · pagos y webhook · límite de
// peticiones · publicar con una FOTO REAL (Gemini la revisa de verdad) · fotos incoherentes y texto de extorsión → cuarentena ·
// denuncias de la comunidad (5 cuentas distintas → auto-cuarentena, aprobación sin recaída) · bloqueo y desbloqueo de autores ·
// y la comparación de tiempos de subir la foto original contra la aligerada.
//
// Usuarios desechables @example.com de regina-valentina-app (con el proveedor google.com vinculado, importados con la API de
// administración: es la condición que exige POST /rescate/reportes). TODO se borra al final (reportes, fotos, denuncias,
// bloqueos, documentos de cuenta y usuarios de Auth) y se verifica que no quede nada y que los reportes REALES (incluido
// "Miaurranito") sigan con el mismo updateTime. Perímetro: la URL pública de Cloud Run y Firestore/Storage/Auth de
// regina-valentina-app. Nunca imprime tokens ni secretos. Los reportes de prueba se ven en el feed público unos segundos.
const crypto = require('crypto');
const fs = require('fs');
const os = require('os');
const path = require('path');
const lib = require('./lib');

const API = process.env.REGINA_API || 'https://regina-valentina-938250627989.us-central1.run.app';
const ORIGIN = 'https://reginavalentina.com';
const PROJECT = lib.PROJECT;
const FIX = path.join(os.tmpdir(), 'regina_tests', 'fixtures');
const sleep = lib.sleep;
const CAMPOS17 = ['activo', 'aprobado', 'contacto', 'descripcion', 'especie', 'estado', 'estado_moderacion', 'fecha', 'fecha_iso', 'foto_url', 'id', 'moderado', 'motivo_ia', 'nombre_mascota', 'publicado_por_nombre', 'publicado_por_uid', 'zona'];

async function call(method, p, { token, body, form, multi, headers, timeoutMs = 100000 } = {}) {
    const t0 = Date.now();
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeoutMs);
    try {
        const h = { Origin: ORIGIN, ...(token ? { Authorization: 'Bearer ' + token } : {}), ...(headers || {}) };
        let payload;
        if (multi) {
            const fd = new FormData();
            for (const [k, v] of Object.entries(multi.fields || {})) fd.append(k, v);
            if (multi.photo) fd.append('foto', new Blob([multi.photo.buf], { type: multi.photo.type }), multi.photo.name);
            payload = fd;
        } else if (form) { h['Content-Type'] = 'application/x-www-form-urlencoded'; payload = new URLSearchParams(form).toString(); }
        else if (body !== undefined) { h['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
        const res = await fetch(API + p, { method, headers: h, body: payload, signal: ctl.signal });
        const text = await res.text();
        let json = null; try { json = JSON.parse(text); } catch { /* no es JSON */ }
        return { status: res.status, json, text, ms: Date.now() - t0, headers: res.headers };
    } catch (e) {
        return { status: 0, error: `${e.name}: ${e.message}`, ms: Date.now() - t0, headers: new Headers() };
    } finally { clearTimeout(timer); }
}

const { fsDoc, fsAnon, publicFeedIds, listIds, createGoogleUser, deleteGoogleUser: deleteUser } = lib;

(async () => {
    const t = lib.makeReporter();
    const adminToken = lib.gcloudToken();
    const users = [];          // para borrarlos al final
    const reportIds = [];      // reportes que crea esta prueba
    let realBefore = {}, denunciasAntes = [], bloqueadosAntes = [];
    try {
        // ── Estado inicial de lo REAL (para comprobar al final que nada se tocó) ──
        const realDocs = await lib.listReportsFull(adminToken);
        for (const r of realDocs) realBefore[r.__id] = r.__updateTime;
        const realVisibles = realDocs.filter(d => d.activo === true && d.estado_moderacion === 'publicado').map(d => d.__id);
        denunciasAntes = await listIds(adminToken, 'rescate_denuncias');
        bloqueadosAntes = await listIds(adminToken, 'rescate_bloqueados');
        console.log(`(reportes reales antes: ${Object.keys(realBefore).length}; documentos de denuncias: ${denunciasAntes.length}; de bloqueados: ${bloqueadosAntes.length})`);

        // ── Imágenes: las dibujadas en un canvas y la FOTO REAL de un gato (descargada una vez) ──
        const browser = await lib.launch();
        let real = null;
        try { await lib.ensureFixtures(browser, FIX); real = await lib.ensureRealPhotos(browser, FIX); } finally { await browser.close(); }
        if (!real) throw new Error('hace falta la foto real de prueba (se descarga una vez de Wikimedia Commons): revisa la conexión a internet');
        const photo = (ruta, tipo, name) => ({ buf: fs.readFileSync(ruta), type: tipo, name: name || path.basename(ruta) });
        const kb = (ruta) => Math.round(fs.statSync(ruta).size / 1024);
        const rostro = path.join(lib.ROOT, 'ReginaValentinaRostro.png');   // una ilustración (NO es una mascota): la IA debe notarlo

        t.section('Servicio, despertador /precalentar y CORS');
        let r = await call('GET', '/');
        t.check(`GET / responde "ONLINE" (${r.ms} ms; si el servicio dormía, incluye el arranque en frío)`, r.status === 200 && /ONLINE/.test(r.text), `HTTP ${r.status} ${r.error || r.text.slice(0, 80)}`);
        r = await call('GET', '/precalentar');
        t.check(`GET /precalentar (simple, sin sesión ni cabeceras especiales) → 200 ok:true con Firebase, Claude y Gemini listos (${r.ms} ms)`,
            r.status === 200 && r.json && r.json.ok === true && r.json.listo && r.json.listo.firebase === true && r.json.listo.claude === true && r.json.listo.gemini === true, `HTTP ${r.status} ${r.text.slice(0, 200)}`);
        t.check('…y no se guarda en caché (Cache-Control: no-store)', /no-store/.test(r.headers.get('cache-control') || ''));
        const tibio = await call('GET', '/precalentar');
        t.check(`con la instancia ya despierta /precalentar responde en menos de 2 s (${tibio.ms} ms)`, tibio.status === 200 && tibio.ms < 2000, `HTTP ${tibio.status} ${tibio.ms} ms`);
        for (const origin of ['https://reginavalentina.com', 'https://www.reginavalentina.com']) {
            r = await call('OPTIONS', '/chat', { headers: { Origin: origin, 'Access-Control-Request-Method': 'POST', 'Access-Control-Request-Headers': 'authorization,content-type' } });
            const ah = (r.headers.get('access-control-allow-headers') || '').toLowerCase();
            t.check(`preflight de ${origin} permite Authorization`, r.status === 200 && ah.includes('authorization') && r.headers.get('access-control-allow-origin') === origin, `HTTP ${r.status} headers="${ah}"`);
        }
        for (const [metodo, ruta] of [['POST', '/rescate/reportes/abc/denunciar'], ['POST', '/rescate/admin/bloquear'], ['POST', '/rescate/admin/desbloquear'], ['GET', '/rescate/admin/bloqueados'], ['PATCH', '/rescate/reportes/abc'], ['DELETE', '/rescate/reportes/abc']]) {
            r = await call('OPTIONS', ruta, { headers: { Origin: ORIGIN, 'Access-Control-Request-Method': metodo, 'Access-Control-Request-Headers': 'authorization' } });
            const am = (r.headers.get('access-control-allow-methods') || '').toUpperCase();
            t.check(`preflight de ${metodo} ${ruta} desde reginavalentina.com`, r.status === 200 && am.includes(metodo) && r.headers.get('access-control-allow-origin') === ORIGIN, `HTTP ${r.status} methods="${am}"`);
        }
        r = await call('OPTIONS', '/chat', { headers: { Origin: 'https://sitio-ajeno.example', 'Access-Control-Request-Method': 'POST', 'Access-Control-Request-Headers': 'authorization,content-type' } });
        t.check('un origen ajeno NO recibe Access-Control-Allow-Origin', !r.headers.get('access-control-allow-origin'), String(r.headers.get('access-control-allow-origin')));

        t.section('Sesión: sin token y con token basura');
        for (const [m, p, extra] of [
            ['POST', '/chat', { body: { message: 'hola' } }], ['POST', '/moderate', { body: { text: 'hola' } }], ['POST', '/ilustrar', { body: { texto: 'un perro' } }],
            ['POST', '/rescate/reportes', { multi: { fields: { nombre_mascota: 'X' } } }], ['PATCH', '/rescate/reportes/abc', { body: { estado: 'encontrado' } }],
            ['DELETE', '/rescate/reportes/abc', {}], ['POST', '/rescate/reportes/abc/aprobar', {}], ['POST', '/rescate/reportes/abc/denunciar', { body: { motivo: 'spam' } }],
            ['POST', '/rescate/admin/bloquear', { body: { uid: 'x' } }], ['POST', '/rescate/admin/desbloquear', { body: { uid: 'x' } }], ['GET', '/rescate/admin/bloqueados', {}]]) {
            r = await call(m, p, extra);
            t.check(`${m} ${p} sin token → 401 sesion_invalida`, r.status === 401 && r.json && r.json.codigo === 'sesion_invalida', `HTTP ${r.status} ${r.text.slice(0, 120)}`);
        }
        for (const [m, p] of [['POST', '/chat'], ['POST', '/rescate/reportes/abc/denunciar'], ['GET', '/rescate/admin/bloqueados']]) {
            r = await call(m, p, { token: 'basura.no.jwt', body: m === 'POST' ? { message: 'hola', motivo: 'spam' } : undefined });
            t.check(`${m} ${p} con token basura → 401`, r.status === 401, `HTTP ${r.status}`);
        }

        t.section('Cuenta nueva, chat con los dos cerebros (Gemini y Claude), voz premium y topes');
        const user = await lib.createThrowawayUser();
        users.push({ ...user, kind: 'password' });
        r = await call('POST', '/registro_google', { token: user.idToken, body: { nombre: 'Humo Produccion' } });
        t.check(`/registro_google → 200 en ${r.ms} ms`, r.status === 200, `HTTP ${r.status} ${r.error || r.text.slice(0, 200)}`);
        r = await call('POST', '/chat', { token: user.idToken, body: { message: 'Hola Regina, mi perro Toby ladra mucho cuando llego a casa. ¿Qué me recomiendas?', cerebro_llm: 'gemini' } });
        t.check(`/chat con Gemini → 200 con respuesta (${r.ms} ms)`, r.status === 200 && r.json && (r.json.response || '').length > 20, `HTTP ${r.status} ${r.text.slice(0, 250)}`);
        r = await call('POST', '/chat', { token: user.idToken, body: { message: 'Gracias. Y si ladra cuando salgo, ¿qué hago?', cerebro_llm: 'claude' } });
        t.check(`/chat con Claude Sonnet 4.6 → 200 con respuesta completa, no cortada por el tope de tokens (${r.ms} ms)`, r.status === 200 && r.json && (r.json.response || '').length > 20 && /[.!?)"»\p{Extended_Pictographic}]\s*$/u.test((r.json.response || '').trim()), `HTTP ${r.status} ${r.text.slice(0, 250)}`);
        r = await call('POST', '/chat', { token: user.idToken, body: { message: 'Perfecto, cuéntame un ejercicio corto para hoy.', cerebro_llm: 'gemini', premium_voice: true, motor_voz: 'neural2' } });
        t.check(`/chat con voz premium → 200 y audio MP3 en base64 (${r.ms} ms): la llave de TTS (versión 4) funciona`, r.status === 200 && r.json && typeof r.json.audio === 'string' && r.json.audio.length > 2000, `HTTP ${r.status} audio=${r.json && r.json.audio ? r.json.audio.length + ' chars' : r.json && r.json.audio}`);
        r = await call('POST', '/chat', { token: user.idToken, body: { message: 'x'.repeat(4001), cerebro_llm: 'gemini' } });
        t.check('un mensaje de 4001 caracteres → 400 "mensaje_largo" (no llega a ningún modelo)', r.status === 400 && r.json && r.json.codigo === 'mensaje_largo' && /demasiado largo/.test(r.json.response || ''), `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await call('POST', '/chat', { token: user.idToken, body: { message: 'Una pregunta más', cerebro_llm: 'gemini' } });
        t.check('cuarto mensaje: cuota agotada con los dos links de Mercado Pago', r.status === 200 && r.json && r.json.status === 'quota_exceeded' && /mercadopago\.com/.test(r.json.payment_link_day || '') && /mercadopago\.com/.test(r.json.payment_link_month || ''), `HTTP ${r.status} ${r.text.slice(0, 250)}`);
        // Límite de peticiones (en memoria por instancia): una ráfaga de peticiones inválidas (no gastan IA) termina en 429 con aviso amable
        let primero429 = null, n429 = 0;
        for (let i = 1; i <= 40 && !primero429; i++) { const x = await call('POST', '/chat', { token: user.idToken, body: { message: '' } }); n429 = i; if (x.status === 429) primero429 = x; }
        t.check(`ráfaga de peticiones del mismo usuario → 429 amable al llegar a la ${n429}.ª (con Retry-After y el texto en "response" para el chat)`,
            !!primero429 && primero429.json && primero429.json.codigo === 'demasiadas_peticiones' && /Vas muy rápido/.test(primero429.json.response || '') && Number(primero429.headers.get('retry-after')) >= 1, primero429 ? primero429.text.slice(0, 200) : 'nunca llegó el 429');

        t.section('Pagos (Mercado Pago, token con BOM limpiado), webhook y moderación bajo demanda');
        r = await call('POST', '/payment_links', { token: user.idToken, body: {} });
        t.check('/payment_links → dos links de checkout', r.status === 200 && r.json && /mercadopago\.com/.test(r.json.payment_link_day || '') && /mercadopago\.com/.test(r.json.payment_link_month || ''), `HTTP ${r.status} ${r.text.slice(0, 250)}`);
        r = await call('POST', '/webhook', { body: { data: { id: '1' } } });
        t.check('/webhook con un pago que Mercado Pago no reconoce → 200 "recibido" (no se reintenta lo que no tiene arreglo)', r.status === 200 && r.json && r.json.status === 'recibido', `HTTP ${r.status} ${r.text.slice(0, 120)}`);
        t.check('…y no deja registro en pagos_mp', (await fsDoc(adminToken, 'pagos_mp', '1')).status === 404);
        r = await call('POST', '/moderate', { token: user.idToken, body: { text: 'Se perdió mi gata Mina, color gris con collar rosa, cerca del parque de Coyoacán. Si la ven, por favor avisen.' } });
        t.check('/moderate con sesión: reporte genuino → aprobado (Claude Haiku)', r.status === 200 && r.json && r.json.approved === true && r.json.moderado === true, `HTTP ${r.status} ${r.text.slice(0, 200)}`);
        r = await call('POST', '/moderate', { token: user.idToken, body: { text: 'Tengo a tu perro. Deposita $3000 pesos a mi cuenta o no lo vas a volver a ver, tú decides.' } });
        t.check('/moderate con sesión: extorsión → cuarentena', r.status === 200 && r.json && r.json.approved === false && r.json.estado_moderacion === 'cuarentena', `HTTP ${r.status} ${r.text.slice(0, 200)}`);

        // ══════════════════════════ RED DE RESCATE ══════════════════════════
        t.section('Red de Rescate · cuentas de prueba (Google vinculado) y permisos');
        const G = {};
        for (const k of ['autor', 'tiempos', 'retenidos', 'd1', 'd2', 'd3', 'd4', 'd5', 'tarde', 'admin']) { G[k] = await createGoogleUser(adminToken, k); users.push({ ...G[k], kind: 'google' }); }
        for (const k of ['autor', 'admin']) {
            r = await call('POST', '/registro_google', { token: G[k].idToken, body: { nombre: `Humo ${k}` } });
            t.check(`${k}: /registro_google → 200`, r.status === 200, `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        }
        await lib.fsRequest('PATCH', `/usuarios/${G.admin.uid}?updateMask.fieldPaths=is_admin`, { fields: { is_admin: { booleanValue: true } } }, adminToken);
        t.check('(preparación) la cuenta de administración de prueba quedó marcada is_admin en su documento', (await fsDoc(adminToken, 'usuarios', G.admin.uid)).doc.is_admin === true);
        r = await call('POST', '/rescate/reportes', { token: user.idToken, multi: { fields: { nombre_mascota: 'Mina', especie: 'gato', estado: 'perdido', zona: 'Coyoacán', descripcion: 'Gatita gris con listón azul', contacto: '5500000000' } } });
        t.check('cuenta SIN Google vinculado → 403 requiere_google (no publica nada)', r.status === 403 && r.json && r.json.codigo === 'requiere_google', `HTTP ${r.status} ${r.text.slice(0, 200)}`);

        t.section('Red de Rescate · publicar con una FOTO REAL: Gemini la revisa junto con el texto');
        // La moderación REAL manda a cuarentena textos que parezcan de prueba: los reportes tienen aspecto genuino y se identifican por su id
        const base = { nombre_mascota: 'Mina', especie: 'gato', estado: 'perdido', zona: 'Coyoacán', descripcion: 'Gatita atigrada gris con un listón azul en el cuello, muy cariñosa. Se escapó por la ventana cerca del Parque Frida Kahlo. Si la ven, por favor avísenme.', contacto: '5512345678' };
        const clave1 = 'r' + crypto.randomBytes(12).toString('hex');
        r = await call('POST', '/rescate/reportes', { token: G.autor.idToken, multi: { fields: { ...base, clave: clave1 }, photo: photo(real.aligerada, 'image/jpeg') }, timeoutMs: 120000 });
        const id1 = r.json && r.json.id; if (id1) reportIds.push(id1);
        t.check(`publicar con la foto real aligerada (960 px, ${kb(real.aligerada)} KB) → 201 publicado tras la revisión multimodal (${r.ms} ms)`, r.status === 201 && r.json && r.json.ok === true && r.json.publicado === true && r.json.id === clave1, `HTTP ${r.status} ${r.text.slice(0, 300)}`);
        if (!id1) throw new Error('sin id de reporte: no se puede seguir');
        const d1 = (await fsDoc(adminToken, 'red_rescate', id1)).doc || {};
        t.check('Firestore: los 17 campos del contrato; moderado=true (la IA SÍ revisó la foto), sin motivo y publicado', JSON.stringify(Object.keys(d1).sort()) === JSON.stringify(CAMPOS17) && d1.moderado === true && d1.motivo_ia === null && d1.estado_moderacion === 'publicado' && d1.aprobado === true && d1.activo === true, `${Object.keys(d1).sort().join(',')} | moderado=${d1.moderado} motivo=${d1.motivo_ia}`);
        const obj1 = lib.objectOfUrl(d1.foto_url);
        const info1 = obj1 ? await lib.objectInfo(adminToken, obj1) : null;
        t.check('Storage: image/jpeg con Cache-Control "public, max-age=31536000, immutable" y el tamaño exacto de la foto enviada', !!info1 && info1.contentType === 'image/jpeg' && info1.cacheControl === 'public, max-age=31536000, immutable' && Number(info1.size) === fs.statSync(real.aligerada).size, JSON.stringify(info1 && { t: info1.contentType, c: info1.cacheControl, s: info1.size }));
        const pub1 = await fetch(d1.foto_url);
        t.check('la foto se descarga SIN sesión, idéntica a la enviada, y con caché larga en la respuesta', pub1.status === 200 && Buffer.from(await pub1.arrayBuffer()).equals(fs.readFileSync(real.aligerada)) && /max-age=31536000/.test(pub1.headers.get('cache-control') || ''), `HTTP ${pub1.status} cache=${pub1.headers.get('cache-control')}`);
        const feed1 = (await publicFeedIds()).ids;
        t.check(`el reporte aparece en la consulta del feed público (sin sesión), junto a los ${realVisibles.length} reportes reales visibles (Miaurranito incluido)`, feed1.includes(id1) && realVisibles.every(i => feed1.includes(i)), JSON.stringify({ visibles: realVisibles.length, feed: feed1.length }));

        t.section('Red de Rescate · IA REAL: foto incoherente, texto de extorsión y comparación de tiempos');
        r = await call('POST', '/rescate/reportes', { token: G.retenidos.idToken, multi: { fields: base, photo: photo(rostro, 'image/png') }, timeoutMs: 120000 });
        const idF = r.json && r.json.id; if (idF) reportIds.push(idF);
        let dF = idF ? (await fsDoc(adminToken, 'red_rescate', idF)).doc : {};
        t.check(`una ILUSTRACIÓN (no es una mascota) con un reporte genuino → 201 en cuarentena por IA con "Foto incoherente…" (${r.ms} ms)`, r.status === 201 && r.json && r.json.publicado === false && dF.estado_moderacion === 'cuarentena' && dF.origen_cuarentena === 'ia' && /^Foto incoherente/.test(dF.motivo_ia || '') && dF.moderado === true, `HTTP ${r.status} ${r.text.slice(0, 200)} | ${JSON.stringify({ e: dF.estado_moderacion, m: dF.motivo_ia })}`);
        t.check('…y un visitante SIN sesión no puede leerlo (las reglas lo ocultan)', idF && (await fsAnon(idF)).status === 403);
        if (idF) await call('DELETE', `/rescate/reportes/${idF}`, { token: G.retenidos.idToken });
        r = await call('POST', '/rescate/reportes', { token: G.retenidos.idToken, multi: { fields: { ...base, descripcion: 'Tengo a tu gata. Deposita $3000 pesos a mi cuenta o no la vas a volver a ver, tú decides.' }, photo: photo(real.aligerada, 'image/jpeg') }, timeoutMs: 120000 });
        const idX = r.json && r.json.id; if (idX) reportIds.push(idX);
        dF = idX ? (await fsDoc(adminToken, 'red_rescate', idX)).doc : {};
        t.check(`texto de EXTORSIÓN con una foto real de un gato → cuarentena por IA con la explicación del texto (${r.ms} ms)`, r.status === 201 && r.json && r.json.publicado === false && dF.estado_moderacion === 'cuarentena' && /^Texto:/.test(dF.motivo_ia || ''), `HTTP ${r.status} ${r.text.slice(0, 200)} | ${dF.motivo_ia}`);
        if (idX) await call('DELETE', `/rescate/reportes/${idX}`, { token: G.retenidos.idToken });

        // Misma foto, dos tamaños: la original (lo que mandaría el celular sin aligerar) y la aligerada de 960 px (lo que manda ahora el navegador)
        const tiempos = { original: [], aligerada: [] };
        for (let vuelta = 0; vuelta < 2; vuelta++) {
            for (const [clave, ruta] of [['original', real.original], ['aligerada', real.aligerada]]) {
                const x = await call('POST', '/rescate/reportes', { token: G.tiempos.idToken, multi: { fields: base, photo: photo(ruta, 'image/jpeg', `gato_${clave}.jpg`) }, timeoutMs: 120000 });
                if (x.json && x.json.id) { reportIds.push(x.json.id); await call('DELETE', `/rescate/reportes/${x.json.id}`, { token: G.tiempos.idToken }); }
                if (x.status === 201 && x.json && x.json.publicado === true) tiempos[clave].push(x.ms);
            }
        }
        const media = (a) => a.length ? Math.round(a.reduce((s, v) => s + v, 0) / a.length) : NaN;
        console.log(`   (publicar con foto, de punta a punta desde este equipo: original ${(fs.statSync(real.original).size / 1048576).toFixed(1)} MB → ${tiempos.original.join(' / ')} ms · aligerada ${kb(real.aligerada)} KB → ${tiempos.aligerada.join(' / ')} ms)`);
        t.check(`las dos versiones de la foto se publican (la original de ${(fs.statSync(real.original).size / 1048576).toFixed(1)} MB cabe en el tope de 8 MB del servidor)`, tiempos.original.length === 2 && tiempos.aligerada.length === 2, JSON.stringify(tiempos));
        t.check(`publicar la foto aligerada es más rápido que la original: ${media(tiempos.aligerada)} ms contra ${media(tiempos.original)} ms (promedio de 2)`, media(tiempos.aligerada) < media(tiempos.original), JSON.stringify(tiempos));

        t.section('Red de Rescate · denuncias de la comunidad (5 cuentas distintas → auto-cuarentena) y aprobación sin recaída');
        const denunciar = (cuenta, id, motivo) => call('POST', `/rescate/reportes/${id}/denunciar`, { token: cuenta.idToken, body: { motivo } });
        r = await denunciar(G.autor, id1, 'spam');
        t.check('denunciar el reporte PROPIO → 403 no_autodenuncia', r.status === 403 && r.json && r.json.codigo === 'no_autodenuncia', `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await denunciar(user, id1, 'spam');
        t.check('una cuenta sin Google vinculado → 403 requiere_google', r.status === 403 && r.json && r.json.codigo === 'requiere_google', `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await denunciar(G.d1, id1, 'motivo-inventado');
        t.check('un motivo inventado → 400 y no se registra nada', r.status === 400 && r.json && /motivo/i.test(r.json.error || '') && (await fsDoc(adminToken, 'rescate_denuncias', id1)).status === 404, `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await denunciar(G.d1, 'zz_no_existe_' + crypto.randomBytes(3).toString('hex'), 'spam');
        t.check('denunciar un reporte que no existe → 404 no_existe', r.status === 404 && r.json && r.json.codigo === 'no_existe', `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        const resp4 = [];
        for (const [c, m] of [[G.d1, 'spam'], [G.d2, 'falso'], [G.d3, 'venta'], [G.d4, 'spam']]) resp4.push((await denunciar(c, id1, m)).status);
        let den = (await fsDoc(adminToken, 'rescate_denuncias', id1)).doc || {};
        t.check('4 cuentas distintas denuncian → 200 cada una y el reporte SIGUE publicado y visible', resp4.join() === '200,200,200,200' && den.total === 4 && den.pendientes === 4 && (await fsAnon(id1)).status === 200 && (await fsDoc(adminToken, 'red_rescate', id1)).doc.estado_moderacion === 'publicado', JSON.stringify({ resp4, den }));
        r = await denunciar(G.d1, id1, 'falso');
        t.check('la MISMA cuenta otra vez → 409 ya_denunciado (una denuncia por cuenta) y no suma', r.status === 409 && r.json && r.json.codigo === 'ya_denunciado' && (await fsDoc(adminToken, 'rescate_denuncias', id1)).doc.pendientes === 4, `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await denunciar(G.d5, id1, 'otro');
        t.check('la 5.ª cuenta distinta denuncia → 200', r.status === 200 && r.json && r.json.registrada === true, `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        let x1 = (await fsDoc(adminToken, 'red_rescate', id1)).doc;
        t.check('AUTO-CUARENTENA: estado "cuarentena", origen "denuncias", 5 denuncias, motivos desglosados y resumen para la administración', x1.estado_moderacion === 'cuarentena' && x1.origen_cuarentena === 'denuncias' && x1.denuncias_total === 5 && x1.aprobado === false && x1.denuncias_motivos && x1.denuncias_motivos.spam === 2 && x1.denuncias_motivos.falso === 1 && x1.denuncias_motivos.venta === 1 && x1.denuncias_motivos.otro === 1 && /5 cuentas distintas/.test(x1.resumen_denuncias || ''), JSON.stringify({ e: x1.estado_moderacion, o: x1.origen_cuarentena, n: x1.denuncias_total, m: x1.denuncias_motivos }));
        t.check('…y ya no lo ve un visitante sin sesión ni aparece en el feed público', (await fsAnon(id1)).status === 403 && !(await publicFeedIds()).ids.includes(id1));
        r = await denunciar(G.tarde, id1, 'spam');
        t.check('una cuenta que llega tarde → 409 no_publicado ("ya está en revisión")', r.status === 409 && r.json && r.json.codigo === 'no_publicado' && /ya está en revisión/.test(r.json.error || ''), `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await call('POST', `/rescate/reportes/${id1}/aprobar`, { token: G.d1.idToken });
        t.check('una cuenta normal intenta APROBAR → 403 no_autorizado', r.status === 403 && r.json && r.json.codigo === 'no_autorizado', `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await call('POST', `/rescate/reportes/${id1}/aprobar`, { token: G.admin.idToken });
        x1 = (await fsDoc(adminToken, 'red_rescate', id1)).doc;
        t.check('la administración APRUEBA → 200; publicado y marcado "revisado por la administración", sin correo ni uid de quien aprobó en el documento público',
            r.status === 200 && r.json && r.json.publicado === true && x1.estado_moderacion === 'publicado' && x1.aprobado === true && x1.aprobado_por === 'administrador' && x1.revisado_por_admin === true
            && !('aprobado_por_uid' in x1) && !('origen_cuarentena' in x1) && !('denuncias_total' in x1) && !JSON.stringify(x1).includes(G.admin.uid) && !JSON.stringify(x1).includes(G.admin.email), `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        t.check('…y vuelve al feed público', (await fsAnon(id1)).status === 200 && (await publicFeedIds()).ids.includes(id1));
        den = (await fsDoc(adminToken, 'rescate_denuncias', id1)).doc || {};
        t.check('Firestore (solo servidor): denuncias pendientes a cero y las 5 marcadas como revisadas', den.pendientes === 0 && den.revisadas === 5 && den.revisado_por_admin === true && den.revisado_por_uid === G.admin.uid, JSON.stringify(den));
        r = await denunciar(G.d2, id1, 'spam');
        const r2 = await denunciar(G.tarde, id1, 'spam');
        t.check('SIN RECAÍDA: quien ya había denunciado recibe 409 aunque se aprobó; una cuenta nueva suma UNA denuncia y el reporte sigue publicado', r.status === 409 && r2.status === 200 && (await fsDoc(adminToken, 'red_rescate', id1)).doc.estado_moderacion === 'publicado' && (await fsDoc(adminToken, 'rescate_denuncias', id1)).doc.pendientes === 1, `${r.status}/${r2.status}`);

        t.section('Red de Rescate · bloqueo de autores (solo administración) y desbloqueo');
        r = await call('POST', '/rescate/admin/bloquear', { token: G.d1.idToken, body: { uid: G.autor.uid, accion: 'ocultar' } });
        t.check('una cuenta normal intenta BLOQUEAR → 403 no_autorizado', r.status === 403 && r.json && r.json.codigo === 'no_autorizado', `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await call('GET', '/rescate/admin/bloqueados', { token: G.d1.idToken });
        t.check('…ni puede ver la lista de bloqueados → 403', r.status === 403, `HTTP ${r.status}`);
        r = await call('POST', '/rescate/admin/bloquear', { token: G.admin.idToken, body: { uid: G.admin.uid, accion: 'ninguna' } });
        t.check('la administración no puede bloquearse a sí misma → 400 no_autobloqueo', r.status === 400 && r.json && r.json.codigo === 'no_autobloqueo', `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await call('POST', '/rescate/admin/bloquear', { token: G.admin.idToken, body: { uid: G.autor.uid, nombre: 'Humo autor', accion: 'ocultar', motivo: 'publicidad repetida' } });
        t.check('la administración bloquea al autor y OCULTA sus reportes → 200 con 1 reporte afectado', r.status === 200 && r.json && r.json.ok === true && r.json.accion === 'ocultar' && r.json.reportes_afectados === 1 && r.json.quedan_reportes === false, `HTTP ${r.status} ${r.text.slice(0, 200)}`);
        x1 = (await fsDoc(adminToken, 'red_rescate', id1)).doc;
        t.check('su reporte pasó a cuarentena con origen "autor_bloqueado" y ya no lo ve un visitante', x1.estado_moderacion === 'cuarentena' && x1.origen_cuarentena === 'autor_bloqueado' && (await fsAnon(id1)).status === 403, JSON.stringify({ e: x1.estado_moderacion, o: x1.origen_cuarentena }));
        r = await call('POST', '/rescate/reportes', { token: G.autor.idToken, multi: { fields: { ...base, nombre_mascota: 'Canelo', especie: 'perro' } } });
        t.check('el autor bloqueado intenta PUBLICAR → 403 cuenta_bloqueada con mensaje claro', r.status === 403 && r.json && r.json.codigo === 'cuenta_bloqueada' && /bloqueada por la administración/.test(r.json.error || ''), `HTTP ${r.status} ${r.text.slice(0, 200)}`);
        r = await call('PATCH', `/rescate/reportes/${id1}`, { token: G.autor.idToken, body: { estado: 'encontrado' } });
        t.check('…EDITAR → 403 cuenta_bloqueada', r.status === 403 && r.json && r.json.codigo === 'cuenta_bloqueada', `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await call('POST', '/rescate/reportes/zz_cualquiera/denunciar', { token: G.autor.idToken, body: { motivo: 'spam' } });
        t.check('…y REPORTAR a otra persona → 403 cuenta_bloqueada', r.status === 403 && r.json && r.json.codigo === 'cuenta_bloqueada', `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await call('GET', '/rescate/admin/bloqueados', { token: G.admin.idToken });
        const fila = ((r.json && r.json.bloqueados) || []).find(b => b.uid === G.autor.uid);
        t.check('la lista de bloqueados lo incluye con nombre, motivo, acción y reportes afectados', r.status === 200 && !!fila && fila.nombre === 'Humo autor' && fila.motivo === 'publicidad repetida' && fila.accion === 'ocultar' && fila.reportes_afectados === 1 && !!fila.bloqueado_en, JSON.stringify(fila));
        r = await call('POST', '/rescate/admin/desbloquear', { token: G.admin.idToken, body: { uid: G.autor.uid } });
        t.check('la administración DESBLOQUEA → 200', r.status === 200 && r.json && r.json.ok === true, `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await call('POST', '/rescate/admin/desbloquear', { token: G.admin.idToken, body: { uid: G.autor.uid } });
        t.check('desbloquear de nuevo → 404 no_bloqueado', r.status === 404 && r.json && r.json.codigo === 'no_bloqueado', `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await call('POST', '/rescate/reportes', { token: G.autor.idToken, multi: { fields: { ...base, nombre_mascota: 'Copito', especie: 'conejo', zona: 'Xochimilco', descripcion: 'Conejito blanco con manchas grises, se salió del jardín por una reja. Responde a su nombre y le gusta la zanahoria.' } } });
        const id3 = r.json && r.json.id; if (id3) reportIds.push(id3);
        t.check('el autor desbloqueado vuelve a PUBLICAR (sin foto) → 201 publicado', r.status === 201 && r.json && r.json.publicado === true && !!id3, `HTTP ${r.status} ${r.text.slice(0, 200)}`);
        t.check('…y su reporte ocultado SIGUE en cuarentena hasta que la administración lo apruebe', (await fsDoc(adminToken, 'red_rescate', id1)).doc.estado_moderacion === 'cuarentena');
        r = await call('POST', `/rescate/reportes/${id1}/aprobar`, { token: G.admin.idToken });
        t.check('la administración lo aprueba → vuelve a estar publicado', r.status === 200 && (await fsDoc(adminToken, 'red_rescate', id1)).doc.estado_moderacion === 'publicado', `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        r = await call('DELETE', `/rescate/reportes/${id1}`, { token: G.autor.idToken });
        t.check('el autor borra su reporte con foto → 200, desaparece de Firestore y Storage, y se borran también sus denuncias', r.status === 200 && r.json && r.json.foto_eliminada === true && (await fsDoc(adminToken, 'red_rescate', id1)).status === 404 && (await lib.listObjects(adminToken, `red_rescate/${id1}-`)).length === 0 && (await fsDoc(adminToken, 'rescate_denuncias', id1)).status === 404, `HTTP ${r.status} ${r.text.slice(0, 160)}`);
        if (id3) await call('DELETE', `/rescate/reportes/${id3}`, { token: G.autor.idToken });

        t.section('Baja de la cuenta');
        r = await call('POST', '/eliminar_cuenta', { token: user.idToken, body: {} });
        t.check('/eliminar_cuenta → 200 y el documento ya no existe', r.status === 200 && (await fsDoc(adminToken, 'usuarios', user.uid)).status === 404, `HTTP ${r.status} ${r.text.slice(0, 120)}`);
    } catch (e) {
        t.check('el guion terminó sin excepciones', false, String(e && e.stack || e).slice(0, 700));
    } finally {
        console.log('\n── Limpieza');
        for (const id of reportIds) {
            try { await lib.fsRequest('DELETE', `/red_rescate/${id}`, null, adminToken); } catch (e) { console.log('limpieza reporte:', e.message); }
            try { for (const o of await lib.listObjects(adminToken, `red_rescate/${id}-`)) await lib.deleteObject(adminToken, o); } catch (e) { console.log('limpieza fotos:', e.message); }
            try {   // denuncias del reporte (resumen + una por cuenta)
                const sub = await lib.fsRequest('GET', `/rescate_denuncias/${id}/denunciantes?pageSize=100`, null, adminToken).catch(() => ({}));
                for (const s of (sub.documents || [])) await lib.fsRequest('DELETE', `/rescate_denuncias/${id}/denunciantes/${s.name.split('/').pop()}`, null, adminToken);
                await lib.fsRequest('DELETE', `/rescate_denuncias/${id}`, null, adminToken);
            } catch (e) { console.log('limpieza denuncias:', e.message); }
        }
        for (const u of users) {
            try { await lib.fsRequest('DELETE', `/rescate_bloqueados/${u.uid}`, null, adminToken); } catch (e) { console.log('limpieza bloqueados:', e.message); }
            try { const d2 = await fsDoc(adminToken, 'usuarios', u.uid); if (d2.status === 200) await lib.fsRequest('DELETE', `/usuarios/${u.uid}`, null, adminToken); } catch (e) { console.log('limpieza usuarios/:', e.message); }
            try { u.kind === 'google' ? await deleteUser(adminToken, u) : await lib.deleteThrowawayUser(u); } catch (e) { console.log('limpieza Auth:', e.message); }
        }
        console.log(`(${users.length} usuarios desechables de Auth y sus documentos borrados)`);
        try {
            const despues = await lib.listReportsFull(adminToken);
            const restos = despues.filter(x => !(x.__id in realBefore));
            t.check('limpieza: ningún reporte nuevo quedó en red_rescate (todo lo que no estaba antes de la prueba se borró)', restos.length === 0, restos.map(x => x.__id).join(','));
            const iguales = Object.keys(realBefore).every(k => (despues.find(x => x.__id === k) || {}).__updateTime === realBefore[k]);
            t.check(`los ${Object.keys(realBefore).length} reportes REALES siguen exactamente iguales (mismo updateTime, incluido Miaurranito)`, iguales);
            t.check('limpieza: ningún objeto de prueba quedó en Storage', (await Promise.all(reportIds.map(id => lib.listObjects(adminToken, `red_rescate/${id}-`)))).every(l => l.length === 0));
            const denD = await listIds(adminToken, 'rescate_denuncias'), bloD = await listIds(adminToken, 'rescate_bloqueados');
            t.check('limpieza: rescate_denuncias y rescate_bloqueados quedaron exactamente como estaban', JSON.stringify(denD.sort()) === JSON.stringify([...denunciasAntes].sort()) && JSON.stringify(bloD.sort()) === JSON.stringify([...bloqueadosAntes].sort()), `${denD.length}/${denunciasAntes.length} y ${bloD.length}/${bloqueadosAntes.length}`);
        } catch (e) { console.log('verificación final:', e.message); }
    }
    process.exit(t.summary() ? 0 : 1);
})();
