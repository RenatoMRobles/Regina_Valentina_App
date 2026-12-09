// E2E de frontend/rescate.html con Chrome REAL (escritorio y móvil) contra el backend REAL (backend/app.py en 127.0.0.1:5000)
// con Firestore, Storage y Auth reales de regina-valentina-app (solo la IA se simula). Datos de prueba: reportes de usuarios
// zz-test-*@example.com y semillas zz_test_*; todo se borra al final y se verifica que los reportes REALES (p. ej.
// "Miaurranito") sigan exactamente igual (mismo updateTime).  Uso: node tests/e2e/run_rescate.js  (ver tests/README.md)
const path = require('path');
const fs = require('fs');
const lib = require('./lib');
const { sleep } = lib;

const ORIGIN = 'http://localhost:3000';   // origen permitido por el CORS del backend para pruebas locales
const UA = {
    desktop:   'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36',
    fbIOS:     'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/21A329 [FBAN/FBIOS;FBAV/440.0.0.30.113;FBBV/500000000;FBDV/iPhone14,5;FBMD/iPhone;FBSN/iOS;FBSV/17.0;FBSS/3;FBID/phone;FBLC/es_LA;FBOP/5]',
    igAndroid: 'Mozilla/5.0 (Linux; Android 13; Pixel 7 Build/TQ3A.230901.001; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/118.0.0.0 Mobile Safari/537.36 Instagram 300.0.0.29.110 Android (33/13; 420dpi; 1080x2400; Google/google; Pixel 7; panther; panther; es_US; 524679891)',
    wvAndroid: 'Mozilla/5.0 (Linux; Android 12; SM-A525F Build/SP1A.210812.016; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/117.0.0.0 Mobile Safari/537.36',
    wkIOS:     'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148',
    safariIOS: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1',
    chromeIOS: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/118.0.5993.69 Mobile/15E148 Safari/604.1',
    chromeAnd: 'Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Mobile Safari/537.36',
};
const FIELDS_REAL = ['activo', 'aprobado', 'contacto', 'descripcion', 'especie', 'estado', 'estado_moderacion', 'fecha', 'fecha_iso', 'foto_url',
                     'id', 'moderado', 'motivo_ia', 'nombre_mascota', 'publicado_por_nombre', 'publicado_por_uid', 'zona'];
const FIX = path.join(lib.SALIDA, 'fixtures');   // se generan al empezar: no hay binarios en el repositorio
const OUT = lib.SALIDA;
fs.mkdirSync(OUT, { recursive: true });
const shot = (n) => path.join(OUT, `shot_${n}.png`);

(async () => {
    const t = lib.makeReporter();
    const { server, port } = await lib.startServer(3000);
    const url = `${ORIGIN}/rescate.html`;
    const token = lib.gcloudToken();
    const tag = Math.random().toString(16).slice(2, 8);
    const seeds = ['a', 'b', 'c', 'd', 'e'].map(s => `zz_test_${tag}_${s}`);
    const NAME = (s) => `ZZ-Prueba ${s} ${tag}`;
    const browser = await lib.launch();
    const users = {};
    let backend = null;
    let realBefore = {};
    let baseTotal = 0, baseFound = 0;

    const newPage = async (ua, { mobile = false, perms = true } = {}) => {
        const ctx = await browser.createBrowserContext();
        if (perms) await ctx.overridePermissions(ORIGIN, ['clipboard-read', 'clipboard-write']);
        const page = await ctx.newPage();
        page._errs = []; page._dialogs = []; page._api = []; page._toastDone = new Set();
        // Numera cada aviso (toast) que sale en la página: waitToast solo "consume" avisos NUEVOS. Sin esto, un aviso de un paso
        // anterior que sigue en pantalla (duran ~4 s) hacía que la prueba siguiera antes de que el servidor terminara.
        await page.evaluateOnNewDocument(() => {
            window.__toastN = 0;
            const attach = () => {
                const c = document.getElementById('toast-container');
                if (!c) return;
                new MutationObserver((muts) => muts.forEach(m => m.addedNodes.forEach(n => {
                    if (n.nodeType === 1 && n.classList.contains('toast') && !n.dataset.n) n.dataset.n = String(++window.__toastN);
                }))).observe(c, { childList: true });
            };
            if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', attach); else attach();
        });
        page.on('console', m => { if (m.type() === 'error') page._errs.push(m.text().slice(0, 220)); });
        page.on('pageerror', e => page._errs.push('pageerror: ' + String(e).slice(0, 220)));
        page.on('dialog', d => { page._dialogs.push(d.message()); d.dismiss().catch(() => {}); });   // no debe salir ningún confirm()/alert() nativo
        page.on('request', r => { if (/127\.0\.0\.1:5000\/rescate/.test(r.url()) && r.method() !== 'OPTIONS') page._api.push(r.method() + ' ' + new URL(r.url()).pathname); });
        if (ua) await page.setUserAgent(ua);
        if (mobile) await page.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
        return page;
    };
    const waitFeed = (page, ms = 25000) => page.waitForFunction(
        () => document.querySelectorAll('#feed-grid .report-card').length > 0 || document.querySelector('#feed-grid .feed-empty-state'),
        { timeout: ms }).catch(() => {});
    const snap = (page) => page.evaluate(() => ({
        access: isAccessDialogOpen(), oath: isOathOpen(), confirm: isConfirmOpen(),
        overflow: document.body.style.overflow,
        cards: document.querySelectorAll('#feed-grid .report-card').length,
        names: [...document.querySelectorAll('#feed-grid .card-pet-name')].map(e => e.textContent),
        toast: ([...document.querySelectorAll('#toast-container .toast')].pop() || {}).textContent || '',
        count: document.getElementById('filter-count').textContent,
    }));
    const testNames = (s) => s.names.filter(n => n.includes(tag));
    const fillForm = (page, over = {}) => page.evaluate((o) => {
        const v = Object.assign({ n: 'Firulais Test', e: 'perro', s: 'perdido', z: 'Coyoacán', d: 'Perro de prueba automática', c: '5512345678' }, o);
        document.getElementById('f-nombre').value = v.n; document.getElementById('f-especie').value = v.e;
        document.getElementById('f-estado').value = v.s; document.getElementById('f-zona').value = v.z;
        document.getElementById('f-desc').value = v.d;   document.getElementById('f-contacto').value = v.c;
    }, over);
    const waitToast = (page, rx, ms = 20000) => page.waitForFunction((src, done) => {
        const re = new RegExp(src, 'i');
        const el = [...document.querySelectorAll('#toast-container .toast')].find(e => re.test(e.textContent) && !done.includes(e.dataset.n));
        return el ? (el.dataset.n || 'sin-numero') : false;
    }, { timeout: ms }, rx.source, [...page._toastDone]).then(async (h) => { page._toastDone.add(await h.jsonValue()); return true; }).catch(() => false);
    const lastToast = (page) => page.evaluate(() => ([...document.querySelectorAll('#toast-container .toast')].pop() || {}).textContent || '');
    const waitCard = (page, name, present = true, ms = 25000) => page.waitForFunction((n, p) => [...document.querySelectorAll('#feed-grid .report-card .card-pet-name')].some(e => e.textContent === n) === p,
        { timeout: ms }, name, present).then(() => true).catch(() => false);
    const cardOf = (page, name) => page.evaluate((n) => {
        const c = [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n);
        if (!c) return null;
        const img = c.querySelector('img.card-photo');
        return {
            mine: c.classList.contains('is-mine'), editing: c.classList.contains('is-editing'),
            badge: c.querySelector('.status-badge').textContent.replace(/\s+/g, ' ').trim(),
            desc: c.querySelector('.card-desc').textContent.trim(), zone: c.querySelectorAll('.card-meta-row')[0].textContent.replace(/\s+/g, ' ').trim(),
            hasImg: !!img, imgSrc: img ? img.src : '', noPhoto: !!c.querySelector('.card-no-photo'),
            buttons: [...c.querySelectorAll('.owner-btn')].map(b => b.textContent.replace(/\s+/g, ' ').trim()),
            disabled: [...c.querySelectorAll('.owner-btn')].map(b => b.disabled),
        };
    }, name);
    const clickOwner = (page, name, action) => page.evaluate((n, a) => {
        const c = [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n);
        const b = c.querySelector(`.owner-btn[data-action="${a}"]`); b.focus(); b.click();   // el foco primero, como un clic real
    }, name, action);
    const idOf = (page, name) => page.evaluate((n) => (state.reports.find(r => r.nombre_mascota === n) || {})._docId || null, name);
    const panel = (page) => page.evaluate(() => ({
        title: document.getElementById('creator-panel-title').textContent.trim(), icon: document.getElementById('creator-title-icon').textContent.trim(),
        banner: document.getElementById('edit-banner').classList.contains('visible'), bannerName: document.getElementById('edit-banner-name').textContent,
        submit: document.getElementById('submit-label').textContent.trim(), cancelHidden: document.getElementById('cancel-edit-btn').hidden,
        noteHidden: document.getElementById('creator-note').hidden, editingClass: document.getElementById('creator-panel').classList.contains('editing'),
        vals: { n: document.getElementById('f-nombre').value, e: document.getElementById('f-especie').value, s: document.getElementById('f-estado').value,
                z: document.getElementById('f-zona').value, d: document.getElementById('f-desc').value, c: document.getElementById('f-contacto').value },
        photoVisible: document.getElementById('photo-preview').classList.contains('visible'), photoCurrent: document.getElementById('photo-preview').classList.contains('is-current'),
        photoName: document.getElementById('preview-fname').textContent, photoSub: document.getElementById('preview-fsize').textContent,
        zone: getComputedStyle(document.getElementById('upload-zone')).display, removedNote: !document.getElementById('photo-removed-note').hidden,
        changeBtn: getComputedStyle(document.querySelector('.preview-change-btn')).display, editing: state.editing ? state.editing._docId : null,
        submitDisabled: document.getElementById('submit-btn').disabled,
    }));
    const confirmState = (page) => page.evaluate(() => ({
        open: document.getElementById('confirm-modal').classList.contains('open'), title: document.getElementById('confirm-title').textContent,
        text: document.getElementById('confirm-text').textContent, ok: document.getElementById('confirm-ok-btn').textContent.trim(),
        cancel: document.getElementById('confirm-cancel-btn').textContent.trim(), danger: document.getElementById('confirm-ok-btn').classList.contains('danger'),
        focus: document.activeElement ? document.activeElement.id : '', overflow: document.body.style.overflow,
    }));
    const signIn = async (page, user, { oath = true } = {}) => {
        if (oath) await page.evaluate(() => localStorage.setItem('rescate_juramento_aceptado', '1'));
        await page.evaluate((e, p) => { window.hasGoogle = (u) => !!u; return auth.signInWithEmailAndPassword(e, p); }, user.email, user.password);
        await page.waitForFunction((uid) => state.currentUser && state.currentUser.uid === uid, { timeout: 20000 }, user.uid);
        await sleep(400);
    };
    const openSigned = async (user, opts = {}) => {
        const page = await newPage(opts.ua || UA.desktop, { mobile: !!opts.mobile });
        await page.goto(url, { waitUntil: 'domcontentloaded' });
        await waitFeed(page); await sleep(500);
        await signIn(page, user);
        return page;
    };
    const publishUi = async (page, over, file) => {
        await fillForm(page, over);
        if (file) { const input = await page.$('#foto-input'); await input.uploadFile(file); await sleep(400); }
        await page.evaluate(() => document.getElementById('submit-btn').click());
        return waitToast(page, /Reporte publicado|en revisión|ya estaba publicado/i);
    };
    const uploadTo = async (page, file) => { const input = await page.$('#foto-input'); await input.uploadFile(file); await sleep(500); };
    const resetForm = (page) => page.evaluate(() => resetCreatorForm());
    const objectsOf = (id) => lib.listObjects(token, `red_rescate/${id}-`);
    const inBucket = async (name) => !!(name && await lib.objectInfo(token, name));

    try {
        // ────────────────────────────────────────────────────────────
        t.section('Preparación: fotos de prueba, usuarios desechables, semillas y backend real');
        await lib.ensureFixtures(browser, FIX);   // imágenes de prueba (en tests/_salida/, que git ignora)
        const F = (n) => path.join(FIX, n);
        const MB = 1024 * 1024;
        t.check(`fotos "de celular" de prueba: grande.jpg 4000×3000 (${(fs.statSync(F('grande.jpg')).size / MB).toFixed(1)} MB), gigante.png 2400×1800 (${(fs.statSync(F('gigante.png')).size / MB).toFixed(1)} MB, más que el tope de 8 MB del servidor) y transparente.png`,
            fs.statSync(F('grande.jpg')).size > 2 * MB && fs.statSync(F('gigante.png')).size > 8 * MB && fs.statSync(F('transparente.png')).size > 1024);
        t.check('fotos de prueba creadas (PNG, JPEG y WEBP reales en dos versiones) más HEIC, texto y un archivo de más de 8 MB',
            ['foto1.png', 'foto1.jpg', 'foto1.webp', 'foto2.png', 'foto2.jpg', 'celular.heic', 'notas.txt', 'enorme.png'].every(n => fs.existsSync(F(n))));

        const real = (await lib.listReportsFull(token)).filter(d => !String(d.__id).startsWith('zz_test_'));
        realBefore = Object.fromEntries(real.map(d => [d.__id, d.__updateTime]));
        const realVisible = real.filter(d => d.activo === true && d.estado_moderacion === 'publicado');
        baseTotal = realVisible.length; baseFound = realVisible.filter(d => d.estado === 'encontrado').length;
        t.check(`reportes reales existentes registrados (${real.length} en total, ${baseTotal} visibles) para comprobar al final que no se tocaron`, true);

        users.u1 = await lib.createThrowawayUser('zz-test-g1');
        users.u2 = await lib.createThrowawayUser('zz-test-g2');
        users.un = await lib.createThrowawayUser('zz-test-n1');     // sin cuenta de Google vinculada
        users.adm = await lib.createThrowawayUser('zz-test-adm');
        await lib.markEmailVerified(users.adm, token);
        // Cuentas extra para las denuncias (cada cuenta de Google reporta una sola vez: hacen falta 5 distintas) y un autor al que se bloquea
        for (const k of ['d1', 'd2', 'd3', 'd4', 'd5', 'ub']) users[k] = await lib.createThrowawayUser('zz-test-' + k);
        backend = await lib.startBackend({ RESCATE_ADMINS: users.adm.email });
        t.check('backend real arrancado en 127.0.0.1:5000 y 10 usuarios desechables creados (admin con correo verificado)', !!backend);

        await lib.createReport(token, seeds[0], { nombre: `Max ${tag}`,   especie: 'perro', estado: 'perdido',    zona: 'Coyoacán',   contacto: '5512345678', minutosAtras: 3 });
        await lib.createReport(token, seeds[1], { nombre: `Luna ${tag}`,  especie: 'gato',  estado: 'encontrado', zona: 'Tlalpan',    contacto: 'alguien@example.com', minutosAtras: 2 });
        await lib.createReport(token, seeds[2], { nombre: `Kiwi ${tag}`,  especie: 'ave',   estado: 'perdido',    zona: 'Iztapalapa', contacto: 'Llamar al 55 1111 2222', minutosAtras: 1 });
        await lib.createReport(token, seeds[3], { nombre: `OCULTO-cuarentena ${tag}`, especie: 'perro', estado: 'perdido', zona: 'Coyoacán', contacto: '5500000000', moderacion: 'cuarentena', uid: users.u1.uid });
        await lib.createReport(token, seeds[4], { nombre: `OCULTO-inactivo ${tag}`,   especie: 'perro', estado: 'perdido', zona: 'Coyoacán', contacto: '5500000000', activo: false });
        t.check('5 reportes semilla creados (3 visibles, 1 en cuarentena, 1 inactivo)', true);

        // ────────────────────────────────────────────────────────────
        t.section('S1 · Visitante sin sesión (escritorio): feed público directo');
        let page = await newPage(UA.desktop);
        await page.goto(url, { waitUntil: 'domcontentloaded' });
        await waitFeed(page); await sleep(1500);
        let s = await snap(page);
        t.check('sin ventana de acceso ni juramento ni aviso de confirmación al cargar', !s.access && !s.oath && !s.confirm);
        t.check('el scroll del fondo NO está bloqueado', s.overflow === '', s.overflow);
        t.check(`muestra los 3 reportes semilla públicos (más los ${baseTotal} reales)`, testNames(s).length === 3 && s.cards === 3 + baseTotal, `${s.cards} → ${s.names.join(' | ')}`);
        t.check('NO muestra el de cuarentena ni el inactivo', !s.names.some(n => n.includes('OCULTO')));
        t.check(`contador de la barra de filtros = "${3 + baseTotal} reportes"`, s.count === `${3 + baseTotal} reportes`, s.count);
        const ui = await page.evaluate(() => ({
            guest: document.getElementById('guest-strip').classList.contains('visible'), session: document.getElementById('session-strip').classList.contains('visible'),
            menuGuest: !document.getElementById('menu-guest').hidden, menuSession: !document.getElementById('menu-session').hidden,
            admin: getComputedStyle(document.getElementById('admin-audit-btn')).display, total: document.getElementById('stat-total').textContent,
            found: document.getElementById('stat-found').textContent, banner: document.getElementById('inapp-banner').hidden,
            owner: document.querySelectorAll('.owner-btn, .card-owner').length,
        }));
        t.check('franja de visitante visible, franja de sesión oculta', ui.guest && !ui.session);
        t.check('menú: "Iniciar sesión" visible y "Cerrar sesión" oculto', ui.menuGuest && !ui.menuSession);
        t.check('botón de Auditoría oculto para visitantes', ui.admin === 'none', ui.admin);
        t.check(`contadores del encabezado: ${3 + baseTotal} reportes, ${1 + baseFound} encontrados`, ui.total === String(3 + baseTotal) && ui.found === String(1 + baseFound), `${ui.total}/${ui.found}`);
        t.check('un visitante NO ve botones de Editar / Encontrado / Eliminar en ninguna tarjeta', ui.owner === 0, String(ui.owner));
        t.check('aviso de navegador interno oculto en escritorio', ui.banner === true);
        t.check('pie del menú lateral dice "© 2026 Academia Robles Bienestar" (y ya no 2025)', await page.evaluate(() => /©\s*2026 Academia Robles Bienestar/.test(document.documentElement.textContent) && !/©\s*2025/.test(document.documentElement.textContent)));
        t.check('sin errores en consola', page._errs.length === 0, page._errs.join(' || '));
        t.check('sin avisos nativos del navegador (confirm/alert)', page._dialogs.length === 0, page._dialogs.join('|'));

        // ────────────────────────────────────────────────────────────
        t.section('S2 · Filtros, orden y contacto (sin sesión)');
        const chips = await page.evaluate(() => [...document.querySelectorAll('.zone-chip[data-zone]')].map(b => b.dataset.zone));
        t.check('hay 17 chips: "todos" + las 16 alcaldías', chips.length === 17 && chips[0] === 'todos', `${chips.length}`);
        await page.click('.zone-chip[data-zone="Coyoacán"]'); await sleep(300);
        s = await snap(page);
        t.check('filtro Coyoacán → incluye a Max y no a Luna ni a Kiwi', testNames(s).length === 1 && testNames(s)[0].startsWith('Max'), s.names.join('|'));
        await page.click('.zone-chip[data-zone="todos"]'); await sleep(200);
        await page.evaluate(() => document.querySelector('.status-filter-btn[onclick*="encontrado"]').click()); await sleep(300);
        s = await snap(page);
        t.check('filtro Encontrado → incluye a Luna y no a Max ni a Kiwi', testNames(s).length === 1 && testNames(s)[0].startsWith('Luna'), s.names.join('|'));
        await page.evaluate(() => clearFilters()); await sleep(200);
        await page.click('#sort-zona'); await sleep(300);
        s = await snap(page);
        t.check('orden "Por zona" → Max (Coyoacán), Kiwi (Iztapalapa), Luna (Tlalpan)', ['Max', 'Kiwi', 'Luna'].every((n, i) => (testNames(s)[i] || '').startsWith(n)), testNames(s).join('|'));
        await page.click('#sort-reciente'); await sleep(300);
        s = await snap(page);
        t.check('orden "Recientes" → Kiwi, Luna, Max', ['Kiwi', 'Luna', 'Max'].every((n, i) => (testNames(s)[i] || '').startsWith(n)), testNames(s).join('|'));
        await page.evaluate((tg) => { const b = [...document.querySelectorAll('.report-card')].find(c => c.textContent.includes('Max ' + tg)); b.querySelector('.contact-btn').click(); }, tag);
        await sleep(300);
        const modal = await page.evaluate(() => ({ open: document.getElementById('contact-modal').classList.contains('open'), wa: (document.querySelector('#contact-modal-body a.wa') || {}).href || null, overflow: document.body.style.overflow }));
        t.check('modal de contacto abre sin sesión', modal.open);
        t.check('abre WhatsApp con prefijo de país (52 + 10 dígitos)', modal.wa === 'https://wa.me/525512345678', modal.wa);
        await page.click('#contact-modal-body .copy-btn'); await sleep(500);
        const clip = await page.evaluate(() => navigator.clipboard.readText());
        t.check('copiar dato de contacto → portapapeles = 5512345678', clip === '5512345678', clip);
        await page.keyboard.press('Escape'); await sleep(300);
        s = await snap(page);
        t.check('Escape cierra el contacto y libera el scroll', s.overflow === '' && !(await page.evaluate(() => document.getElementById('contact-modal').classList.contains('open'))));
        await page.evaluate((tg) => { const b = [...document.querySelectorAll('.report-card')].find(c => c.textContent.includes('Luna ' + tg)); b.querySelector('.contact-btn').click(); }, tag);
        await sleep(300);
        t.check('contacto por correo → enlace mailto:', (await page.evaluate(() => (document.querySelector('#contact-modal-body a.email') || {}).href || null)) === 'mailto:alguien@example.com');
        await page.evaluate(() => closeContactModal());
        // Revisión independiente: dos teléfonos en el contacto se pegaban en un solo número falso (20 dígitos) y un correo con dígitos
        // se tomaba por teléfono. El teléfono es el PRIMER número del texto y lo que sea parte de un correo no cuenta.
        const wa = await page.evaluate(() => {
            const casos = { dos: '55 1234 5678 / 55 8765 4321', mas: '+52 (55) 1234-5678', correo: 'ana12345678@example.com', mixto: 'Tel 5598765432 o ana@example.com', texto: 'Escríbeme por Instagram' };
            const salida = {};
            for (const [k, contacto] of Object.entries(casos)) {
                state.reports.push({ _docId: 'zz_wa_' + k, nombre_mascota: 'Prueba ' + k, contacto, especie: 'perro', estado: 'perdido', zona: 'Coyoacán' });
                openContactModal('zz_wa_' + k);
                salida[k] = { wa: (document.querySelector('#contact-modal-body a.wa') || {}).href || null, mail: !!document.querySelector('#contact-modal-body a.email'), etiqueta: document.querySelector('#contact-modal-body .ci-label').textContent.trim() };
                closeContactModal();
            }
            state.reports = state.reports.filter(r => !String(r._docId).startsWith('zz_wa_'));
            return salida;
        });
        t.check('dos teléfonos en el contacto → WhatsApp con el PRIMERO (52 + 10 dígitos), no los 20 dígitos pegados', wa.dos.wa === 'https://wa.me/525512345678', JSON.stringify(wa.dos));
        t.check('teléfono con +52, paréntesis y guion → https://wa.me/525512345678', wa.mas.wa === 'https://wa.me/525512345678', JSON.stringify(wa.mas));
        t.check('un correo con dígitos NO es un teléfono: sin WhatsApp, con "Enviar correo"', wa.correo.wa === null && wa.correo.mail === true && wa.correo.etiqueta === 'Correo electrónico', JSON.stringify(wa.correo));
        t.check('teléfono y correo en el mismo contacto → los dos botones, con el número del texto', wa.mixto.wa === 'https://wa.me/525598765432' && wa.mixto.mail === true, JSON.stringify(wa.mixto));
        t.check('un contacto sin número ni correo (una red social) → ni WhatsApp ni correo, solo el texto', wa.texto.wa === null && wa.texto.mail === false && wa.texto.etiqueta === 'Datos de contacto', JSON.stringify(wa.texto));

        // ────────────────────────────────────────────────────────────
        t.section('S3 · Visitante intenta publicar: la cuenta se pide solo ahora');
        await page.evaluate(() => { document.getElementById('submit-btn').click(); }); await sleep(300);
        s = await snap(page);
        t.check('formulario vacío → solo aviso de validación, sin ventana de acceso', !s.access && /nombre de la mascota/i.test(s.toast), s.toast);
        await fillForm(page);
        await page.evaluate(() => { document.getElementById('submit-btn').click(); }); await sleep(600);
        s = await snap(page);
        const dlg = await page.evaluate(() => ({ title: document.getElementById('acceso-title').textContent, btn: document.getElementById('acceso-google-label').textContent, btnHidden: document.getElementById('acceso-google-btn').hidden, inapp: document.getElementById('acceso-inapp').hidden, other: document.getElementById('acceso-otra-cuenta').hidden }));
        t.check('formulario completo → se abre la ventana de acceso', s.access && !s.oath);
        t.check('título "Inicia sesión para publicar" y botón "Iniciar sesión con Google"', dlg.title === 'Inicia sesión para publicar' && !dlg.btnHidden && dlg.btn === 'Iniciar sesión con Google', dlg.title + '|' + dlg.btn);
        t.check('en escritorio no aparece el aviso de otra app ni "Usar otra cuenta"', dlg.inapp === true && dlg.other === true);
        t.check('con la ventana abierta el scroll del fondo se bloquea', s.overflow === 'hidden', s.overflow);
        for (const [i, [name, fn]] of [['Escape', async () => page.keyboard.press('Escape')], ['clic fuera', async () => page.mouse.click(4, 4)], ['botón "Ahora no"', async () => page.click('#acceso-ahora-no')], ['botón ✕', async () => page.click('#acceso-close-btn')]].entries()) {
            if (i > 0) { await page.evaluate(() => { document.getElementById('submit-btn').click(); }); await sleep(500); }
            await fn(); await sleep(400);
            s = await snap(page);
            const kept = await page.evaluate(() => document.getElementById('f-nombre').value === 'Firulais Test' && document.getElementById('f-contacto').value === '5512345678');
            t.check(`cerrar con ${name}: ventana cerrada, scroll libre, formulario intacto`, !s.access && s.overflow === '' && kept, JSON.stringify(s));
        }
        t.check('no se envió nada al servidor (ninguna petición a /rescate)', page._api.length === 0, page._api.join(','));
        await page.evaluate(() => openSideMenu()); await sleep(300);
        await page.click('#menu-guest .menu-item-btn'); await sleep(500);
        t.check('menú lateral → "Iniciar sesión con Google" abre la ventana', (await snap(page)).access);
        await page.keyboard.press('Escape'); await sleep(300);
        t.check('…y se cierra con Escape sin dejar el menú abierto ni scroll bloqueado', !(await snap(page)).access && (await snap(page)).overflow === '');
        await page.click('#guest-strip .guest-login-btn'); await sleep(500);
        t.check('franja "Iniciar sesión" del formulario abre la ventana', (await snap(page)).access);
        await page.click('#acceso-ahora-no'); await sleep(300);

        // ────────────────────────────────────────────────────────────
        t.section('S4 · Detección de navegadores internos (tabla de user agents)');
        const detect = await page.evaluate((uas) => { const out = {}; for (const [k, ua] of Object.entries(uas)) { Object.defineProperty(navigator, 'userAgent', { get: () => ua, configurable: true }); out[k] = isInAppBrowser(); } return out; }, UA);
        const expected = { desktop: false, fbIOS: true, igAndroid: true, wvAndroid: true, wkIOS: true, safariIOS: false, chromeIOS: false, chromeAnd: false };
        for (const [k, want] of Object.entries(expected)) t.check(`user agent ${k} → ${want ? 'navegador interno' : 'navegador normal'}`, detect[k] === want, String(detect[k]));
        await page.browserContext().close();

        // ────────────────────────────────────────────────────────────
        t.section('S5 · Dentro de Facebook/Instagram (móvil): feed directo + aviso amable');
        page = await newPage(UA.fbIOS, { mobile: true });
        await page.goto(url, { waitUntil: 'domcontentloaded' });
        await waitFeed(page); await sleep(1200);
        s = await snap(page);
        t.check('el feed carga sin sesión dentro del navegador interno', testNames(s).length === 3 && !s.access && !s.oath, `${s.cards}`);
        const b = await page.evaluate(() => ({ hidden: document.getElementById('inapp-banner').hidden, text: document.getElementById('inapp-banner').innerText }));
        t.check('aparece el aviso amable (Chrome o Safari para publicar)', !b.hidden && /Chrome/.test(b.text) && /Safari/.test(b.text) && /consultar/i.test(b.text));
        await page.click('#inapp-banner .inapp-copy-btn'); await sleep(500);
        t.check('"Copiar enlace" copia la dirección limpia de la Red', /Enlace copiado/.test((await snap(page)).toast) && (await page.evaluate(() => navigator.clipboard.readText())) === url);
        await page.click('#inapp-banner .inapp-banner-close'); await sleep(200);
        t.check('el aviso se puede cerrar y no vuelve al recargar en la misma visita', await page.evaluate(() => document.getElementById('inapp-banner').hidden));
        await page.reload({ waitUntil: 'domcontentloaded' }); await waitFeed(page);
        t.check('…tras recargar sigue oculto', await page.evaluate(() => document.getElementById('inapp-banner').hidden));
        await fillForm(page);
        await page.evaluate(() => { document.getElementById('submit-btn').click(); }); await sleep(600);
        const inapp = await page.evaluate(() => ({ open: isAccessDialogOpen(), notice: !document.getElementById('acceso-inapp').hidden, text: document.getElementById('acceso-inapp').innerText }));
        t.check('al publicar, la ventana de acceso incluye el aviso de Chrome/Safari y el botón de Google sigue disponible', inapp.open && inapp.notice && /Chrome/.test(inapp.text) && await page.evaluate(() => !document.getElementById('acceso-google-btn').hidden && !document.getElementById('acceso-google-btn').disabled));
        await page.evaluate(() => { Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true }); });
        await page.evaluate(() => document.querySelector('#acceso-inapp .inapp-copy-btn').click()); await sleep(500);
        t.check('sin navigator.clipboard, "Copiar enlace" usa el método clásico y avisa', /Enlace copiado/.test((await snap(page)).toast));
        t.check('sin errores en consola (navegador interno)', page._errs.length === 0, page._errs.join(' || '));
        await page.browserContext().close();

        // ────────────────────────────────────────────────────────────
        t.section('S6 · Publicar con cuenta de Google: cuenta → juramento → el SERVIDOR modera y guarda');
        page = await newPage(UA.desktop);
        await page.goto(url, { waitUntil: 'domcontentloaded' });
        await waitFeed(page); await sleep(800);
        await page.evaluate((email, password) => {
            // SOLO para la prueba: la sesión de correo se trata como Google y se evita la ventana real de Google
            window.hasGoogle = (u) => !!u;
            window.getGoogleSession = async () => (await auth.signInWithEmailAndPassword(email, password)).user;
        }, users.u1.email, users.u1.password);
        const N1 = NAME('Alfa');
        await fillForm(page, { n: N1, d: 'Perrito café con collar rojo, muy cariñoso', c: '5598765432', z: 'Benito Juárez', e: 'perro', s: 'perdido' });
        await page.evaluate(() => document.getElementById('submit-btn').click()); await sleep(600);
        t.check('publicar sin sesión → ventana de acceso', (await snap(page)).access);
        await page.click('#acceso-google-btn');
        await page.waitForFunction(() => isOathOpen(), { timeout: 20000 }).catch(() => {});
        s = await snap(page);
        t.check('tras entrar, la ventana de acceso se cierra y aparece el juramento', !s.access && s.oath, JSON.stringify({ a: s.access, o: s.oath }));
        const sess = await page.evaluate(() => ({ strip: document.getElementById('session-strip').classList.contains('visible'), guest: document.getElementById('guest-strip').classList.contains('visible'), menuOut: !document.getElementById('menu-session').hidden, menuIn: !document.getElementById('menu-guest').hidden }));
        t.check('la página pasa a modo con sesión (franja y menú)', sess.strip && !sess.guest && sess.menuOut && !sess.menuIn, JSON.stringify(sess));
        const oathTexts = await page.evaluate(() => ({ sub: document.getElementById('gatekeeper-desc').textContent.replace(/\s+/g, ' ').trim(), accept: document.getElementById('gatekeeper-accept-btn').textContent.replace(/\s+/g, ' ').trim(), decline: document.getElementById('gatekeeper-decline-btn').textContent.replace(/\s+/g, ' ').trim() }));
        t.check('juramento: textos "antes de publicar" + botón de publicar + "Ahora no"', /publicar tu reporte/.test(oathTexts.sub) && /Publicar mi reporte/.test(oathTexts.accept) && /Ahora no/.test(oathTexts.decline), JSON.stringify(oathTexts));
        await page.keyboard.press('Escape'); await sleep(300); await page.mouse.click(4, 4); await sleep(300);
        t.check('el juramento NO se cierra con Escape ni con clic fuera', (await snap(page)).oath);
        await page.click('#gatekeeper-decline-btn');
        await page.waitForFunction(() => !isOathOpen(), { timeout: 5000 }).catch(() => {}); await sleep(300);
        s = await snap(page);
        t.check('"Ahora no" cierra el juramento, NO publica y conserva el formulario', !s.oath && s.overflow === '' && (await page.evaluate((n) => document.getElementById('f-nombre').value === n, N1)) && /no se public/i.test(s.toast), JSON.stringify({ o: s.oath, t: s.toast }));
        t.check('el juramento NO quedó marcado como aceptado y no se envió nada al servidor', await page.evaluate(() => localStorage.getItem('rescate_juramento_aceptado') === null) && page._api.length === 0);
        await page.evaluate(() => document.getElementById('submit-btn').click()); await sleep(700);
        t.check('con sesión activa no se vuelve a pedir la cuenta: va directo al juramento', (await snap(page)).oath && !(await snap(page)).access);
        await page.screenshot({ path: shot('oath_desktop') });
        await page.click('#gatekeeper-accept-btn');
        t.check('aceptar el juramento publica: aviso "¡Reporte publicado!"', await waitToast(page, /Reporte publicado/));
        t.check('aceptar guarda el juramento en este dispositivo', await page.evaluate(() => localStorage.getItem('rescate_juramento_aceptado') === '1'));
        t.check('el envío fue UNA sola petición POST a /rescate/reportes', page._api.length === 1 && page._api[0] === 'POST /rescate/reportes', page._api.join(','));
        t.check('el formulario queda vacío y el botón Publicar libre', await page.evaluate(() => ['f-nombre', 'f-especie', 'f-estado', 'f-zona', 'f-desc', 'f-contacto'].every(i => document.getElementById(i).value === '') && !document.getElementById('submit-btn').disabled && !publishFlowActive));
        t.check('la tarjeta aparece sola en el feed en vivo (lectura pública directa)', await waitCard(page, N1));
        const id1 = await idOf(page, N1);
        const d1 = await lib.getReport(token, id1);
        t.check('Firestore: el reporte lo creó el servidor con el uid del token, publicado y moderado', !!d1 && d1.publicado_por_uid === users.u1.uid && d1.estado_moderacion === 'publicado' && d1.moderado === true && d1.aprobado === true && d1.activo === true, JSON.stringify(d1 && { u: d1.publicado_por_uid, m: d1.estado_moderacion }));
        t.check('el id del documento es la clave del envío y los campos son exactamente los del reporte real (17, sin extras)', /^r[0-9a-f]{24}$/.test(id1) && d1.id === id1 && JSON.stringify(Object.keys(d1).filter(k => !k.startsWith('__')).sort()) === JSON.stringify(FIELDS_REAL), Object.keys(d1 || {}).join());
        t.check('datos guardados tal cual: nombre, zona, contacto, estado y foto vacía', d1.nombre_mascota === N1 && d1.zona === 'Benito Juárez' && d1.contacto === '5598765432' && d1.estado === 'perdido' && d1.foto_url === null && /^\d{4}-\d\d-\d\dT[\d:.]+Z$/.test(d1.fecha_iso), JSON.stringify(d1));
        const c1 = await cardOf(page, N1);
        t.check('la tarjeta propia muestra "Marcar como Encontrado", "Editar" y "Eliminar"', c1 && c1.mine && c1.buttons.join('|') === 'Marcar como Encontrado|Editar|Eliminar', c1 && c1.buttons.join('|'));
        t.check('…y las de otras personas NO muestran botones de autor', await page.evaluate((tg) => [...document.querySelectorAll('.report-card')].filter(c => !c.classList.contains('is-mine')).every(c => !c.querySelector('.owner-btn')), tag));
        t.check('sin avisos nativos ni errores en consola', page._dialogs.length === 0 && page._errs.every(e => /Failed to load resource/i.test(e)), page._errs.concat(page._dialogs).join(' || '));
        // Visitante en otra ventana: ve la tarjeta pero sin controles
        const visitor = await newPage(UA.desktop);
        await visitor.goto(url, { waitUntil: 'domcontentloaded' }); await waitFeed(visitor); await sleep(700);
        const cv = await cardOf(visitor, N1);
        t.check('otro navegador sin sesión VE el reporte publicado, sin botones de autor', cv && !cv.mine && cv.buttons.length === 0);
        await visitor.browserContext().close();

        // — Cuenta sin Google
        const pn = await newPage(UA.desktop);
        await pn.goto(url, { waitUntil: 'domcontentloaded' }); await waitFeed(pn); await sleep(500);
        await signIn(pn, users.un);
        const NN = NAME('SinGoogle');
        await fillForm(pn, { n: NN });
        await pn.evaluate(() => document.getElementById('submit-btn').click());
        t.check('cuenta SIN Google: el servidor responde con aviso claro (no publica)', await waitToast(pn, /cuenta de Google/));
        t.check('…no se creó ningún documento de esa cuenta y el botón queda libre', (await lib.listReportsFull(token)).filter(d => d.publicado_por_uid === users.un.uid).length === 0 && await pn.evaluate(() => !document.getElementById('submit-btn').disabled && !publishFlowActive));
        t.check('…y el formulario conserva lo escrito', await pn.evaluate((n) => document.getElementById('f-nombre').value === n, NN));
        await pn.browserContext().close();

        // ────────────────────────────────────────────────────────────
        t.section('S7 · Fotos: validación en el navegador y publicación con foto');
        let pu = await openSigned(users.u1);
        for (const [archivo, rx, nombre] of [['celular.heic', /HEIC/, 'HEIC'], ['notas.txt', /JPG, PNG, WEBP o GIF/, 'archivo que no es imagen'], ['enorme.png', /pesa demasiado y no pude aligerarla/, 'archivo de más de 8 MB que el navegador no puede aligerar (no es una imagen decodificable)']]) {
            await uploadTo(pu, F(archivo)); await sleep(600);   // el rechazo llega cuando termina el intento de aligerarla
            const q = await panel(pu);
            t.check(`${nombre}: se rechaza con aviso claro y no queda foto elegida`, rx.test(await lastToast(pu)) && !q.photoVisible && q.zone !== 'none' && (await pu.evaluate(() => state.selectedPhoto === null)), await lastToast(pu));
        }
        const N2 = NAME('Beta');
        await fillForm(pu, { n: N2, d: 'Gatita atigrada con listón azul', e: 'gato', z: 'Coyoacán', s: 'perdido' });
        await uploadTo(pu, F('foto1.png'));
        let q = await panel(pu);
        t.check('al elegir una foto aparece la vista previa con su nombre y sin la zona de subida', q.photoVisible && !q.photoCurrent && q.photoName === 'foto1.png' && q.zone === 'none', JSON.stringify(q));
        await pu.waitForFunction(() => /^blob:/.test(document.getElementById('preview-img').src), { timeout: 5000 }).catch(() => {});
        t.check('…con la miniatura cargada desde el archivo local (URL temporal blob:, no se sube nada para verla)', await pu.evaluate(() => /^blob:/.test(document.getElementById('preview-img').src) && document.getElementById('preview-img').naturalWidth > 0));
        await pu.screenshot({ path: shot('preview_photo_desktop') });
        await pu.evaluate(() => clearPhoto()); await sleep(200);
        q = await panel(pu);
        t.check('la ✕ descarta la foto elegida y vuelve la zona de subida', !q.photoVisible && q.zone !== 'none' && !q.removedNote);
        await uploadTo(pu, F('foto1.png'));
        await pu.evaluate(() => document.getElementById('submit-btn').click());
        t.check('publicar con foto → "¡Reporte publicado!"', await waitToast(pu, /Reporte publicado/));
        t.check('la tarjeta con su foto aparece en el feed', await waitCard(pu, N2));
        const id2 = await idOf(pu, N2);
        const d2 = await lib.getReport(token, id2);
        const obj2 = lib.objectOfUrl(d2 && d2.foto_url);
        t.check('Firestore: foto_url apunta al bucket del proyecto, carpeta red_rescate/ y el id del reporte', !!d2 && /^https:\/\/firebasestorage\.googleapis\.com\/v0\/b\/regina-valentina-app\.firebasestorage\.app\/o\/red_rescate%2F/.test(d2.foto_url) && obj2.startsWith(`red_rescate/${id2}-`) && obj2.endsWith('.png'), d2 && d2.foto_url);
        const info2 = await lib.objectInfo(token, obj2);
        t.check('Storage: el objeto existe con tipo image/png y caché inmutable de un año', !!info2 && info2.contentType === 'image/png' && /immutable/.test(info2.cacheControl || '') && /31536000/.test(info2.cacheControl || ''), JSON.stringify(info2 && { c: info2.contentType, cc: info2.cacheControl }));
        const pub = await fetch(d2.foto_url);
        t.check('la foto se ve públicamente SIN sesión (lectura abierta de Storage) y es la imagen enviada', pub.status === 200 && /image\/png/.test(pub.headers.get('content-type') || '') && Buffer.from(await pub.arrayBuffer()).equals(fs.readFileSync(F('foto1.png'))), `HTTP ${pub.status}`);
        await pu.evaluate((n) => [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n).scrollIntoView({ block: 'center' }), N2); await sleep(1500);
        t.check('la tarjeta muestra la imagen cargada de verdad (naturalWidth > 0)', await pu.evaluate((n) => { const im = [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n).querySelector('img.card-photo'); return !!im && im.naturalWidth > 0; }, N2));
        await pu.screenshot({ path: shot('feed_owner_desktop') });
        await pu.browserContext().close();

        // ────────────────────────────────────────────────────────────
        t.section('S8 · Editar un reporte propio (modo edición del panel)');
        pu = await openSigned(users.u1);
        await waitCard(pu, N2);
        const antesPanel = await panel(pu);
        t.check('antes de editar: panel en modo "Publicar Reporte", sin banner ni botón de cancelar', antesPanel.title === 'Publicar Reporte' && !antesPanel.banner && antesPanel.cancelHidden && !antesPanel.noteHidden && !antesPanel.editingClass && antesPanel.submit.includes('Publicar en la Red de Rescate'));
        // Borrador a medias de un reporte nuevo: debe volver al terminar de editar
        await fillForm(pu, { n: 'Borrador a medias', d: 'Lo que escribía antes de editar', z: 'Tlalpan', e: 'ave', s: 'encontrado', c: 'borrador@example.com' });
        await clickOwner(pu, N2, 'edit'); await sleep(900);
        q = await panel(pu);
        t.check('pulsar "Editar": título "Editar reporte", banner con el nombre, botón "Guardar cambios" y "Cancelar edición"', q.title === 'Editar reporte' && q.icon === '✏️' && q.banner && q.bannerName === N2 && q.submit.includes('Guardar cambios') && !q.cancelHidden && q.noteHidden && q.editingClass && q.editing === id2, JSON.stringify(q));
        t.check('el formulario se llena con los datos actuales del reporte', q.vals.n === N2 && q.vals.d === 'Gatita atigrada con listón azul' && q.vals.e === 'gato' && q.vals.s === 'perdido' && q.vals.z === 'Coyoacán' && q.vals.c === '5512345678', JSON.stringify(q.vals));
        t.check('muestra la foto ACTUAL del reporte con "Cambiar" y la ✕ para quitarla (sin zona de subida)', q.photoVisible && q.photoCurrent && q.photoName === 'Foto actual del reporte' && q.zone === 'none' && q.changeBtn !== 'none' && (await pu.evaluate(() => document.getElementById('preview-img').src.startsWith('https://firebasestorage.googleapis.com/'))), JSON.stringify(q));
        t.check('la tarjeta que se edita queda resaltada', (await cardOf(pu, N2)).editing);
        await pu.screenshot({ path: shot('edit_mode_desktop') });
        // Sin cambios
        await pu.evaluate(() => document.getElementById('submit-btn').click()); await sleep(600);
        t.check('guardar sin cambiar nada → "No hay cambios que guardar" y sigue en edición (ninguna petición)', /No hay cambios/.test(await lastToast(pu)) && (await panel(pu)).editing === id2 && !pu._api.some(x => x.startsWith('PATCH')), pu._api.join(','));
        // Cambiar texto + estado + zona
        await pu.evaluate(() => { document.getElementById('f-desc').value = 'Gatita atigrada con listón azul y cascabel. Muy asustadiza.'; document.getElementById('f-estado').value = 'encontrado'; document.getElementById('f-zona').value = 'Tlalpan'; document.getElementById('f-contacto').value = '5511223344'; });
        await pu.evaluate(() => document.getElementById('submit-btn').click());
        t.check('guardar cambios → "¡Cambios guardados!"', await waitToast(pu, /Cambios guardados/));
        await sleep(1200);
        q = await panel(pu);
        t.check('vuelve al panel "Publicar Reporte" y RESTAURA el borrador que había antes de editar', q.title === 'Publicar Reporte' && !q.banner && q.cancelHidden && !q.noteHidden && q.vals.n === 'Borrador a medias' && q.vals.z === 'Tlalpan' && q.vals.e === 'ave' && q.vals.c === 'borrador@example.com', JSON.stringify(q.vals));
        const d2b = await lib.getReport(token, id2);
        t.check('Firestore: descripción, estado, zona y contacto cambiados; el servidor anotó quién y cuándo editó', d2b.descripcion.includes('cascabel') && d2b.estado === 'encontrado' && d2b.zona === 'Tlalpan' && d2b.contacto === '5511223344' && d2b.editado_por === 'autor' && !!d2b.editado_en, JSON.stringify(d2b));
        t.check('…y NO cambió lo que no se tocó (autor, fecha, foto, nombre, especie)', d2b.publicado_por_uid === users.u1.uid && d2b.nombre_mascota === N2 && d2b.especie === 'gato' && d2b.foto_url === d2.foto_url && d2b.fecha_iso === d2.fecha_iso);
        t.check('la petición fue un PATCH a ese reporte', pu._api.filter(x => x.startsWith('PATCH')).join() === `PATCH /rescate/reportes/${id2}`, pu._api.join(','));
        const c2 = await cardOf(pu, N2);
        t.check('la tarjeta se actualiza sola: ENCONTRADO, zona Tlalpan, nueva descripción y botón "Volver a Perdido"', c2 && /ENCONTRADO/.test(c2.badge) && /Tlalpan/.test(c2.zone) && /cascabel/.test(c2.desc) && c2.buttons[0] === 'Volver a Perdido' && !c2.editing, JSON.stringify(c2));
        // Cancelar sin cambios → sale sin preguntar; cancelar con cambios → pregunta
        await clickOwner(pu, N2, 'edit'); await sleep(700);
        await pu.evaluate(() => { cancelEdit(); }); await sleep(500);
        t.check('"Cancelar" sin haber cambiado nada sale directo (sin aviso de confirmación)', !(await confirmState(pu)).open && (await panel(pu)).editing === null);
        t.check('…y el borrador vuelve a estar intacto', (await panel(pu)).vals.n === 'Borrador a medias');
        await clickOwner(pu, N2, 'edit'); await sleep(700);
        await pu.evaluate((n) => { document.getElementById('f-nombre').value = n + ' (cambiado)'; }, N2);
        await pu.evaluate(() => { cancelEdit(); }); await sleep(500);
        let cs = await confirmState(pu);
        t.check('"Cancelar" con cambios pide confirmar: "¿Descartar los cambios?" con "Sí, descartar" y "Seguir editando"', cs.open && /Descartar los cambios/.test(cs.title) && cs.ok === 'Sí, descartar' && cs.cancel === 'Seguir editando' && !cs.danger, JSON.stringify(cs));
        t.check('el foco inicial cae en el botón de seguir (Enter no descarta por accidente)', cs.focus === 'confirm-ok-btn' || cs.focus === 'confirm-cancel-btn', cs.focus);
        t.check('con el aviso abierto el scroll del fondo está bloqueado', cs.overflow === 'hidden');
        await pu.keyboard.press('Escape'); await sleep(400);
        cs = await confirmState(pu);
        t.check('Escape cierra el aviso = "Seguir editando": sigue en edición con lo escrito', !cs.open && (await panel(pu)).editing === id2 && (await panel(pu)).vals.n.endsWith('(cambiado)') && cs.overflow === '');
        await pu.evaluate(() => { cancelEdit(); }); await sleep(400);
        await pu.click('#confirm-cancel-btn'); await sleep(300);
        t.check('"Seguir editando" también conserva la edición', (await panel(pu)).editing === id2 && !(await confirmState(pu)).open);
        await pu.evaluate(() => { cancelEdit(); }); await sleep(400);
        await pu.click('#confirm-ok-btn'); await sleep(500);
        q = await panel(pu);
        t.check('"Sí, descartar" sale del modo edición y restaura el borrador; nada se guardó', q.editing === null && q.title === 'Publicar Reporte' && q.vals.n === 'Borrador a medias' && (await lib.getReport(token, id2)).nombre_mascota === N2);
        await resetForm(pu);

        // Reemplazar la foto
        await clickOwner(pu, N2, 'edit'); await sleep(700);
        await uploadTo(pu, F('foto2.jpg'));
        q = await panel(pu);
        t.check('elegir otra foto en edición: vista previa del archivo nuevo (no la actual)', q.photoVisible && !q.photoCurrent && q.photoName === 'foto2.jpg', JSON.stringify(q));
        await pu.evaluate(() => document.getElementById('submit-btn').click());
        t.check('guardar con foto nueva → "¡Cambios guardados!"', await waitToast(pu, /Cambios guardados/));
        await sleep(800);
        const d2c = await lib.getReport(token, id2);
        const obj2c = lib.objectOfUrl(d2c.foto_url);
        t.check('Firestore: foto_url nueva (JPEG) distinta de la anterior', !!obj2c && obj2c !== obj2 && obj2c.endsWith('.jpg') && d2c.foto_url !== d2.foto_url, obj2c);
        t.check('Storage: la foto NUEVA existe y la ANTERIOR se borró (sin huérfanas)', await inBucket(obj2c) && !(await inBucket(obj2)) && (await objectsOf(id2)).join() === obj2c, (await objectsOf(id2)).join());
        // Quitar la foto (con deshacer)
        await clickOwner(pu, N2, 'edit'); await sleep(700);
        await pu.evaluate(() => clearPhoto()); await sleep(250);
        q = await panel(pu);
        t.check('✕ sobre la foto actual: se marca para quitar (aviso naranja con "Deshacer" y zona de subida de nuevo)', q.removedNote && !q.photoVisible && q.zone !== 'none', JSON.stringify(q));
        await pu.evaluate(() => undoRemovePhoto()); await sleep(250);
        q = await panel(pu);
        t.check('"Deshacer" devuelve la foto actual', !q.removedNote && q.photoVisible && q.photoCurrent);
        await pu.evaluate(() => clearPhoto()); await sleep(250);
        await pu.evaluate(() => document.getElementById('submit-btn').click());
        t.check('guardar sin foto → "¡Cambios guardados!"', await waitToast(pu, /Cambios guardados/));
        await sleep(800);
        const d2d = await lib.getReport(token, id2);
        t.check('Firestore: foto_url = null y Storage sin objetos de ese reporte', d2d.foto_url === null && (await objectsOf(id2)).length === 0, (await objectsOf(id2)).join());
        const c2d = await cardOf(pu, N2);
        t.check('la tarjeta pasa a "Sin foto disponible"', c2d && c2d.noPhoto && !c2d.hasImg);
        // Agregar foto a un reporte que no tenía
        await clickOwner(pu, N2, 'edit'); await sleep(700);
        q = await panel(pu);
        t.check('un reporte sin foto se edita con la zona de subida (no hay "foto actual")', !q.photoVisible && q.zone !== 'none' && !q.removedNote);
        await uploadTo(pu, F('foto2.webp'));
        await pu.evaluate(() => document.getElementById('submit-btn').click());
        t.check('agregar foto a un reporte que no tenía → guardado', await waitToast(pu, /Cambios guardados/));
        await sleep(800);
        const d2e = await lib.getReport(token, id2);
        t.check('Firestore y Storage: foto WEBP nueva, un solo objeto', !!d2e.foto_url && lib.objectOfUrl(d2e.foto_url).endsWith('.webp') && (await objectsOf(id2)).length === 1);
        // Reglas de moderación en el servidor al editar
        await clickOwner(pu, N2, 'edit'); await sleep(700);
        await pu.evaluate(() => { document.getElementById('f-desc').value = 'Vendo esta gatita, es una extorsion'; });
        await pu.evaluate(() => document.getElementById('submit-btn').click());
        t.check('editar con texto que la moderación rechaza → aviso de que quedó EN REVISIÓN', await waitToast(pu, /quedó en revisión/));
        await sleep(1000);
        const d2f = await lib.getReport(token, id2);
        t.check('Firestore: el servidor la mandó a cuarentena (aprobado=false, motivo guardado) aunque el navegador no decidió nada', d2f.estado_moderacion === 'cuarentena' && d2f.aprobado === false && /Simulado/.test(d2f.motivo_ia || ''), JSON.stringify({ m: d2f.estado_moderacion, a: d2f.aprobado }));
        t.check('…y desaparece del feed público y el panel sale del modo edición', await waitCard(pu, N2, false) && (await panel(pu)).editing === null);
        // Aprobar de nuevo (admin) para seguir usándolo
        await lib.fsRequest('PATCH', `/red_rescate/${id2}?updateMask.fieldPaths=estado_moderacion&updateMask.fieldPaths=aprobado&updateMask.fieldPaths=descripcion`, { fields: { estado_moderacion: { stringValue: 'publicado' }, aprobado: { booleanValue: true }, descripcion: { stringValue: 'Gatita atigrada, ya con su familia.' } } }, token);
        t.check('(preparación) el reporte vuelve a publicarse para las pruebas siguientes', await waitCard(pu, N2));
        t.check('sin avisos nativos del navegador en toda la edición', pu._dialogs.length === 0, pu._dialogs.join('|'));
        await pu.browserContext().close();

        // ────────────────────────────────────────────────────────────
        t.section('S9 · Botón rápido: Marcar como Encontrado ↔ Volver a Perdido');
        pu = await openSigned(users.u1);
        const N3 = NAME('Gamma');
        t.check('(preparación) publicar un reporte Perdido para probar el botón', await publishUi(pu, { n: N3, d: 'Conejo blanco con manchas', e: 'conejo', z: 'Xochimilco', s: 'perdido' }) && await waitCard(pu, N3));
        const id3 = await idOf(pu, N3);
        let c3 = await cardOf(pu, N3);
        t.check('un reporte Perdido ofrece "Marcar como Encontrado"', c3 && /PERDIDO/.test(c3.badge) && c3.buttons[0] === 'Marcar como Encontrado');
        const antesStats = await pu.evaluate(() => document.getElementById('stat-found').textContent);
        pu._api.length = 0;
        await pu.evaluate((n) => { const c = [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n); const b = c.querySelector('.owner-btn[data-action="toggle"]'); b.click(); b.click(); }, N3);
        t.check('pulsar dos veces seguidas envía UNA sola petición (el segundo toque se ignora mientras trabaja)', await waitToast(pu, /Encontrado/) && pu._api.filter(x => x.startsWith('PATCH')).length === 1, pu._api.join(','));
        await sleep(800);
        c3 = await cardOf(pu, N3);
        t.check('la tarjeta cambia a ENCONTRADO y el botón ahora dice "Volver a Perdido"', c3 && /ENCONTRADO/.test(c3.badge) && c3.buttons[0] === 'Volver a Perdido' && c3.disabled.every(x => !x), JSON.stringify(c3));
        t.check('Firestore: estado = encontrado, solo ese campo cambió (+ editado_por/editado_en)', (await lib.getReport(token, id3)).estado === 'encontrado' && (await lib.getReport(token, id3)).editado_por === 'autor');
        t.check('el contador "Encontrados" del encabezado sube', await pu.waitForFunction((a) => parseInt(document.getElementById('stat-found').textContent, 10) === a + 1, { timeout: 8000 }, parseInt(antesStats, 10)).then(() => true).catch(() => false));
        await clickOwner(pu, N3, 'toggle');
        t.check('"Volver a Perdido" lo regresa a Perdido', await waitToast(pu, /volvió a Perdido/));
        await sleep(800);
        t.check('Firestore: estado = perdido otra vez', (await lib.getReport(token, id3)).estado === 'perdido');
        // El foco de teclado se queda en el botón después de redibujar
        await pu.evaluate((n) => { const c = [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n); c.querySelector('.owner-btn[data-action="toggle"]').focus(); }, N3);
        await pu.keyboard.press('Enter');
        await waitToast(pu, /Encontrado/); await sleep(1200);
        t.check('con teclado: Enter sobre el botón funciona y el foco se conserva en el mismo botón tras redibujar', await pu.evaluate(() => document.activeElement && document.activeElement.dataset && document.activeElement.dataset.action === 'toggle'));
        // Mientras se edita ese mismo reporte, el panel se pone al día con el cambio rápido
        await clickOwner(pu, N3, 'edit'); await sleep(600);
        await clickOwner(pu, N3, 'toggle'); await waitToast(pu, /volvió a Perdido/); await sleep(600);
        t.check('si el reporte está abierto en edición, el cambio rápido actualiza también el campo Estado del panel', (await panel(pu)).vals.s === 'perdido');
        await pu.evaluate(() => { cancelEdit(); }); await sleep(500);

        // ────────────────────────────────────────────────────────────
        t.section('S10 · Eliminar con aviso de confirmación (tema oscuro) y borrado de la foto');
        const N4 = NAME('Delta');
        t.check('(preparación) publicar un reporte con foto para borrarlo', await publishUi(pu, { n: N4, d: 'Perico verde con una pata marcada', e: 'ave', z: 'Gustavo A. Madero', s: 'perdido' }, F('foto2.png')) && await waitCard(pu, N4));
        const id4 = await idOf(pu, N4);
        const d4 = await lib.getReport(token, id4); const obj4 = lib.objectOfUrl(d4.foto_url);
        t.check('(preparación) el reporte y su foto existen', !!d4 && await inBucket(obj4));
        pu._api.length = 0;
        await clickOwner(pu, N4, 'delete'); await sleep(500);
        cs = await confirmState(pu);
        t.check('"Eliminar" abre el aviso: "¿Eliminar este reporte?", menciona la foto, botón rojo "Sí, eliminar" y "Cancelar"', cs.open && /Eliminar este reporte/.test(cs.title) && cs.text.includes(N4) && /foto/.test(cs.text) && /no se puede deshacer/i.test(cs.text) && cs.danger && cs.ok === 'Sí, eliminar' && cs.cancel === 'Cancelar', JSON.stringify(cs));
        t.check('el foco inicial cae en "Cancelar" (Enter nunca borra por accidente)', cs.focus === 'confirm-cancel-btn', cs.focus);
        await pu.screenshot({ path: shot('confirm_delete_desktop') });
        await pu.keyboard.press('Tab'); await sleep(100);
        t.check('Tab se queda dentro del aviso (pasa a "Sí, eliminar")', (await confirmState(pu)).focus === 'confirm-ok-btn');
        await pu.keyboard.press('Tab'); await sleep(100);
        t.check('…y vuelve a "Cancelar" (el foco no se escapa a la página)', (await confirmState(pu)).focus === 'confirm-cancel-btn');
        await pu.keyboard.press('Escape'); await sleep(400);
        t.check('Escape cancela: el reporte sigue ahí y no se envió ninguna petición', !(await confirmState(pu)).open && !!(await cardOf(pu, N4)) && !pu._api.some(x => x.startsWith('DELETE')) && !!(await lib.getReport(token, id4)));
        await clickOwner(pu, N4, 'delete'); await sleep(400);
        await pu.mouse.click(4, 4); await sleep(400);
        t.check('tocar fuera del aviso también cancela', !(await confirmState(pu)).open && !!(await lib.getReport(token, id4)));
        await clickOwner(pu, N4, 'delete'); await sleep(400);
        await pu.click('#confirm-cancel-btn'); await sleep(400);
        t.check('el botón "Cancelar" cancela y devuelve el foco al botón "Eliminar" de la tarjeta', !(await confirmState(pu)).open && await pu.evaluate(() => document.activeElement && document.activeElement.dataset && document.activeElement.dataset.action === 'delete'));
        await clickOwner(pu, N4, 'delete'); await sleep(400);
        await pu.click('#confirm-ok-btn');
        t.check('"Sí, eliminar" → aviso "Reporte eliminado."', await waitToast(pu, /Reporte eliminado/));
        t.check('la tarjeta desaparece del feed', await waitCard(pu, N4, false));
        t.check('Firestore: el documento ya no existe', (await lib.getReport(token, id4)) === null);
        t.check('Storage: la foto del reporte también se borró', !(await inBucket(obj4)) && (await objectsOf(id4)).length === 0);
        t.check('la petición fue un DELETE a ese reporte y el scroll del fondo quedó libre', pu._api.filter(x => x.startsWith('DELETE')).join() === `DELETE /rescate/reportes/${id4}` && (await snap(pu)).overflow === '', pu._api.join(','));
        // Eliminar mientras se edita ese mismo reporte
        const N5 = NAME('Epsilon');
        await publishUi(pu, { n: N5, d: 'Perrito pequeño', e: 'perro', z: 'Iztacalco', s: 'perdido' }); await waitCard(pu, N5);
        const id5 = await idOf(pu, N5);
        await clickOwner(pu, N5, 'edit'); await sleep(600);
        await clickOwner(pu, N5, 'delete'); await sleep(400);
        await pu.click('#confirm-ok-btn');
        await waitCard(pu, N5, false); await sleep(600);
        t.check('borrar el reporte que está abierto en edición cierra el modo edición', (await panel(pu)).editing === null && (await panel(pu)).title === 'Publicar Reporte' && (await lib.getReport(token, id5)) === null);
        t.check('sin avisos nativos del navegador al eliminar', pu._dialogs.length === 0, pu._dialogs.join('|'));
        await pu.browserContext().close();

        // ────────────────────────────────────────────────────────────
        t.section('S11 · Permisos: otra persona no puede editar ni borrar; la administración sí');
        const p1 = await openSigned(users.u1);
        const N6 = NAME('Zeta');
        await publishUi(p1, { n: N6, d: 'Hurón color canela', e: 'otro', z: 'Cuauhtémoc', s: 'perdido' }, F('foto1.jpg')); await waitCard(p1, N6);
        const id6 = await idOf(p1, N6);
        const d6 = await lib.getReport(token, id6); const obj6 = lib.objectOfUrl(d6.foto_url);
        const p2 = await openSigned(users.u2);
        await waitCard(p2, N6);
        const c6 = await cardOf(p2, N6);
        t.check('otra cuenta ve el reporte pero SIN botones de autor', c6 && !c6.mine && c6.buttons.length === 0);
        const intento = (page, metodo, extra) => page.evaluate(async (m, id, ex) => {
            try { const r = await apiRescate(m, reportPath(id), ex); return { ok: true, r }; }
            catch (e) { return { ok: false, status: e.status, codigo: e.codigo, msg: e.message, texto: apiErrorMessage(e, 'hacerlo') }; }
        }, metodo, id6, extra);
        let r = await intento(p2, 'PATCH', { fields: { descripcion: 'ME LO ROBARON' } });
        t.check('PATCH de otra cuenta → 403 "no_autorizado" con mensaje claro', !r.ok && r.status === 403 && r.codigo === 'no_autorizado' && /Solo quien publicó/.test(r.texto), JSON.stringify(r));
        r = await intento(p2, 'DELETE');
        t.check('DELETE de otra cuenta → 403', !r.ok && r.status === 403 && r.codigo === 'no_autorizado', JSON.stringify(r));
        t.check('…y tampoco puede aprobar (solo la administración)', await p2.evaluate(async (id) => { try { await apiRescate('POST', reportPath(id) + '/aprobar'); return 'permitido'; } catch (e) { return e.status + ':' + e.codigo; } }, id6) === '403:no_autorizado');
        const d6b = await lib.getReport(token, id6);
        t.check('Firestore y Storage: el reporte y su foto siguen intactos', d6b.descripcion === d6.descripcion && d6b.foto_url === d6.foto_url && await inBucket(obj6) && d6b.__updateTime === d6.__updateTime);
        // Sesión de otra cuenta con botones del autor forzados por el navegador (no deben servir)
        await p2.evaluate((id) => { window.__x = id; }, id6);
        await p2.evaluate(() => { const r = state.reports.find(x => x._docId === window.__x); r.publicado_por_uid = state.currentUser.uid; renderFeed(); });
        await sleep(300);
        const cf = await cardOf(p2, N6);
        t.check('(falsificando el uid en la página aparecen los botones, pero…)', cf && cf.mine);
        await clickOwner(p2, N6, 'delete'); await sleep(400);
        await p2.click('#confirm-ok-btn');
        t.check('…el servidor lo rechaza igual: aviso de error y el reporte NO se borra', await waitToast(p2, /Solo quien publicó/) && (await lib.getReport(token, id6)) !== null && await inBucket(obj6));
        await p2.browserContext().close();
        // Sin sesión
        const anon = await newPage(UA.desktop);
        await anon.goto(url, { waitUntil: 'domcontentloaded' }); await waitFeed(anon);
        const rAnon = await anon.evaluate(async (id) => { try { await apiRescate('DELETE', reportPath(id)); return 'permitido'; } catch (e) { return e.status + ':' + e.codigo + ':' + apiErrorMessage(e, 'eliminar el reporte'); } }, id6);
        t.check('sin sesión no se puede ni intentar: "Tu sesión venció…" (no sale ninguna petición)', /401:sesion_invalida:Tu sesión venció/.test(rAnon) && anon._api.length === 0, rAnon);
        const rawDelete = await fetch(`http://127.0.0.1:5000/rescate/reportes/${id6}`, { method: 'DELETE', headers: { Origin: ORIGIN } });
        t.check('DELETE directo sin Authorization → 401', rawDelete.status === 401);
        await anon.browserContext().close();
        // Administración (correo verificado en RESCATE_ADMINS) vía backend
        const pa = await newPage(UA.desktop);
        await pa.goto(url, { waitUntil: 'domcontentloaded' }); await waitFeed(pa); await sleep(400);
        await signIn(pa, users.adm);
        await waitCard(pa, N6);
        const cad = await cardOf(pa, N6);
        t.check('la administración NO ve botones de autor en reportes ajenos (solo en el panel de Auditoría)', cad && !cad.mine && cad.buttons.length === 0);
        const rAdmin = await pa.evaluate(async (id) => { try { return { ok: true, r: await apiRescate('PATCH', reportPath(id), { fields: { descripcion: 'Hurón color canela (revisado por la administración)' } }) }; } catch (e) { return { ok: false, st: e.status, c: e.codigo }; } }, id6);
        const d6c = await lib.getReport(token, id6);
        t.check('el administrador SÍ puede editar un reporte ajeno por el backend; queda anotado como "administrador"', rAdmin.ok && d6c.descripcion.includes('revisado') && d6c.editado_por === 'administrador' && d6c.publicado_por_uid === users.u1.uid, JSON.stringify(rAdmin));
        // Aprobación desde el panel de Auditoría: se usa una semilla en cuarentena
        await pa.evaluate(() => { state.isAdmin = true; });
        await pa.evaluate((id) => approvePost(id), seeds[3]); await sleep(1500);
        const dq = await lib.getReport(token, seeds[3]);
        t.check('approvePost() aprueba por el backend: pasa a publicado, queda marcado como revisado por la administración y el documento público NO guarda correo ni uid de quien aprobó',
            dq.estado_moderacion === 'publicado' && dq.aprobado === true && dq.aprobado_por === 'administrador' && !!dq.aprobado_en && dq.revisado_por_admin === true && !!dq.revisado_en
            && !('aprobado_por_uid' in dq) && !JSON.stringify(dq).includes(users.adm.email) && !JSON.stringify(dq).includes(users.adm.uid), JSON.stringify({ m: dq.estado_moderacion, p: dq.aprobado_por }));
        await pa.evaluate((id) => { deletePost(id); }, seeds[3]); await sleep(500);
        cs = await confirmState(pa);
        t.check('deletePost() usa el aviso oscuro (no el confirm() nativo) con botón rojo', cs.open && cs.danger && /Eliminar definitivamente/.test(cs.title) && pa._dialogs.length === 0, JSON.stringify(cs));
        await pa.click('#confirm-ok-btn'); await sleep(1500);
        t.check('…al confirmar, el backend borra el reporte', (await lib.getReport(token, seeds[3])) === null);
        // Un usuario normal que fuerza el panel de administración tampoco puede
        const pb = await openSigned(users.u2);
        await pb.evaluate(() => { state.isAdmin = true; });
        const rNo = await pb.evaluate(async (id) => { try { await apiRescate('POST', reportPath(id) + '/aprobar'); return 'permitido'; } catch (e) { return e.status; } }, seeds[4]);
        t.check('un usuario normal que fuerza state.isAdmin sigue sin poder aprobar (403)', rNo === 403, String(rNo));
        await pb.browserContext().close();
        await pa.browserContext().close();
        // El autor elimina el reporte con foto: limpia
        await clickOwner(p1, N6, 'delete'); await sleep(400);
        await p1.click('#confirm-ok-btn'); await waitCard(p1, N6, false); await sleep(500);
        t.check('el autor lo elimina y la foto desaparece de Storage', (await lib.getReport(token, id6)) === null && !(await inBucket(obj6)));
        await p1.browserContext().close();

        // ────────────────────────────────────────────────────────────
        t.section('S12 · Errores y resiliencia (servidor caído, foto que falla, sesión que vence, reporte borrado por otra persona)');
        pu = await openSigned(users.u1);
        // Servidor caído
        await pu.setRequestInterception(true);
        pu.on('request', rq => { if (pu._corte && /127\.0\.0\.1:5000/.test(rq.url())) rq.abort('connectionrefused'); else rq.continue(); });
        pu._corte = true;
        const N7 = NAME('Eta');
        await fillForm(pu, { n: N7, d: 'Prueba sin servidor' });
        await pu.evaluate(() => document.getElementById('submit-btn').click());
        t.check('servidor inalcanzable → "No hay conexión con el servidor…" y el botón queda libre', await waitToast(pu, /No hay conexión con el servidor/) && await pu.evaluate(() => !document.getElementById('submit-btn').disabled && !publishFlowActive));
        t.check('…y el formulario conserva lo escrito para reintentar', await pu.evaluate((n) => document.getElementById('f-nombre').value === n, N7));
        pu._corte = false;
        // Reintento con los mismos datos: misma clave (idempotente)
        const claves = await pu.evaluate(() => { const f = readForm(); const a = draftKeyFor(f, null); const b = draftKeyFor(f, null); const f2 = { ...f, desc: f.desc + '!' }; const c = draftKeyFor(f2, null); return [a, b, c]; });
        t.check('la clave del envío se conserva si los datos son los mismos y cambia si se editan (reintento idempotente)', claves[0] === claves[1] && claves[1] !== claves[2] && /^r[0-9a-f]{24}$/.test(claves[0]), claves.join(' '));
        // Foto que no se puede guardar → ofrece publicar sin foto
        pu._api.length = 0;
        pu._falla503 = true;
        pu.removeAllListeners('request');
        pu.on('request', rq => {
            if (pu._falla503 && rq.method() === 'POST' && /127\.0\.0\.1:5000\/rescate\/reportes$/.test(rq.url())) {
                pu._falla503 = false;
                rq.respond({ status: 503, contentType: 'application/json', headers: { 'access-control-allow-origin': ORIGIN }, body: JSON.stringify({ error: 'No pude guardar la foto en este momento. Inténtalo de nuevo o publica sin foto.', codigo: 'foto_no_disponible' }) });
            } else rq.continue();
        });
        await fillForm(pu, { n: N7, d: 'Prueba con foto que falla' });
        await uploadTo(pu, F('foto1.jpg'));
        await pu.evaluate(() => document.getElementById('submit-btn').click()); await sleep(1200);
        cs = await confirmState(pu);
        t.check('si la foto no se puede guardar, pregunta: "No pudimos guardar la foto" con "Publicar sin foto" y "Cancelar"', cs.open && /No pudimos guardar la foto/.test(cs.title) && cs.ok === 'Publicar sin foto' && cs.cancel === 'Cancelar' && !cs.danger, JSON.stringify(cs));
        await pu.screenshot({ path: shot('confirm_sinfoto_desktop') });
        await pu.click('#confirm-ok-btn');
        t.check('"Publicar sin foto" publica el reporte sin la foto', await waitToast(pu, /Reporte publicado/) && await waitCard(pu, N7));
        const id7 = await idOf(pu, N7); const d7 = await lib.getReport(token, id7);
        t.check('Firestore: publicado con foto_url = null y el formulario limpio', d7.foto_url === null && await pu.evaluate(() => document.getElementById('f-nombre').value === '' && state.selectedPhoto === null));
        // Cancelar en esa pregunta no publica
        pu._falla503 = true;
        await fillForm(pu, { n: NAME('Theta'), d: 'No debe publicarse' });
        await uploadTo(pu, F('foto2.png'));
        await pu.evaluate(() => document.getElementById('submit-btn').click()); await sleep(1000);
        await pu.click('#confirm-cancel-btn'); await sleep(600);
        t.check('"Cancelar" en esa pregunta NO publica y conserva la foto y el formulario', /No se publicó el reporte/.test(await lastToast(pu)) && await pu.evaluate(() => state.selectedPhoto && state.selectedPhoto.name === 'foto2.png') && !(await lib.listReportsFull(token)).some(d => d.nombre_mascota === NAME('Theta')));
        await resetForm(pu);
        // Sesión que vence/cierra
        const cierre = await pu.evaluate(async () => { await auth.signOut(); try { await apiRescate('POST', '/rescate/reportes', { fields: { nombre_mascota: 'x' } }); return 'permitido'; } catch (e) { return e.codigo + '|' + apiErrorMessage(e, 'publicar el reporte'); } });
        t.check('sin sesión vigente: mensaje "Tu sesión venció. Cierra sesión, vuelve a entrar con Google…"', /^sesion_invalida\|Tu sesión venció/.test(cierre), cierre);
        t.check('al cerrar sesión desaparecen los botones de autor de todas las tarjetas', await pu.evaluate(() => document.querySelectorAll('.owner-btn').length === 0));
        await pu.browserContext().close();

        // Reporte borrado por otra persona mientras se edita; y cierre de sesión durante la edición
        pu = await openSigned(users.u1);
        const N8 = NAME('Iota');
        await publishUi(pu, { n: N8, d: 'Para borrar desde fuera', e: 'gato', z: 'Tláhuac' }); await waitCard(pu, N8);
        const id8 = await idOf(pu, N8);
        await clickOwner(pu, N8, 'edit'); await sleep(600);
        await lib.deleteReport(token, id8);
        t.check('si el reporte editado se borra desde otro lado, el feed en vivo lo detecta y avisa', await waitToast(pu, /ya no está disponible/) && await waitCard(pu, N8, false));
        t.check('…y el panel sale solo del modo edición', (await panel(pu)).editing === null && (await panel(pu)).title === 'Publicar Reporte');
        const N9 = NAME('Kappa');
        await publishUi(pu, { n: N9, d: 'Cerrar sesión durante la edición', e: 'perro', z: 'Milpa Alta' }); await waitCard(pu, N9);
        const id9 = await idOf(pu, N9);
        await clickOwner(pu, N9, 'edit'); await sleep(600);
        await pu.evaluate(() => signOutUser()); await sleep(1500);
        q = await panel(pu);
        t.check('cerrar sesión durante una edición sale del modo edición y vacía el formulario', q.editing === null && q.title === 'Publicar Reporte' && q.vals.n === '' && !q.banner, JSON.stringify(q));
        t.check('…y el reporte sigue publicado para todos, sin botones de autor', (await lib.getReport(token, id9)) !== null && (await cardOf(pu, N9)) && (await cardOf(pu, N9)).buttons.length === 0);
        // Reporte inexistente
        await signIn(pu, users.u1);
        const rNoExiste = await pu.evaluate(async () => { try { await apiRescate('PATCH', reportPath('noExiste1234567890'), { fields: { estado: 'encontrado' } }); return 'permitido'; } catch (e) { return e.status + ':' + e.codigo; } });
        t.check('editar un reporte que no existe → 404 "no_existe"', rNoExiste === '404:no_existe', rNoExiste);
        // Datos inválidos desde la página
        const rMal = await pu.evaluate(async (id) => { try { await apiRescate('PATCH', reportPath(id), { fields: { zona: 'Narnia' } }); return 'permitido'; } catch (e) { return e.status + ':' + e.message; } }, id9);
        t.check('el servidor valida: zona inventada → 400 con el mensaje de las 16 alcaldías', /^400:Elige una de las 16 alcaldías/.test(rMal), rMal);
        t.check('sin avisos nativos del navegador', pu._dialogs.length === 0);
        await pu.browserContext().close();

        // ────────────────────────────────────────────────────────────
        t.section('S13 · Sesión que se restaura mientras la ventana de acceso está abierta');
        page = await newPage(UA.desktop);
        await page.goto(url, { waitUntil: 'domcontentloaded' });
        await waitFeed(page); await sleep(800);
        await page.evaluate(() => { window.hasGoogle = (u) => !!u; localStorage.setItem('rescate_juramento_aceptado', '1'); });
        const N10 = NAME('Lambda');
        await fillForm(page, { n: N10, d: 'Sesión restaurada en medio del envío', z: 'Azcapotzalco' });
        await page.evaluate(() => document.getElementById('submit-btn').click()); await sleep(600);
        t.check('(visitante) ventana de acceso abierta', (await snap(page)).access);
        await page.evaluate((e, p) => auth.signInWithEmailAndPassword(e, p), users.u1.email, users.u1.password);
        await page.waitForFunction(() => !isAccessDialogOpen(), { timeout: 15000 }).catch(() => {});
        t.check('al detectarse la sesión la ventana se cierra sola y la publicación sigue su curso hasta publicarse', (await snap(page)).overflow === '' && await waitToast(page, /Reporte publicado/) && await waitCard(page, N10));
        await page.browserContext().close();

        // ────────────────────────────────────────────────────────────
        t.section('S14 · Administración y errores del feed');
        page = await newPage(UA.desktop);
        await page.goto(url, { waitUntil: 'domcontentloaded' });
        await waitFeed(page); await sleep(500);
        const adm = await page.evaluate(() => {
            const disp = () => getComputedStyle(document.getElementById('admin-audit-btn')).display; const out = [];
            checkAdminAccess(ADMIN_EMAILS[0]); out.push(disp()); checkAdminAccess('otra@persona.com'); out.push(disp());
            checkAdminAccess(ADMIN_EMAILS[1]); out.push(disp()); applySession(null); out.push(disp());
            return [out, ADMIN_EMAILS.length];
        });
        t.check('botón de Auditoría: visible solo para los correos de administración', adm[0].join() === 'flex,none,flex,none' && adm[1] === 2, JSON.stringify(adm));
        for (const [code, rx] of [['failed-precondition', /índice compuesto/], ['permission-denied', /no está disponible/], ['unavailable', /Error al cargar/], ['sin-firebase', /No pude conectar/]]) {
            const msg = await page.evaluate((c) => { renderFeedError({ code: c }); return document.getElementById('feed-grid').innerText; }, code);
            t.check(`mensaje de error del feed (${code}) con botón Reintentar`, rx.test(msg) && /Reintentar/.test(msg));
        }
        await page.evaluate(() => retryFeed());
        await waitFeed(page); await sleep(1500);
        t.check('"Reintentar" vuelve a cargar los reportes', (await snap(page)).cards > 0);
        await page.browserContext().close();

        // ────────────────────────────────────────────────────────────
        t.section('S15 · Firestore inalcanzable: no se muestra "sin reportes"');
        page = await newPage(UA.desktop);
        await page.setRequestInterception(true);
        page.on('request', r => (/firestore\.googleapis\.com/.test(r.url()) ? r.abort() : r.continue()));
        await page.goto(url, { waitUntil: 'domcontentloaded' });
        await page.waitForFunction(() => /Conectando con la Red|Error al cargar|No pude conectar/.test(document.getElementById('feed-grid').innerText), { timeout: 40000 }).catch(() => {});
        const off = await page.evaluate(() => document.getElementById('feed-grid').innerText.replace(/\s+/g, ' ').slice(0, 160));
        t.check('sin conexión con el servidor de datos → "Conectando con la Red…" (no "Aún no hay reportes")', /Conectando con la Red|Error al cargar/.test(off) && !/Aún no hay reportes/.test(off), off);
        await page.browserContext().close();

        // ────────────────────────────────────────────────────────────
        // ────────────────────────────────────────────────────────────
        // Utilidades de los escenarios nuevos (S17–S23)
        const reportBtn = (page, name) => page.evaluate((n) => {
            const c = [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n);
            return c ? { link: !!c.querySelector('button.report-link'), done: !!c.querySelector('.report-link.done'), mine: c.classList.contains('is-mine') } : null;
        }, name);
        const clickReportar = (page, name) => page.evaluate((n) => {
            const c = [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n);
            c.querySelector('button.report-link').click();
        }, name);
        const pickReason = (page, value) => page.evaluate((v) => document.querySelector(`#report-reasons input[value="${v}"]`).click(), value);
        const reportModal = (page) => page.evaluate(() => {
            const m = document.getElementById('report-modal'), card = m.querySelector('.modal-card').getBoundingClientRect();
            return { open: m.classList.contains('open'), pet: document.getElementById('report-pet-name').textContent,
                     motivos: [...document.querySelectorAll('#report-reasons input')].map(i => i.value),
                     guest: !document.getElementById('report-guest-note').hidden, send: document.getElementById('report-send-btn').textContent.trim(),
                     sendDisabled: document.getElementById('report-send-btn').disabled, overflow: document.body.style.overflow,
                     rect: { l: Math.round(card.left), r: Math.round(card.right), t: Math.round(card.top), b: Math.round(card.bottom), vw: innerWidth, vh: innerHeight },
                     scrollX: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1 };
        });
        const backendLog = fs.existsSync(backend.logPath) ? fs.readFileSync(backend.logPath, 'utf8') : '';
        const suf = (/zz_test_([0-9a-f]{6})_\*/.exec(backendLog) || [])[1];
        const COL_DEN = `zz_test_${suf}_denuncias`, COL_BLOQ = `zz_test_${suf}_bloqueados`;
        const fsDoc = async (col, id) => {
            const r = await lib.fsRequest('GET', `/${col}/${id}`, null, token).catch(() => null);
            return r && r.fields ? Object.fromEntries(Object.entries(r.fields).map(([k, v]) => [k, lib.fromFs(v)])) : null;
        };
        // Llamadas a la API real desde Node con el ID token de una cuenta desechable (para las "otras cuentas" que denuncian)
        const apiAs = async (user, method, p, body) => {
            const r = await fetch('http://127.0.0.1:5000' + p, { method, headers: { Authorization: `Bearer ${user.idToken}`, Origin: ORIGIN, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
            let data = {}; try { data = await r.json(); } catch { /* sin JSON */ }
            return { status: r.status, data };
        };
        const byName = async (name) => (await lib.listReportsFull(token)).find(d => d.nombre_mascota === name) || null;
        // La administración lee la cuarentena DIRECTO de Firestore, con las reglas de los correos del Director. La cuenta desechable de la
        // prueba no está en esa lista, así que SOLO esa lectura se alimenta desde Node (con credenciales de administración): todo lo demás
        // (tarjetas, botones, aprobar, bloquear, desbloquear) es el código real de la página y el backend real. Que las reglas dejan leer la
        // cuarentena solo a la administración lo prueba tests/test_rules.py.
        const feedQuarantineFromNode = async (page) => {
            await page.exposeFunction('nodeQuarantine', async () => (await lib.listReportsFull(token)).filter(d => d.estado_moderacion === 'cuarentena'));
            await page.evaluate(() => {
                const real = db.collection.bind(db);
                db.collection = (name) => {
                    const col = real(name), realWhere = col.where.bind(col);
                    col.where = (field, op, value) => (field === 'estado_moderacion' && op === '==' && value === 'cuarentena')
                        ? { limit: () => ({ get: async () => {
                            const docs = (await window.nodeQuarantine()).map(d => { const { __id, __updateTime, ...rest } = d; return { id: __id, data: () => rest }; });
                            return { size: docs.length, docs };
                        } }) }
                        : realWhere(field, op, value);
                    return col;
                };
            });
        };
        const openPanel = async (page) => {
            await page.evaluate(() => { state.isAdmin = true; });
            await page.evaluate(() => openAuditPanel());
            await page.waitForFunction(() => document.querySelectorAll('#admin-quarantine-list .quarantine-card').length > 0 || document.querySelector('#admin-quarantine-list .admin-empty-state'), { timeout: 30000 });
            await sleep(500);
        };
        const quarantineCards = (page) => page.evaluate(() => [...document.querySelectorAll('#admin-quarantine-list .quarantine-card')].map(c => ({
            id: c.id.replace('qcard-', ''), title: c.querySelector('.qc-title').textContent.replace(/\s+/g, ' ').trim(),
            css: [...c.classList].find(x => x.startsWith('origen-')), badge: c.querySelector('.qc-badge-cuarentena').textContent.replace(/\s+/g, ' ').trim(),
            label: c.querySelector('.qc-ia-label').textContent.replace(/\s+/g, ' ').trim(), text: c.querySelector('.qc-ia-text').textContent.trim(),
            reasons: [...c.querySelectorAll('.qc-reason-chip')].map(x => x.textContent.trim()), reviewed: !!c.querySelector('.qc-reviewed'),
            buttons: [...c.querySelectorAll('.qc-actions .qc-btn')].map(b => b.textContent.replace(/\s+/g, ' ').trim()),
        })));
        const cardNamed = async (page, name) => (await quarantineCards(page)).find(c => c.title.startsWith(name)) || null;
        const idsDeAutor = async (uid) => (await lib.listReportsFull(token)).filter(d => d.publicado_por_uid === uid);

        // ────────────────────────────────────────────────────────────
        t.section('S17 · Aligerado de fotos en el navegador: foto de celular → máx. 1200 px, JPEG y mucho más ligera');
        {
            const pg = await openSigned(users.u1);
            const NG = NAME('Grande');
            await fillForm(pg, { n: NG, d: 'Foto de celular de 4000×3000 px para probar el aligerado', z: 'Coyoacán', s: 'perdido' });
            const original = fs.statSync(F('grande.jpg')).size;
            const t0 = Date.now();
            await uploadTo(pg, F('grande.jpg'));
            await pg.waitForFunction(() => /Aligerada/.test(document.getElementById('preview-fsize').textContent), { timeout: 40000 }).catch(() => {});
            const ms = Date.now() - t0;
            const info = await pg.evaluate(async () => {
                const f = state.selectedPhoto, bmp = await createImageBitmap(f);
                return { size: f.size, type: f.type, name: f.name, w: bmp.width, h: bmp.height, nota: document.getElementById('preview-fsize').textContent.trim() };
            });
            console.log(`   (aligerar ${(original / MB).toFixed(1)} MB de 4000×3000 en Chrome tardó ${ms} ms → ${(info.size / 1024).toFixed(0)} KB)`);
            t.check(`la foto de ${(original / MB).toFixed(1)} MB se aligera sola al elegirla: JPEG de 1200×900 px (lado mayor 1200)`, info.type === 'image/jpeg' && info.w === 1200 && info.h === 900, JSON.stringify(info));
            t.check(`…y pesa una fracción: ${(info.size / 1024).toFixed(0)} KB (menos del 15 % del original y menos de 700 KB)`, info.size < original * 0.15 && info.size < 700 * 1024, JSON.stringify(info));
            t.check('…y bajo la vista previa se dice lo logrado ("Aligerada: X → Y KB · 1200×900 px") y el archivo conserva su nombre', /^Aligerada: [\d.]+ (MB|KB) → [\d.]+ (MB|KB) · 1200×900 px$/.test(info.nota) && info.name === 'grande.jpg', info.nota);
            await pg.evaluate(() => document.getElementById('submit-btn').click());
            t.check('publicar la foto aligerada → "¡Reporte publicado!"', await waitToast(pg, /Reporte publicado|en revisión/i, 60000));
            t.check('la tarjeta con la foto aparece en el feed', await waitCard(pg, NG));
            const idG = await idOf(pg, NG), dG = await lib.getReport(token, idG), objG = lib.objectOfUrl(dG && dG.foto_url), infoG = objG ? await lib.objectInfo(token, objG) : null;
            t.check('Storage: se guardaron EXACTAMENTE los bytes aligerados (no el original), como image/jpeg y con caché inmutable de un año',
                !!infoG && Number(infoG.size) === info.size && infoG.contentType === 'image/jpeg' && infoG.cacheControl === 'public, max-age=31536000, immutable',
                JSON.stringify(infoG && { size: infoG.size, ct: infoG.contentType, cc: infoG.cacheControl }));
            await pg.evaluate((n) => [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n).scrollIntoView({ block: 'center' }), NG);
            const cargada = await pg.waitForFunction((n) => {
                const c = [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n);
                const i = c && c.querySelector('img.card-photo'); return i && i.complete && i.naturalWidth > 0 ? i.naturalWidth : false;
            }, { timeout: 20000 }, NG).then(h => h.jsonValue()).catch(() => 0);
            t.check('la tarjeta descarga la foto ya aligerada (1200 px de ancho, no 4000)', cargada === 1200, String(cargada));

            // Una foto original MÁS GRANDE que el tope del servidor (8 MB) ahora sí se puede publicar: se aligera antes de subirla
            const NGi = NAME('Gigante');
            await fillForm(pg, { n: NGi, d: 'Foto original de más de 8 MB: el servidor la rechazaría tal cual', z: 'Tlalpan', s: 'encontrado' });
            await uploadTo(pg, F('gigante.png'));
            await pg.waitForFunction(() => /Aligerada/.test(document.getElementById('preview-fsize').textContent), { timeout: 60000 }).catch(() => {});
            const infoGi = await pg.evaluate(() => ({ size: state.selectedPhoto.size, type: state.selectedPhoto.type, name: state.selectedPhoto.name, nota: document.getElementById('preview-fsize').textContent.trim() }));
            t.check(`una foto original de ${(fs.statSync(F('gigante.png')).size / MB).toFixed(1)} MB (más que el tope de 8 MB del servidor) se aligera a ${(infoGi.size / 1024).toFixed(0)} KB y pasa a .jpg`,
                infoGi.type === 'image/jpeg' && infoGi.size < 8 * MB && infoGi.name === 'gigante.jpg', JSON.stringify(infoGi));
            await pg.evaluate(() => document.getElementById('submit-btn').click());
            t.check('…y se publica sin problema (el servidor jamás vio el original)', await waitToast(pg, /Reporte publicado|en revisión/i, 60000) && await waitCard(pg, NGi));

            // PNG con transparencia: el fondo transparente no debe salir negro
            await uploadTo(pg, F('transparente.png'));
            await pg.waitForFunction(() => /Aligerada/.test(document.getElementById('preview-fsize').textContent), { timeout: 30000 }).catch(() => {});
            const px = await pg.evaluate(async () => {
                const bmp = await createImageBitmap(state.selectedPhoto), c = document.createElement('canvas'); c.width = bmp.width; c.height = bmp.height;
                const g = c.getContext('2d'); g.drawImage(bmp, 0, 0);
                return { esquina: [...g.getImageData(4, 4, 1, 1).data], centro: [...g.getImageData(bmp.width / 2 | 0, bmp.height / 2 | 0, 1, 1).data], tipo: state.selectedPhoto.type };
            });
            t.check('un PNG con fondo transparente se pinta sobre blanco (no queda negro) y conserva el dibujo', px.tipo === 'image/jpeg' && px.esquina.slice(0, 3).every(v => v >= 245) && px.centro[0] > 150 && px.centro[1] < 90, JSON.stringify(px));
            await pg.evaluate(() => clearPhoto());

            // Una foto que ya es ligera se sube tal cual; un GIF SIEMPRE se convierte en foto fija (la IA solo mira el primer cuadro de una animación)
            await uploadTo(pg, F('foto1.jpg')); await sleep(500);
            const ligera = await pg.evaluate(() => ({ size: state.selectedPhoto.size, nota: document.getElementById('preview-fsize').textContent.trim() }));
            t.check('una foto que ya es ligera (y chica) se sube tal cual: sin "Aligerada" y con su peso original', ligera.size === fs.statSync(F('foto1.jpg')).size && !/Aligerada/.test(ligera.nota), JSON.stringify(ligera));
            await pg.evaluate(() => clearPhoto());
            // animado.gif (lib.js) es un GIF de DOS cuadros (negro y luego blanco), 1×1 px
            await uploadTo(pg, F('animado.gif'));
            await pg.waitForFunction(() => /Convertida en foto fija/.test(document.getElementById('preview-fsize').textContent), { timeout: 15000 }).catch(() => {});
            const gif = await pg.evaluate(() => ({ size: state.selectedPhoto.size, type: state.selectedPhoto.type, name: state.selectedPhoto.name, nota: document.getElementById('preview-fsize').textContent.trim() }));
            t.check('un GIF animado se convierte en foto fija: JPEG, se llama animado.jpg y la vista previa dice "Convertida en foto fija"', gif.type === 'image/jpeg' && gif.name === 'animado.jpg' && /^Convertida en foto fija: /.test(gif.nota), JSON.stringify(gif));
            await pg.evaluate(() => clearPhoto());
            t.check('sin errores en consola ni avisos nativos durante el aligerado', pg._errs.filter(e => !/Failed to load resource/.test(e)).length === 0 && pg._dialogs.length === 0, pg._errs.join(' | '));
            await pg.screenshot({ path: shot('foto_aligerada_desktop') });
            await pg.browserContext().close();
        }

        // ────────────────────────────────────────────────────────────
        t.section('S18 · Etapas honestas del progreso al publicar con foto (preparación → despertar → subida → revisión)');
        {
            const rec = (page) => page.evaluate(() => {
                window.__etapas = [];
                const el = document.getElementById('up-label');
                new MutationObserver(() => {
                    const txt = el.textContent, last = window.__etapas[window.__etapas.length - 1];
                    if (!last || last.txt !== txt) window.__etapas.push({ txt, ms: Math.round(performance.now()) });
                }).observe(el, { childList: true, characterData: true, subtree: true });
            });
            const etapas = (page) => page.evaluate(() => window.__etapas);
            const at = (arr, rx) => arr.findIndex(e => rx.test(e.txt));
            const contarPrecalentar = (page) => { page._warm = 0; page.on('request', r => { if (/\/precalentar/.test(r.url())) page._warm++; }); };

            // A) El servidor ya estaba despierto: NO se dice "Despertando", y la subida va antes de la revisión
            const pa1 = await openSigned(users.u1);
            contarPrecalentar(pa1);
            await pa1.evaluate(() => warmServer());
            await rec(pa1);
            const NA = NAME('EtapasA');
            const okA = await publishUi(pa1, { n: NA, d: 'Etapas con el servidor despierto', z: 'Tlalpan', s: 'encontrado' }, F('foto1.jpg'));
            const eA = await etapas(pa1);
            t.check('(servidor despierto) el reporte con foto se publica', okA && await waitCard(pa1, NA));
            t.check('(servidor despierto) primero "Conectando…", luego "Subiendo foto… 0%" y al terminar de subir "Revisando con IA y guardando…" (en ese orden)',
                eA.length >= 3 && /Conectando/.test(eA[0].txt) && at(eA, /Subiendo foto… 0%/) > 0 && at(eA, /Revisando con IA y guardando/) > at(eA, /Subiendo foto… 0%/), JSON.stringify(eA));
            t.check('(servidor despierto) NO aparece "Despertando el servidor…" ni "Preparando la foto…" (no se anuncia una espera que no existe)', at(eA, /Despertando/) === -1 && at(eA, /Preparando/) === -1, JSON.stringify(eA));
            t.check('(servidor despierto) una sola consulta a /precalentar en toda la página (la del arranque): ni repeticiones ni temporizadores', pa1._warm === 1, String(pa1._warm));
            await pa1.browserContext().close();

            // B) El servidor dormía (se simula frenando 2.8 s la respuesta de /precalentar): se dice "Despertando" y "Subiendo 0 %" NO aparece mientras tanto
            const pb1 = await newPage(UA.desktop);
            let nWarm = 0;
            await pb1.setRequestInterception(true);
            pb1.on('request', (r) => { if (/\/precalentar/.test(r.url())) { nWarm++; setTimeout(() => r.continue().catch(() => {}), 2800); } else r.continue().catch(() => {}); });
            await pb1.goto(url, { waitUntil: 'domcontentloaded' }); await waitFeed(pb1); await sleep(500);
            await signIn(pb1, users.u1);
            await rec(pb1);
            const NB = NAME('EtapasB');
            const okB = await publishUi(pb1, { n: NB, d: 'Etapas con el servidor dormido', z: 'Iztapalapa', s: 'perdido' }, F('foto2.jpg'));
            const eB = await etapas(pb1);
            t.check('(servidor dormido) el reporte se publica cuando el servidor termina de despertar', okB && await waitCard(pb1, NB));
            const iCon = at(eB, /Conectando/), iDesp = at(eB, /Despertando el servidor/), iSub = at(eB, /Subiendo foto… 0%/), iRev = at(eB, /Revisando con IA y guardando/);
            t.check('(servidor dormido) orden: Conectando → Despertando el servidor → Subiendo foto → Revisando', iCon === 0 && iDesp > iCon && iSub > iDesp && iRev > iSub, JSON.stringify(eB));
            t.check('(servidor dormido) "Subiendo foto… 0%" NO sale mientras el servidor despierta: llega ≥ 1.8 s después de "Conectando…"', iSub > 0 && eB[iSub].ms - eB[iCon].ms >= 1800, JSON.stringify(eB));
            t.check('(servidor dormido) una sola consulta a /precalentar (la de elegir la foto la reutiliza el envío)', nWarm === 1, String(nWarm));
            await pb1.browserContext().close();

            // C) La foto todavía se está aligerando cuando se pulsa Publicar (se frena el aligerado 2.2 s): "Preparando la foto…" y nada de "Subiendo"
            const pc1 = await openSigned(users.u1);
            await pc1.evaluate(() => warmServer());
            await pc1.evaluate(() => { const o = HTMLCanvasElement.prototype.toBlob; HTMLCanvasElement.prototype.toBlob = function (...a) { setTimeout(() => o.apply(this, a), 2200); }; });
            await rec(pc1);
            const NC = NAME('EtapasC');
            await fillForm(pc1, { n: NC, d: 'Publicar mientras la foto aún se prepara', z: 'Azcapotzalco', s: 'perdido' });
            await uploadTo(pc1, F('grande.jpg'));
            await pc1.evaluate(() => document.getElementById('submit-btn').click());
            const okC = await waitToast(pc1, /Reporte publicado|en revisión/i, 80000);
            const eC = await etapas(pc1);
            const jPrep = at(eC, /Preparando la foto/), jSub = at(eC, /Subiendo foto… 0%/);
            t.check('(foto aún en preparación) se publica cuando termina de aligerarse', okC && await waitCard(pc1, NC));
            t.check('(foto aún en preparación) primero "Preparando la foto…" (≥ 1.2 s) y solo después "Conectando", "Subiendo" y "Revisando"',
                jPrep === 0 && jSub > jPrep && at(eC, /Revisando con IA y guardando/) > jSub && eC[jPrep + 1].ms - eC[jPrep].ms >= 1200, JSON.stringify(eC));
            await pc1.browserContext().close();
        }

        // ────────────────────────────────────────────────────────────
        t.section('S19 · Las fotos del feed cargan en diferido (loading="lazy")');
        {
            const gl = await newPage(UA.desktop);
            await gl.goto(url, { waitUntil: 'domcontentloaded' }); await waitFeed(gl); await sleep(800);
            const lazy = await gl.evaluate(() => {
                const imgs = [...document.querySelectorAll('#feed-grid img.card-photo')];
                return { n: imgs.length, lazy: imgs.filter(i => i.getAttribute('loading') === 'lazy').length, asincrona: imgs.filter(i => i.getAttribute('decoding') === 'async').length };
            });
            t.check(`todas las fotos de las tarjetas llevan loading="lazy" y decoding="async" (${lazy.lazy}/${lazy.n} y ${lazy.asincrona}/${lazy.n})`, lazy.n >= 3 && lazy.lazy === lazy.n && lazy.asincrona === lazy.n, JSON.stringify(lazy));
            const noCargadas = await gl.evaluate(() => { const alto = innerHeight; return [...document.querySelectorAll('#feed-grid img.card-photo')].filter(i => i.getBoundingClientRect().top > alto * 3).length; });
            console.log(`   (${noCargadas} foto(s) del feed quedan a más de tres pantallas: el navegador no las descarga hasta acercarse)`);
            await gl.browserContext().close();
        }

        // ────────────────────────────────────────────────────────────
        t.section('S20 · Moderación de texto + foto con IA: una foto no apta o sin revisar deja el reporte en revisión, con la explicación');
        const NMala = NAME('FotoMala'), NMeme = NAME('FotoMeme'), NCaida = NAME('GeminiCaido');
        {
            const pm1 = await openSigned(users.u2);
            const casos = [
                [NMala,  'FOTO-MALA: la foto muestra algo que no es apto para todo público', /foto/i, 'foto no apta para todo público'],
                [NMeme,  'FOTO-MEME: la foto no tiene nada que ver con una mascota', /mascota/i, 'foto que no corresponde a un reporte de mascota'],
                [NCaida, 'GEMINI-CAIDO: el servicio de IA no responde', /No se pudo revisar la foto automáticamente/, 'IA caída: la foto no se puede revisar (se retiene, no se publica a ciegas)'],
            ];
            for (const [nombre, desc, rx, que] of casos) {
                const ok = await publishUi(pm1, { n: nombre, d: desc, e: 'perro', z: 'Coyoacán', s: 'perdido' }, F('foto2.jpg'));
                const doc = await byName(nombre);
                t.check(`${que}: aviso "en revisión", queda en cuarentena por IA y con la explicación en motivo_ia`,
                    ok && !!doc && doc.estado_moderacion === 'cuarentena' && doc.origen_cuarentena === 'ia' && doc.aprobado === false && rx.test(doc.motivo_ia || ''), JSON.stringify(doc && { m: doc.estado_moderacion, o: doc.origen_cuarentena, ia: doc.motivo_ia }));
                await sleep(300);
            }
            t.check('las tres retenidas NO aparecen en el feed del propio autor', (await snap(pm1)).names.every(n => ![NMala, NMeme, NCaida].includes(n)));
            await pm1.browserContext().close();
            const gm1 = await newPage(UA.desktop);
            await gm1.goto(url, { waitUntil: 'domcontentloaded' }); await waitFeed(gm1); await sleep(800);
            t.check('…ni en el de un visitante', (await snap(gm1)).names.every(n => ![NMala, NMeme, NCaida].includes(n)));
            await gm1.browserContext().close();
        }

        // ────────────────────────────────────────────────────────────
        t.section('S21 · "Reportar": denuncias de la comunidad (visitante, cuenta, duplicada, autodenuncia y auto-cuarentena a la 5.ª cuenta)');
        const idDen = `zz_test_${tag}_den`, idPropio = `zz_test_${tag}_propio`, NDen = NAME('Denunciado'), NPropio = NAME('PropioU1');
        await lib.createReport(token, idDen, { nombre: NDen, especie: 'perro', estado: 'perdido', zona: 'Coyoacán', contacto: '5512340000', uid: 'zz_test_uid_den' });
        await lib.createReport(token, idPropio, { nombre: NPropio, especie: 'gato', estado: 'perdido', zona: 'Tlalpan', contacto: '5512340001', uid: users.u1.uid });
        {
            // 1) Visitante sin sesión: ve el botón, elige el motivo y al enviar se le pide la cuenta de Google
            const gv = await newPage(UA.desktop);
            await gv.goto(url, { waitUntil: 'domcontentloaded' }); await waitFeed(gv); await sleep(500);
            await waitCard(gv, NDen);
            const nTar = await gv.evaluate(() => document.querySelectorAll('#feed-grid .report-card').length);
            const nRep = await gv.evaluate(() => document.querySelectorAll('#feed-grid .report-card button.report-link').length);
            t.check(`el visitante ve el botón discreto "Reportar" en las ${nTar} tarjetas (ninguna es suya)`, nTar > 0 && nRep === nTar, `${nRep}/${nTar}`);
            await clickReportar(gv, NDen); await sleep(400);
            let m = await reportModal(gv);
            t.check('al tocarlo se abre la ventana de reporte con el nombre de la mascota, los 6 motivos y el aviso para visitantes', m.open && m.pet === NDen && m.motivos.join() === 'spam,venta,falso,ofensivo,foto,otro' && m.guest && m.send === 'Iniciar sesión y enviar' && m.overflow === 'hidden', JSON.stringify(m));
            await gv.evaluate(() => document.getElementById('report-send-btn').click());
            t.check('enviar sin elegir motivo → aviso "Elige el motivo" y no sale ninguna petición', await waitToast(gv, /Elige el motivo/) && gv._api.length === 0);
            await pickReason(gv, 'spam');
            await gv.screenshot({ path: shot('reportar_modal_desktop') });
            await gv.evaluate(() => document.getElementById('report-send-btn').click()); await sleep(700);
            t.check('con motivo y sin sesión se invita a entrar con Google (ventana de acceso)', (await snap(gv)).access);
            await gv.click('#acceso-ahora-no'); await sleep(500);
            m = await reportModal(gv);
            t.check('"Ahora no": no se envía nada, la ventana de reporte sigue abierta y el botón queda libre', gv._api.filter(x => /denunciar/.test(x)).length === 0 && m.open && !m.sendDisabled && !(await snap(gv)).access, JSON.stringify(m));
            await gv.evaluate(() => document.querySelector('#report-modal .confirm-btn-cancel').click()); await sleep(300);
            m = await reportModal(gv);
            t.check('"Cancelar" cierra la ventana y libera el desplazamiento de la página', !m.open && m.overflow === '');
            await gv.browserContext().close();

            // 2) Cuenta de Google: no hay botón en las tarjetas propias; reportar queda registrado una sola vez
            const g1 = await openSigned(users.u1);
            await waitCard(g1, NDen); await waitCard(g1, NPropio);
            const bAjena = await reportBtn(g1, NDen), bPropia = await reportBtn(g1, NPropio);
            t.check('en la tarjeta de OTRA persona está "Reportar"; en la tarjeta PROPIA no', bAjena && bAjena.link && !bAjena.mine && bPropia && bPropia.mine && !bPropia.link, JSON.stringify({ bAjena, bPropia }));
            await clickReportar(g1, NDen); await sleep(300);
            t.check('con sesión el botón de enviar dice "Enviar reporte" y no sale el aviso de visitante', await g1.evaluate(() => document.getElementById('report-send-btn').textContent.trim() === 'Enviar reporte' && document.getElementById('report-guest-note').hidden));
            await pickReason(g1, 'spam');
            await g1.evaluate(() => document.getElementById('report-send-btn').click());
            t.check('enviar → "¡Gracias! Enviamos tu aviso a la administración"', await waitToast(g1, /Gracias.*administración/));
            await sleep(500);
            const hecho = await reportBtn(g1, NDen);
            t.check('la tarjeta pasa a "Reportado ✓" (sin botón) y la ventana se cierra', hecho && hecho.done && !hecho.link && !(await reportModal(g1)).open);
            t.check('salió exactamente una petición POST /denunciar', g1._api.filter(x => x === `POST /rescate/reportes/${idDen}/denunciar`).length === 1, JSON.stringify(g1._api));
            let den = await fsDoc(COL_DEN, idDen);
            t.check('Firestore (solo servidor): 1 denuncia pendiente y el motivo "spam" contado', !!den && den.total === 1 && den.pendientes === 1 && den.motivos && den.motivos.spam === 1, JSON.stringify(den));
            const auto = await g1.evaluate(async (id) => { try { await apiRescate('POST', reportPath(id) + '/denunciar', { fields: { motivo: 'spam' } }); return 'permitido'; } catch (e) { return `${e.status}:${e.codigo}:${e.message}`; } }, idPropio);
            t.check('denunciar el reporte PROPIO (forzando la petición) → 403 "No puedes reportar tu propio reporte."', auto === '403:no_autodenuncia:No puedes reportar tu propio reporte.', auto);
            await g1.browserContext().close();

            // 3) Otra sesión de la MISMA cuenta intenta reportarlo otra vez: el servidor lo recuerda
            const g1b = await openSigned(users.u1);
            await waitCard(g1b, NDen);
            await clickReportar(g1b, NDen); await sleep(300);
            await pickReason(g1b, 'falso');
            await g1b.evaluate(() => document.getElementById('report-send-btn').click());
            t.check('la misma cuenta otra vez → "Ya reportaste este reporte" y la tarjeta queda en "Reportado"', await waitToast(g1b, /Ya reportaste este reporte/) && (await reportBtn(g1b, NDen)).done);
            den = await fsDoc(COL_DEN, idDen);
            t.check('Firestore: sigue 1 sola denuncia de esa cuenta (el motivo "falso" NO se sumó)', den.total === 1 && den.pendientes === 1 && !(den.motivos && den.motivos.falso), JSON.stringify(den));
            await g1b.browserContext().close();

            // 4) Tres cuentas más denuncian por la API (4 en total: el reporte sigue publicado)
            const gw = await newPage(UA.desktop);    // un visitante mirando el feed EN VIVO
            await gw.goto(url, { waitUntil: 'domcontentloaded' }); await waitFeed(gw); await waitCard(gw, NDen);
            const resp = [];
            for (const [u, mot] of [[users.d1, 'falso'], [users.d2, 'spam'], [users.d3, 'venta']]) resp.push((await apiAs(u, 'POST', `/rescate/reportes/${idDen}/denunciar`, { motivo: mot })).status);
            let dDoc = await lib.getReport(token, idDen);
            den = await fsDoc(COL_DEN, idDen);
            t.check('3 cuentas más reportan → 4 en total: el reporte SIGUE publicado y visible', resp.join() === '200,200,200' && den.pendientes === 4 && dDoc.estado_moderacion === 'publicado' && (await waitCard(gw, NDen)));

            // 5) La 5.ª cuenta distinta (desde la página) lo manda a cuarentena y desaparece del feed en vivo
            const g2 = await openSigned(users.u2);
            await waitCard(g2, NDen);
            await clickReportar(g2, NDen); await sleep(300);
            await pickReason(g2, 'otro');
            await g2.evaluate(() => document.getElementById('report-send-btn').click());
            t.check('la 5.ª cuenta distinta reporta → "Gracias"', await waitToast(g2, /Gracias.*administración/));
            await sleep(1500);
            dDoc = await lib.getReport(token, idDen);
            t.check('AUTO-CUARENTENA: estado "cuarentena", origen "denuncias", 5 denuncias, no aprobado', dDoc.estado_moderacion === 'cuarentena' && dDoc.origen_cuarentena === 'denuncias' && dDoc.denuncias_total === 5 && dDoc.aprobado === false, JSON.stringify({ e: dDoc.estado_moderacion, o: dDoc.origen_cuarentena, n: dDoc.denuncias_total }));
            const mot = dDoc.denuncias_motivos || {};
            t.check('…con el desglose por motivo (spam ×2, falso ×1, venta ×1, otro ×1) y un resumen para la administración', mot.spam === 2 && mot.falso === 1 && mot.venta === 1 && mot.otro === 1 && /5 cuentas distintas/.test(dDoc.resumen_denuncias || ''), JSON.stringify({ mot, r: dDoc.resumen_denuncias }));
            t.check('el visitante que miraba el feed EN VIVO lo ve desaparecer (sin recargar)', await waitCard(gw, NDen, false, 20000));
            t.check('una 6.ª cuenta que llegue tarde recibe "ya está en revisión" (409)', await (async () => { const r = await apiAs(users.d4, 'POST', `/rescate/reportes/${idDen}/denunciar`, { motivo: 'spam' }); return r.status === 409 && r.data.codigo === 'no_publicado' && /ya está en revisión/.test(r.data.error); })());
            await g2.browserContext().close();
            await gw.browserContext().close();
        }

        // ────────────────────────────────────────────────────────────
        t.section('S22 · Panel de Auditoría: cuarentena por IA y por denuncias, aprobar sin recaída, Bloquear Autor y autores bloqueados');
        const idUbA = `zz_test_${tag}_uba`, idUbB = `zz_test_${tag}_ubb`, NUbA = NAME('UbRetenido'), NUbB = NAME('UbPublicado');
        await lib.createReport(token, idUbA, { nombre: NUbA, especie: 'perro', estado: 'perdido', zona: 'Coyoacán', contacto: '5512340002', uid: users.ub.uid, moderacion: 'cuarentena', motivo_ia: 'Simulado: lenguaje sospechoso en la descripción.', extra: { origen_cuarentena: 'ia' } });
        await lib.createReport(token, idUbB, { nombre: NUbB, especie: 'gato', estado: 'encontrado', zona: 'Tlalpan', contacto: '5512340003', uid: users.ub.uid });
        {
            const gw2 = await newPage(UA.desktop);    // visitante con el feed en vivo (ve si lo aprobado reaparece)
            await gw2.goto(url, { waitUntil: 'domcontentloaded' }); await waitFeed(gw2); await sleep(500);
            const ap = await openSigned(users.adm);
            await feedQuarantineFromNode(ap);
            await openPanel(ap);
            const todos = await lib.listReportsFull(token);
            const enCuarentena = todos.filter(d => d.estado_moderacion === 'cuarentena');
            const esperado = { ia: 0, denuncias: 0, autor_bloqueado: 0 };
            enCuarentena.forEach(d => { esperado[['ia', 'denuncias', 'autor_bloqueado'].includes(d.origen_cuarentena) ? d.origen_cuarentena : 'ia']++; });
            const cards = await quarantineCards(ap);
            const chips = await ap.evaluate(() => [...document.querySelectorAll('#admin-origin-chips .origin-chip')].map(c => c.textContent.trim()));
            const pn = await ap.evaluate(() => ({ open: document.getElementById('admin-panel-overlay').classList.contains('open'), tabs: [...document.querySelectorAll('.admin-tab')].map(b => b.textContent.replace(/\s+/g, ' ').trim()),
                count: document.getElementById('admin-quarantine-count').textContent.trim(), tabN: document.getElementById('admin-tab-n-cuarentena').textContent.trim(), blockedHidden: document.getElementById('admin-section-bloqueados').hidden }));
            t.check(`el panel abre con dos pestañas ("En cuarentena" y "Autores bloqueados"), el contador (${pn.tabN}) y ${cards.length} tarjetas`, pn.open && pn.tabs.length === 2 && /cuarentena/i.test(pn.tabs[0]) && /bloqueados/i.test(pn.tabs[1]) && pn.blockedHidden && cards.length === enCuarentena.length && pn.tabN === String(enCuarentena.length), JSON.stringify(pn));
            t.check('desglose por origen en fichas: 🚩 por denuncias, 🤖 por IA (y ⛔ autor bloqueado cuando hay) con los totales reales',
                (esperado.denuncias === 0 || chips.some(c => c === `🚩 Por denuncias: ${esperado.denuncias}`)) && chips.some(c => c === `🤖 Por IA: ${esperado.ia}`) && chips.length === Object.values(esperado).filter(n => n > 0).length, JSON.stringify({ chips, esperado }));
            const cDen = await cardNamed(ap, NDen), cMala = await cardNamed(ap, NMala), cCaida = await cardNamed(ap, NCaida), cUbA = await cardNamed(ap, NUbA);
            t.check('reporte en cuarentena por DENUNCIAS: insignia 🚩, "Denuncias de la comunidad · 5 cuentas distintas", resumen y motivos con su conteo',
                !!cDen && cDen.css === 'origen-denuncias' && /Denuncias/.test(cDen.badge) && /Denuncias de la comunidad · 5 cuentas distintas/.test(cDen.label) && /5 cuentas distintas/.test(cDen.text)
                && ['Spam o publicidad ×2', 'Reporte falso o engañoso ×1', 'Venta o cobro por el animal ×1', 'Otro motivo ×1'].every(x => cDen.reasons.includes(x)), JSON.stringify(cDen));
            t.check('reporte retenido por la IA con foto no apta: insignia 🤖, "Análisis IA" y la explicación de la IA visible', !!cMala && cMala.css === 'origen-ia' && /IA/.test(cMala.badge) && cMala.label === 'Análisis IA' && /la foto muestra contenido explícito/.test(cMala.text), JSON.stringify(cMala));
            t.check('reporte con IA caída: la explicación dice que no se pudo revisar la foto', !!cCaida && cCaida.css === 'origen-ia' && /No se pudo revisar la foto automáticamente/.test(cCaida.text), JSON.stringify(cCaida));
            t.check('cada tarjeta ofrece "Aprobar", "Bloquear Autor" y "Eliminar Definitivamente" (en ese orden)', cards.length > 0 && cards.filter(c => c.buttons.join('|') === 'Aprobar|Bloquear Autor|Eliminar Definitivamente').length === cards.length, JSON.stringify(cards.map(c => c.buttons)));
            // La administración tiene que poder VER la foto que retuvo la IA: miniatura difuminada y un toque la revela
            const foto = await ap.evaluate(async (id) => {
                const c = document.getElementById('qcard-' + id), btn = c && c.querySelector('.qc-photo-btn'), img = btn && btn.querySelector('img');
                if (!btn || !img) return { hay: false, sinFoto: c ? c.querySelectorAll('.qc-photo').length : -1 };
                if (!img.complete) await new Promise((ok) => { img.addEventListener('load', ok, { once: true }); img.addEventListener('error', ok, { once: true }); setTimeout(ok, 15000); });
                const antes = { blur: getComputedStyle(img).filter, pulsado: btn.getAttribute('aria-pressed'), ancho: img.naturalWidth, oculta: btn.closest('.qc-photo').hidden };
                btn.click();
                const despues = { blur: getComputedStyle(img).filter, pulsado: btn.getAttribute('aria-pressed'), revelada: btn.classList.contains('revealed') };
                btn.click();
                const otraVez = { blur: getComputedStyle(img).filter, pulsado: btn.getAttribute('aria-pressed') };
                return { hay: true, src: img.getAttribute('src'), etiqueta: btn.getAttribute('aria-label'), antes, despues, otraVez };
            }, cMala.id);
            const sinFotoCards = await ap.evaluate(() => [...document.querySelectorAll('#admin-quarantine-list .quarantine-card')].filter(c => !c.querySelector('.qc-photo-btn')).length);
            t.check('el reporte con foto retenida muestra la miniatura DIFUMINADA (blur), cargada, con botón accesible; un toque la revela y otro la vuelve a difuminar',
                foto.hay && /^https:\/\/firebasestorage\.googleapis\.com\//.test(foto.src) && /Mostrar u ocultar la foto/.test(foto.etiqueta) && /blur/.test(foto.antes.blur) && foto.antes.pulsado === 'false' && foto.antes.ancho > 0 && foto.antes.oculta === false
                && foto.despues.revelada === true && foto.despues.pulsado === 'true' && foto.despues.blur === 'none' && /blur/.test(foto.otraVez.blur) && foto.otraVez.pulsado === 'false', JSON.stringify(foto));
            t.check('las tarjetas de reportes SIN foto no llevan miniatura (ni hueco)', sinFotoCards > 0, String(sinFotoCards));
            await ap.screenshot({ path: shot('panel_auditoria_desktop') });

            // Aprobar el reporte de las denuncias: vuelve al feed y las denuncias de antes ya no lo ocultan otra vez
            await ap.evaluate((id) => document.getElementById('btn-approve-' + id).click(), idDen);
            t.check('"Aprobar" (reporte con denuncias) → aviso de aprobado y la tarjeta sale de la cuarentena', await waitToast(ap, /Reporte aprobado/) && await ap.waitForFunction((id) => !document.getElementById('qcard-' + id), { timeout: 8000 }, idDen).then(() => true).catch(() => false));
            const aprobado = await lib.getReport(token, idDen);
            t.check('el reporte queda PUBLICADO y marcado "revisado por la administración"; el documento público no guarda quién aprobó y se borran los campos de cuarentena',
                aprobado.estado_moderacion === 'publicado' && aprobado.aprobado === true && aprobado.aprobado_por === 'administrador' && aprobado.revisado_por_admin === true
                && !('aprobado_por_uid' in aprobado) && !('origen_cuarentena' in aprobado) && !('denuncias_total' in aprobado) && !('resumen_denuncias' in aprobado) && !JSON.stringify(aprobado).includes(users.adm.uid), JSON.stringify(aprobado));
            t.check('el visitante lo ve REAPARECER en el feed en vivo', await waitCard(gw2, NDen, true, 20000));
            let den2 = await fsDoc(COL_DEN, idDen);
            t.check('Firestore (solo servidor): denuncias pendientes a cero, 5 marcadas como revisadas y quién revisó guardado fuera del documento público', !!den2 && den2.pendientes === 0 && den2.revisadas === 5 && den2.revisado_por_admin === true && den2.revisado_por_uid === users.adm.uid, JSON.stringify(den2));
            const nueva = await apiAs(users.d4, 'POST', `/rescate/reportes/${idDen}/denunciar`, { motivo: 'spam' });
            const repetida = await apiAs(users.u2, 'POST', `/rescate/reportes/${idDen}/denunciar`, { motivo: 'spam' });
            const tras = await lib.getReport(token, idDen);
            t.check('SIN RECAÍDA: una cuenta nueva reporta (1 denuncia) y sigue publicado; quien ya había reportado recibe "ya reportaste" aunque el reporte se haya aprobado', nueva.status === 200 && repetida.status === 409 && repetida.data.codigo === 'ya_denunciado' && tras.estado_moderacion === 'publicado' && (await fsDoc(COL_DEN, idDen)).pendientes === 1);

            // Bloquear Autor: confirmación, cancelar no bloquea, confirmar oculta sus reportes y lo lista en "Autores bloqueados"
            await ap.evaluate(() => loadQuarantinePosts()); await sleep(900);
            const ubAntes = await idsDeAutor(users.ub.uid);
            t.check('(el autor de prueba tiene 2 reportes: uno en cuarentena y uno publicado)', ubAntes.length === 2 && ubAntes.filter(d => d.estado_moderacion === 'cuarentena').length === 1 && ubAntes.filter(d => d.estado_moderacion === 'publicado').length === 1);
            await ap.evaluate((id) => document.getElementById('btn-block-' + id).click(), idUbA); await sleep(500);
            let bm = await ap.evaluate(() => ({ open: document.getElementById('block-modal').classList.contains('open'), sub: document.getElementById('block-modal-sub').textContent,
                acciones: [...document.querySelectorAll('#block-modal input[name="block-action"]')].map(i => i.value + (i.checked ? '*' : '')), send: document.getElementById('block-send-btn').textContent.trim(), overflow: document.body.style.overflow }));
            t.check('"Bloquear Autor" pide CONFIRMACIÓN: ventana con el nombre, las 3 opciones (ocultar marcada por omisión) y el botón rojo "Sí, bloquear autor"', bm.open && /Prueba Automática/.test(bm.sub) && /ya no podrá publicar, editar ni reportar/.test(bm.sub) && bm.acciones.join() === 'ocultar*,ninguna,eliminar' && bm.send === 'Sí, bloquear autor' && bm.overflow === 'hidden', JSON.stringify(bm));
            await ap.screenshot({ path: shot('bloquear_autor_desktop') });
            await ap.evaluate(() => document.querySelector('#block-modal .confirm-btn-cancel').click()); await sleep(300);
            t.check('"Cancelar" no bloquea a nadie (no sale la petición y no hay documento de bloqueo)', !(await ap.evaluate(() => document.getElementById('block-modal').classList.contains('open'))) && ap._api.filter(x => /admin\/bloquear/.test(x)).length === 0 && (await fsDoc(COL_BLOQ, users.ub.uid)) === null);
            await ap.evaluate((id) => document.getElementById('btn-block-' + id).click(), idUbA); await sleep(400);
            await ap.type('#block-motivo', 'publicidad repetida');
            await ap.evaluate(() => document.getElementById('block-send-btn').click());
            t.check('confirmar → "⛔ Autor bloqueado. Se ocultaron 1 reporte suyo."', await waitToast(ap, /Autor bloqueado\. Se ocultaron 1 reporte suyo/));
            await sleep(1200);
            const bq = await fsDoc(COL_BLOQ, users.ub.uid), ubB = await lib.getReport(token, idUbB), ubA = await lib.getReport(token, idUbA);
            t.check('el bloqueo queda guardado (solo servidor) con acción, motivo y cuántos reportes afectó', !!bq && bq.accion === 'ocultar' && bq.reportes_afectados === 1 && bq.motivo === 'publicidad repetida' && bq.bloqueado_por_uid === users.adm.uid, JSON.stringify(bq));
            t.check('su reporte publicado pasó a cuarentena con origen "autor_bloqueado"; el que ya estaba retenido por IA sigue igual', ubB.estado_moderacion === 'cuarentena' && ubB.origen_cuarentena === 'autor_bloqueado' && ubA.estado_moderacion === 'cuarentena' && ubA.origen_cuarentena === 'ia');
            const cUbB = await cardNamed(ap, NUbB);
            t.check('el panel se actualiza: la tarjeta del reporte ocultado muestra "⛔ Autor bloqueado" y la pestaña "Autores bloqueados" cuenta 1', !!cUbB && cUbB.css === 'origen-bloqueado' && /Autor bloqueado/.test(cUbB.badge) && await ap.evaluate(() => document.getElementById('admin-tab-n-bloqueados').textContent.trim() === '1'));
            await ap.evaluate(() => showAdminTab('bloqueados')); await sleep(300);
            const bl = await ap.evaluate(() => ({ visible: !document.getElementById('admin-section-bloqueados').hidden, quarHidden: document.getElementById('admin-section-cuarentena').hidden,
                cards: [...document.querySelectorAll('#admin-blocked-list .blocked-card')].map(c => ({ name: c.querySelector('.blocked-name').textContent.trim(), meta: c.querySelector('.blocked-meta').textContent.replace(/\s+/g, ' ').trim(), btn: c.querySelector('button').textContent.trim() })),
                count: document.getElementById('admin-blocked-count').textContent.trim() }));
            t.check('vista compacta de bloqueados: nombre, motivo, qué pasó con sus reportes y botón "Desbloquear"', bl.visible && bl.quarHidden && bl.cards.length === 1 && /Prueba Automática/.test(bl.cards[0].name) && /Motivo: publicidad repetida/.test(bl.cards[0].meta) && /Sus reportes se ocultaron \(1\)/.test(bl.cards[0].meta) && bl.cards[0].btn === 'Desbloquear' && /1 autor bloqueado/.test(bl.count), JSON.stringify(bl));
            await ap.screenshot({ path: shot('autores_bloqueados_desktop') });

            // El autor bloqueado ya no puede publicar, editar ni reportar (mensaje claro)
            const pbk = await openSigned(users.ub);
            await fillForm(pbk, { n: NAME('NoDeberiaPublicar'), d: 'Intento de publicar estando bloqueado' });
            await pbk.evaluate(() => document.getElementById('submit-btn').click());
            t.check('el autor bloqueado intenta PUBLICAR → aviso claro "tu cuenta fue bloqueada por la administración" y no se crea nada', await waitToast(pbk, /Tu cuenta fue bloqueada por la administración/) && (await lib.listReportsFull(token)).filter(d => d.nombre_mascota === NAME('NoDeberiaPublicar')).length === 0);
            await waitCard(pbk, NDen);
            await clickReportar(pbk, NDen); await sleep(300);
            await pickReason(pbk, 'spam');
            await pbk.evaluate(() => document.getElementById('report-send-btn').click());
            t.check('…y al intentar REPORTAR a otra persona recibe el mismo aviso', await waitToast(pbk, /Tu cuenta fue bloqueada por la administración/));
            const edit = await apiAs(users.ub, 'PATCH', `/rescate/reportes/${idUbB}`, { descripcion: 'edición de bloqueado' });
            t.check('…y editar sus reportes por la API → 403 "cuenta_bloqueada"', edit.status === 403 && edit.data.codigo === 'cuenta_bloqueada');

            // Desbloquear (con confirmación) y comprobar que vuelve a poder publicar
            await ap.evaluate(() => document.querySelector('#admin-blocked-list .blocked-card button').click()); await sleep(500);
            const cb = await confirmState(ap);
            t.check('"Desbloquear" pide confirmación con el aviso oscuro (no el confirm() nativo)', cb.open && /Desbloquear a este autor/.test(cb.title) && !cb.danger && ap._dialogs.length === 0, JSON.stringify(cb));
            await ap.click('#confirm-ok-btn');
            t.check('confirmar → "🔓 Autor desbloqueado."', await waitToast(ap, /Autor desbloqueado/));
            await sleep(1000);
            const vacio = await ap.evaluate(() => ({ count: document.getElementById('admin-blocked-count').textContent.trim(), n: document.getElementById('admin-tab-n-bloqueados').textContent.trim(), cards: document.querySelectorAll('#admin-blocked-list .blocked-card').length }));
            t.check('la lista de bloqueados queda vacía ("No hay autores bloqueados") y el bloqueo desaparece de Firestore', vacio.cards === 0 && vacio.n === '0' && /No hay autores bloqueados/.test(vacio.count) && (await fsDoc(COL_BLOQ, users.ub.uid)) === null, JSON.stringify(vacio));
            t.check('sus reportes ocultados SIGUEN en cuarentena hasta que la administración los apruebe', (await lib.getReport(token, idUbB)).estado_moderacion === 'cuarentena');
            const NUbOk = NAME('UbDesbloqueado');
            t.check('el autor desbloqueado vuelve a poder publicar', await publishUi(pbk, { n: NUbOk, d: 'Ya desbloqueado por la administración', z: 'Coyoacán' }) && await waitCard(pbk, NUbOk));
            t.check('sin avisos nativos durante todo el flujo de administración', ap._dialogs.length === 0 && pbk._dialogs.length === 0);
            await pbk.browserContext().close();
            await ap.browserContext().close();
            await gw2.browserContext().close();
        }

        // ────────────────────────────────────────────────────────────
        t.section('S23 · Móvil (390×844): ventana de reporte, panel de auditoría y bloqueo de autor sin desbordes');
        const idMq = `zz_test_${tag}_mq`, NMq = NAME('MovilRetenido');
        await lib.createReport(token, idMq, { nombre: NMq, especie: 'perro', estado: 'perdido', zona: 'Cuauhtémoc', contacto: '5512340004', uid: users.ub.uid, moderacion: 'cuarentena',
            motivo_ia: 'Simulado: la descripción tiene un texto muy largo para comprobar que el panel no se desborda en pantallas angostas: ' + 'palabra '.repeat(40), extra: { origen_cuarentena: 'ia' } });
        {
            const gm = await newPage(UA.safariIOS, { mobile: true });
            await gm.goto(url, { waitUntil: 'domcontentloaded' }); await waitFeed(gm); await waitCard(gm, NDen); await sleep(500);
            const cardRepRect = await gm.evaluate((n) => {
                const c = [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n);
                c.scrollIntoView({ block: 'center' }); const a = c.getBoundingClientRect(), b = c.querySelector('button.report-link').getBoundingClientRect();
                return { cardR: Math.round(a.right), btnR: Math.round(b.right), btnL: Math.round(b.left), vw: innerWidth, h: Math.round(b.height) };
            }, NDen);
            t.check('en móvil el botón "Reportar" cabe dentro de la tarjeta y de la pantalla', cardRepRect.btnR <= cardRepRect.cardR + 1 && cardRepRect.btnL >= 0 && cardRepRect.btnR <= cardRepRect.vw, JSON.stringify(cardRepRect));
            await clickReportar(gm, NDen); await sleep(500);
            const mm = await reportModal(gm);
            t.check('la ventana de reporte cabe en la pantalla del celular (sin desborde horizontal ni salirse por abajo)', mm.open && mm.rect.l >= 0 && mm.rect.r <= mm.rect.vw && mm.rect.b <= mm.rect.vh && !mm.scrollX, JSON.stringify(mm));
            const alto = await gm.evaluate(() => [...document.querySelectorAll('#report-modal .confirm-btn, #report-reasons .report-reason')].map(e => Math.round(e.getBoundingClientRect().height)));
            t.check('los motivos y botones son cómodos de tocar (≥ 36 px de alto)', alto.length >= 8 && alto.every(h => h >= 36), JSON.stringify(alto));
            await gm.screenshot({ path: shot('reportar_modal_mobile') });
            await gm.browserContext().close();

            const am = await openSigned(users.adm, { mobile: true, ua: UA.safariIOS });
            await feedQuarantineFromNode(am);
            await openPanel(am);
            const ovp = await am.evaluate(() => {
                const card = document.getElementById('admin-panel-card').getBoundingClientRect(), pageW = document.documentElement.clientWidth;
                const fuera = [...document.querySelectorAll('#admin-panel-card .qc-btn, #admin-panel-card .admin-tab, #admin-panel-card .origin-chip')].filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && (r.right > card.right + 1 || r.left < card.left - 1); }).length;
                // Dentro de CADA tarjeta de cuarentena: insignia de origen, título, datos, análisis, motivos y botones no pueden salirse de su borde
                const fueraTarjeta = [...document.querySelectorAll('#admin-quarantine-list .quarantine-card')].reduce((n, c) => {
                    const cr = c.getBoundingClientRect();
                    return n + [...c.querySelectorAll('.qc-badge-cuarentena, .qc-btn, .qc-title, .qc-meta, .qc-ia-text, .qc-reason-chip')]
                        .filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && (r.right > cr.right - 1 || r.left < cr.left + 1); }).length;
                }, 0);
                return { sw: document.documentElement.scrollWidth, cw: pageW, panelR: Math.round(card.right), fuera, fueraTarjeta, tabs: document.querySelectorAll('.admin-tab').length, cards: document.querySelectorAll('#admin-quarantine-list .quarantine-card').length };
            });
            t.check('panel de auditoría en móvil: sin desborde horizontal, y pestañas, fichas, insignias y botones dentro del panel y de su tarjeta', ovp.sw <= ovp.cw + 1 && ovp.fuera === 0 && ovp.fueraTarjeta === 0 && ovp.tabs === 2 && ovp.cards > 0 && ovp.panelR <= ovp.cw + 1, JSON.stringify(ovp));
            await am.evaluate((id) => document.getElementById('qcard-' + id).scrollIntoView({ block: 'start' }), idMq); await sleep(500);
            await am.screenshot({ path: shot('panel_auditoria_mobile') });
            await am.evaluate((id) => document.getElementById('btn-block-' + id).click(), idMq); await sleep(500);
            const bmm = await am.evaluate(() => { const r = document.querySelector('#block-modal .modal-card').getBoundingClientRect(); return { open: document.getElementById('block-modal').classList.contains('open'), l: Math.round(r.left), r: Math.round(r.right), b: Math.round(r.bottom), vw: innerWidth, vh: innerHeight, sx: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1 }; });
            t.check('la ventana de bloqueo también cabe en el celular', bmm.open && bmm.l >= 0 && bmm.r <= bmm.vw && bmm.b <= bmm.vh && !bmm.sx, JSON.stringify(bmm));
            await am.screenshot({ path: shot('bloquear_autor_mobile') });
            await am.evaluate(() => document.querySelector('#block-modal .confirm-btn-cancel').click()); await sleep(300);
            t.check('en móvil, cancelar tampoco bloquea a nadie', (await fsDoc(COL_BLOQ, users.ub.uid)) === null && am._api.filter(x => /admin\/bloquear/.test(x)).length === 0);
            await am.browserContext().close();
        }

        // ────────────────────────────────────────────────────────────
        t.section('S16 · Capturas para revisión visual (escritorio y móvil)');
        {
            const pm = await openSigned(users.u1, { mobile: true, ua: UA.safariIOS });
            const NM = NAME('Movil');
            await publishUi(pm, { n: NM, d: 'Reporte de prueba para la captura móvil: perrito café con collar rojo y mancha blanca en el pecho.', e: 'perro', z: 'Coyoacán', s: 'perdido' }, F('foto1.jpg'));
            await waitCard(pm, NM); await sleep(1200);
            await pm.evaluate((n) => [...document.querySelectorAll('#feed-grid .report-card')].find(x => x.querySelector('.card-pet-name').textContent === n).scrollIntoView({ block: 'start' }), NM); await sleep(900);
            await pm.screenshot({ path: shot('feed_owner_mobile') });
            await clickOwner(pm, NM, 'edit'); await sleep(1400);
            await pm.screenshot({ path: shot('edit_mode_mobile') });
            await pm.evaluate(() => { cancelEdit(); }); await sleep(500);
            await clickOwner(pm, NM, 'delete'); await sleep(700);
            await pm.screenshot({ path: shot('confirm_delete_mobile') });
            t.check('capturas móviles generadas (tarjeta propia, modo edición y aviso de eliminar)', fs.existsSync(shot('feed_owner_mobile')) && fs.existsSync(shot('edit_mode_mobile')) && fs.existsSync(shot('confirm_delete_mobile')));
            const ov = await pm.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
            t.check('en móvil no hay desbordamiento horizontal con el aviso abierto', ov.sw <= ov.cw + 1, JSON.stringify(ov));
            await pm.click('#confirm-ok-btn'); await waitCard(pm, NM, false);
            await pm.browserContext().close();
        }
    } catch (e) {
        t.check('el guion de pruebas terminó sin excepciones', false, String(e && e.stack || e).slice(0, 900));
    } finally {
        // ───────────────── Limpieza garantizada y verificación de que lo REAL no se tocó ─────────────────
        // Un fallo al limpiar o al verificar NO puede quedarse en un aviso suelto: es una FALLA de la prueba (así «N/N correctas» nunca
        // significa «la limpieza ni siquiera corrió»; el 2026-12-08 un token caducado dejó 24 reportes de prueba en el feed público y el
        // resumen decía 290/290). Cada paso va por separado para que uno que falle no impida los demás, y lo PÚBLICO se borra primero.
        const fallosLimpieza = [];
        const paso = async (nombre, fn) => {
            try { await fn(); } catch (e) { fallosLimpieza.push(`${nombre}: ${e && e.message || e}`); console.log(`limpieza (${nombre}):`, e && e.message || e); }
        };
        const uids = Object.values(users).map(u => u.uid);
        await paso('reportes de prueba', async () => {
            for (const d of await lib.listReportsFull(token)) {
                if (!(String(d.__id).startsWith('zz_test_') || uids.includes(d.publicado_por_uid))) continue;
                await paso(`borrar el reporte ${d.__id}`, () => lib.deleteReport(token, d.__id));                       // 1.º: sale del feed público
                await paso(`borrar las fotos del reporte ${d.__id}`, async () => {
                    for (const o of await lib.listObjects(token, `red_rescate/${d.__id}-`)) await lib.deleteObject(token, o);
                    if (d.foto_url) { const o = lib.objectOfUrl(d.foto_url); if (o) await lib.deleteObject(token, o); }
                });
            }
        });
        await paso('fotos con prefijo de prueba', async () => { for (const o of await lib.listObjects(token, 'red_rescate/zz_test_')) await lib.deleteObject(token, o); });
        await paso('colecciones aisladas del backend de prueba', async () => {
            const log = backend && fs.existsSync(backend.logPath) ? fs.readFileSync(backend.logPath, 'utf8') : '';
            const m = /zz_test_([0-9a-f]{6})_\*/.exec(log);
            if (m) { let n = 0; for (const c of ['usuarios', 'cupones', 'blog', 'buzon', 'pagos', 'denuncias', 'bloqueados']) n += await lib.wipeTestCollection(token, `zz_test_${m[1]}_${c}`); console.log(`\nLimpieza: ${n} documentos de las colecciones aisladas del backend de prueba`); }
        });
        lib.stopBackend(backend);
        for (const [nombre, u] of Object.entries(users)) await paso(`borrar la cuenta desechable ${nombre}`, () => lib.deleteThrowawayUser(u));
        await paso('verificación de la limpieza', async () => {
            const after = await lib.listReportsFull(token);
            const restantes = after.filter(d => String(d.__id).startsWith('zz_test_') || Object.values(users).some(u => u.uid === d.publicado_por_uid));
            const realAfter = Object.fromEntries(after.filter(d => !String(d.__id).startsWith('zz_test_') && !Object.values(users).some(u => u.uid === d.publicado_por_uid)).map(d => [d.__id, d.__updateTime]));
            const iguales = JSON.stringify(Object.entries(realBefore).sort()) === JSON.stringify(Object.entries(realAfter).sort());
            const huerfanas = (await lib.listObjects(token, 'red_rescate/')).filter(n => /^red_rescate\/(zz_test_|r[0-9a-f]{24}-)/.test(n) && !realBefore[n.split('/')[1].split('-')[0]]);
            t.check(`limpieza: 0 documentos de prueba restantes en red_rescate (quedan ${restantes.length})`, restantes.length === 0, restantes.map(d => d.__id).join(','));
            t.check('limpieza: 0 fotos de prueba restantes en Storage', huerfanas.length === 0, huerfanas.join(','));
            t.check(`los ${Object.keys(realBefore).length} reportes REALES siguen exactamente iguales (mismo updateTime, incluido Miaurranito)`, iguales, JSON.stringify({ antes: realBefore, despues: realAfter }));
            console.log(`Total de documentos en red_rescate tras la limpieza = ${after.length}`);
        });
        t.check('limpieza: todos los pasos de borrado y de verificación terminaron sin errores', fallosLimpieza.length === 0, fallosLimpieza.join(' | '));
        await browser.close();
        server.close();
    }
    process.exit(t.summary() ? 0 : 1);
})();
