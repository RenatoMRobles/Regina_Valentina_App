// Compila (sin ejecutar) cada <script> en línea de un HTML para detectar errores de sintaxis antes de desplegar.
// Uso: node tests/check_js.js frontend/index.html frontend/rescate.html
const fs = require('fs');
const vm = require('vm');

let fallos = 0;
for (const ruta of process.argv.slice(2)) {
    const html = fs.readFileSync(ruta, 'utf8');
    const re = /<script\b([^>]*)>([\s\S]*?)<\/script>/gi;
    let m, n = 0, lineas = 0;
    while ((m = re.exec(html)) !== null) {
        const attrs = m[1] || '';
        if (/\bsrc\s*=/.test(attrs)) continue;                       // script externo
        if (/type\s*=\s*["']?(application\/(ld\+)?json|text\/template)/i.test(attrs)) continue;   // datos, no código
        const codigo = m[2];
        if (!codigo.trim()) continue;
        n++;
        const desplazamiento = html.slice(0, m.index + m[0].indexOf('>') + 1).split('\n').length - 1;
        lineas += codigo.split('\n').length;
        try {
            new vm.Script(codigo, { filename: ruta, lineOffset: desplazamiento });
        } catch (e) {
            fallos++;
            console.log(`SINTAXIS ✗ ${ruta}: ${e.name}: ${e.message}`);
            console.log(String(e.stack).split('\n').slice(0, 4).join('\n'));
        }
    }
    console.log(`${ruta.split(/[\\/]/).pop()}: ${n} script(s) en línea, ${lineas} líneas de JS revisadas`);
}
process.exit(fallos ? 1 : 0);
