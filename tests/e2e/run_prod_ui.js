// Experiencia REAL de quien publica un reporte con foto en el sitio PUBLICADO, medida en Chrome: el reloj corre desde que se
// toca «Publicar» hasta que el reporte sale publicado. Uso: node tests/e2e/run_prod_ui.js  (ver tests/README.md)
//
// Córrelo PRIMERO (antes de run_prod_smoke.js) y con el servicio dormido (≥ 15 min sin tráfico, min-instances=0): así mide el peor
// caso, el arranque en frío. Antes de la tercera ronda esa espera ocurría DOS veces seguidas (~1 min con una foto de 29 KB: un
// arranque para el preflight de CORS y otro para la petición real) con la barra fija en «Subiendo foto… 0 %». Ahora la página
// despierta el servidor con GET /precalentar mientras la persona escribe y lo espera una sola vez antes de enviar.
//
// Crea UNA cuenta desechable de @example.com con Google vinculado y dos reportes de prueba; los borra al final (con sus fotos) y
// comprueba que los reportes reales (p. ej. «Miaurranito») conserven su updateTime. Nunca imprime tokens ni secretos.
const fs = require('fs');
const path = require('path');
const lib = require('./lib');

const SITE = process.env.REGINA_SITE || 'https://reginavalentina.com';
const FIX = path.join(lib.SALIDA, 'fixtures');
const sleep = lib.sleep;

(async () => {
    const t = lib.makeReporter();
    const adminToken = lib.gcloudToken();
    let user = null, browser = null;
    const realBefore = {};
    try {
        for (const r of await lib.listReportsFull(adminToken)) realBefore[r.__id] = r.__updateTime;
        console.log(`(reportes reales antes: ${Object.keys(realBefore).length})`);
        user = await lib.createGoogleUser(adminToken, 'ui');
        browser = await lib.launch();
        const real = await lib.ensureRealPhotos(browser, FIX);
        if (!real) throw new Error('hace falta la foto real de prueba (se descarga una vez de Wikimedia Commons): revisa la conexión a internet');
        const foto = real.chica;
        console.log(`(foto de la prueba: un gato real, ${(fs.statSync(foto).size / 1024).toFixed(1)} KB — del tamaño de la del reporte original, 28.8 KB)`);

        const ctx = await browser.createBrowserContext();
        const page = await ctx.newPage();
        const errs = [];
        page.on('pageerror', (e) => errs.push('pageerror: ' + String(e).slice(0, 200)));
        page.on('dialog', (d) => { errs.push('aviso nativo: ' + d.message()); d.dismiss().catch(() => {}); });
        const llamadas = [];
        page.on('request', (r) => { const u = r.url(); if (/run\.app\//.test(u) && r.method() !== 'OPTIONS') llamadas.push({ m: r.method(), p: new URL(u).pathname, ms: Date.now(), fin: null, req: r }); });
        const cerrada = (r) => { const c = llamadas.find(x => x.req === r); if (c && !c.fin) c.fin = Date.now(); };
        page.on('requestfinished', cerrada);
        page.on('requestfailed', cerrada);
        await page.evaluateOnNewDocument(() => { try { localStorage.setItem('rescate_juramento_aceptado', '1'); } catch (e) { /* sin almacenamiento */ } });

        t.section('Sitio publicado en Chrome real: cargar la Red de Rescate e iniciar sesión');
        const t0 = Date.now();
        await page.goto(`${SITE}/rescate.html`, { waitUntil: 'domcontentloaded' });
        await page.waitForFunction(() => document.querySelectorAll('#feed-grid .report-card').length > 0, { timeout: 40000 }).catch(() => {});
        const nTarjetas = await page.evaluate(() => document.querySelectorAll('#feed-grid .report-card').length);
        t.check(`el feed público carga sin sesión en ${((Date.now() - t0) / 1000).toFixed(1)} s y muestra los reportes reales (${nTarjetas})`, nTarjetas >= 1);
        await page.evaluate((e, p) => auth.signInWithEmailAndPassword(e, p), user.email, user.password);
        await page.waitForFunction((uid) => state.currentUser && state.currentUser.uid === uid, { timeout: 15000 }, user.uid).catch(() => {});
        const googleReal = await page.evaluate(() => hasGoogle(auth.currentUser));
        t.check('la página reconoce la sesión como una cuenta con Google (su propia comprobación, sin trucos)', googleReal);
        if (!googleReal) await page.evaluate(() => { window.hasGoogle = (u) => !!u; applySession(auth.currentUser); });   // respaldo: que la prueba siga y el fallo quede a la vista
        await page.waitForFunction((uid) => state.currentUser && state.currentUser.uid === uid, { timeout: 30000 }, user.uid);
        await sleep(400);

        // Registra cada cambio del rótulo de la barra de progreso, con su hora relativa al clic en «Publicar»
        const observar = () => page.evaluate(() => {
            window.__etapas = [];
            const el = document.getElementById('up-label');
            new MutationObserver(() => {
                const txt = el.textContent, last = window.__etapas[window.__etapas.length - 1];
                if (!last || last.txt !== txt) window.__etapas.push({ txt, t: performance.now() });
            }).observe(el, { childList: true, characterData: true, subtree: true });
        });
        const publicar = async (nombre, descripcion, etiqueta) => {
            await page.evaluate((n, d) => {
                document.getElementById('f-nombre').value = n; document.getElementById('f-especie').value = 'gato';
                document.getElementById('f-estado').value = 'encontrado'; document.getElementById('f-zona').value = 'Coyoacán';
                document.getElementById('f-desc').value = d; document.getElementById('f-contacto').value = '5512345678';
            }, nombre, descripcion);
            await observar();
            const input = await page.$('#foto-input');
            await input.uploadFile(foto);               // al elegir la foto la página ya le pide a /precalentar que despierte el servidor
            await sleep(600);
            const clicNode = Date.now();
            const clic = await page.evaluate(() => { const t = performance.now(); document.getElementById('submit-btn').click(); window.__clic = t; return t; });
            // «Publicado» = la persona ve su tarjeta en el feed (los reportes en cuarentena no se muestran a los demás)
            const ok = await page.waitForFunction((n, uid) => state.reports.some(r => r.nombre_mascota === n && r.publicado_por_uid === uid)
                    && [...document.querySelectorAll('#feed-grid .report-card .card-pet-name')].some(e => e.textContent === n),
                { timeout: 150000, polling: 100 }, nombre, user.uid).then(() => true).catch(() => false);
            const fin = await page.evaluate(() => performance.now());
            const etapas = (await page.evaluate(() => window.__etapas)).map(e => ({ txt: e.txt.replace(/\s+/g, ' ').trim(), seg: +((e.t - clic) / 1000).toFixed(1) }));
            const total = +((fin - clic) / 1000).toFixed(1);
            console.log(`   ${etiqueta}: ${ok ? 'publicado' : 'NO publicado'} en ${total} s desde el clic. Etapas: ` + etapas.map(e => `[${e.seg} s] ${e.txt}`).join('  →  '));
            const rel = (ms) => ((ms - clicNode) / 1000).toFixed(1);
            console.log(`   llamadas al servidor (segundos respecto al clic; negativo = antes de tocar «Publicar»): ` + llamadas.filter(c => c.ms >= clicNode - 120000)
                .map(c => `${c.m} ${c.p} [${rel(c.ms)} → ${c.fin ? rel(c.fin) : '¿sin terminar?'}]`).join('  ·  '));
            return { ok, total, etapas };
        };

        t.section('Publicar un reporte con foto (la primera vez del día: el servidor puede estar dormido)');
        const a = await publicar('Michi', 'Gatito encontrado cerca del parque, muy tranquilo y sociable. Lo tengo resguardado en casa mientras busco a su familia.', 'Primer reporte');
        t.check('el primer reporte con foto sale publicado (revisado por IA de verdad)', a.ok);
        t.check(`tiempo desde el clic hasta ver el reporte publicado: ${a.total} s (antes, con el servidor dormido: ~60 s, dos arranques en frío seguidos)`, a.ok && a.total < 55, `${a.total} s`);
        const despertando = a.etapas.some(e => /Despertando el servidor/.test(e.txt));
        console.log(`   (¿estaba dormido el servidor? ${despertando ? 'SÍ: la barra lo dijo con «Despertando el servidor…»' : 'no: respondió enseguida'})`);
        t.check('la barra NO se quedó fija en «Subiendo foto… 0 %» mientras el servidor despertaba (ese rótulo llega después de «Conectando…»)', (() => {
            const i0 = a.etapas.findIndex(e => /Subiendo foto/.test(e.txt)), ic = a.etapas.findIndex(e => /Conectando/.test(e.txt));
            return i0 === -1 || (ic !== -1 && ic < i0);
        })(), JSON.stringify(a.etapas));
        // Desglose: cuánto fue el arranque en frío del servidor (que no controlamos) y cuánto el trabajo real (subir y revisar con IA)
        const pre = llamadas.find(c => c.p === '/precalentar');
        const post = llamadas.find(c => c.m === 'POST' && c.p === '/rescate/reportes');
        const seg = (c) => (c && c.fin) ? +((c.fin - c.ms) / 1000).toFixed(1) : null;
        console.log(`   desglose: despertar el servidor (GET /precalentar) ${seg(pre)} s · enviar la foto y revisarla con IA (POST /rescate/reportes, con el servidor ya despierto) ${seg(post)} s`);
        t.check('el envío (POST) salió DESPUÉS de que el servidor despertó: no hay un segundo arranque en frío (el defecto original)', !!pre && !!post && !!pre.fin && post.ms >= pre.fin - 50,
            `precalentar ${pre && pre.ms}→${pre && pre.fin}, POST ${post && post.ms}`);
        t.check(`con el servidor ya despierto, subir la foto y revisarla con IA tarda ${seg(post)} s (antes ese mismo paso incluía un segundo arranque en frío de ~30 s)`, seg(post) !== null && seg(post) < 25, `${seg(post)} s`);
        t.check('una sola petición de despertar (GET /precalentar) y una sola de publicar (POST /rescate/reportes)',
            llamadas.filter(c => c.p === '/precalentar').length === 1 && llamadas.filter(c => c.m === 'POST' && c.p === '/rescate/reportes').length === 1, JSON.stringify(llamadas.map(c => c.m + ' ' + c.p)));

        t.section('Segundo reporte: con el servidor ya despierto');
        await page.evaluate(() => resetCreatorForm());
        await sleep(500);
        const b = await publicar('Luna', 'Gatita encontrada en la calle, muy cariñosa y sin miedo a las personas. Llevaba un collar con cascabel; busco a su familia.', 'Segundo reporte');
        t.check('el segundo reporte con foto sale publicado', b.ok);
        t.check(`con el servidor despierto, publicar con foto tarda ${b.total} s (la revisión de IA es lo que más pesa)`, b.ok && b.total < 25, `${b.total} s`);
        t.check('«Despertando el servidor…» NO aparece cuando ya estaba despierto (no se anuncia una espera que no existe)', !b.etapas.some(e => /Despertando/.test(e.txt)), JSON.stringify(b.etapas));
        t.check('sin errores de página ni avisos nativos', errs.length === 0, errs.join(' | '));
        await ctx.close();
    } catch (e) {
        t.check('el guion terminó sin excepciones', false, String(e && e.stack || e).slice(0, 700));
    } finally {
        console.log('\n── Limpieza');
        try { if (browser) await browser.close(); } catch (e) { /* ya cerrado */ }
        try {
            if (user) {
                const mios = (await lib.listReportsFull(adminToken)).filter(r => r.publicado_por_uid === user.uid);
                for (const r of mios) {
                    await lib.fsRequest('DELETE', `/red_rescate/${r.__id}`, null, adminToken);
                    for (const o of await lib.listObjects(adminToken, `red_rescate/${r.__id}-`)) await lib.deleteObject(adminToken, o);
                    try { await lib.fsRequest('DELETE', `/rescate_denuncias/${r.__id}`, null, adminToken); } catch (e) { /* no tenía */ }
                }
                console.log(`(${mios.length} reportes de prueba y sus fotos borrados)`);
                try { await lib.fsRequest('DELETE', `/usuarios/${user.uid}`, null, adminToken); } catch (e) { /* no se creó */ }
                await lib.deleteGoogleUser(adminToken, user);
            }
            const despues = await lib.listReportsFull(adminToken);
            const restos = despues.filter(x => !(x.__id in realBefore));
            t.check('limpieza: ningún reporte nuevo quedó en red_rescate', restos.length === 0, restos.map(x => x.__id).join(','));
            const iguales = Object.keys(realBefore).every(k => (despues.find(x => x.__id === k) || {}).__updateTime === realBefore[k]);
            t.check(`los ${Object.keys(realBefore).length} reportes REALES siguen exactamente iguales (mismo updateTime, incluido Miaurranito)`, iguales);
        } catch (e) { console.log('limpieza:', e.message); }
    }
    process.exit(t.summary() ? 0 : 1);
})();
