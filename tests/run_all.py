"""Corre todas las verificaciones del proyecto, en orden, y resume el resultado.

Uso (desde la raíz del repositorio):
    python tests/run_all.py            compilación + sintaxis JS + batería del backend + reglas de Firestore/Storage
    python tests/run_all.py --rapido   solo compilación y sintaxis JS (sin red ni Google Cloud; segundos)
    python tests/run_all.py --e2e      además, las pruebas de navegador con Chrome real (escritorio y móvil)
    python tests/run_all.py --prod     además, la prueba de humo contra PRODUCCIÓN (solo después de un despliegue; ver README)

Código de salida 0 = todo en verde. Ver tests/README.md para los requisitos.
"""
import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

for _flujo in (sys.stdout, sys.stderr):
    _flujo.reconfigure(encoding='utf-8', errors='replace')

REPO = Path(__file__).resolve().parent.parent
TESTS = REPO / 'tests'
E2E = TESTS / 'e2e'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--rapido', action='store_true', help='solo compilación y sintaxis JS (sin red)')
    ap.add_argument('--e2e', action='store_true', help='incluye las pruebas de navegador con Chrome real')
    ap.add_argument('--prod', action='store_true', help='incluye la prueba de humo contra producción (crea y borra datos de prueba aislados y usa IA real)')
    args = ap.parse_args()

    node = shutil.which('node')
    py = sys.executable
    pasos = [
        ('Compilación estricta de backend/app.py', [py, '-W', 'error', '-m', 'py_compile', 'backend/app.py'], REPO, {}),
        # Cloud Run corre el Python del Dockerfile (3.11) y aquí se programa con 3.12: lo que 3.12 acepta y 3.11 rechaza
        # (barras invertidas o comillas repetidas dentro de las llaves de una f-string) tumbaría el servicio sin que py_compile avise.
        ('Compatibilidad de backend/app.py con el Python de la imagen (backend/Dockerfile)', [py, 'tests/check_python_imagen.py'], REPO, {}),
    ]
    if node:
        pasos.append(('Sintaxis del JavaScript de index.html y rescate.html',
                      [node, 'tests/check_js.js', 'frontend/index.html', 'frontend/rescate.html'], REPO, {}))
    else:
        print('⚠ No encontré Node.js: me salto la revisión de sintaxis del JavaScript (y no podré correr --e2e/--prod).')
    if not args.rapido:
        pasos.append(('Batería del backend (Firestore real aislado, ~5 min)', [py, '-I', 'tests/run_backend_tests.py'], REPO, {}))
        pasos.append(('Reglas de Firestore y Storage (API de pruebas de reglas)', [py, 'tests/test_rules.py'], REPO, {}))
    if node and args.e2e:
        if not (E2E / 'node_modules').exists():
            pasos.append(('Instalar dependencias del E2E (npm install)', [shutil.which('npm') or 'npm', 'install', '--no-audit', '--no-fund'], E2E, {}))
        pasos.append(('E2E con Chrome real: Red de Rescate (escritorio y móvil)', [node, 'run_rescate.js'], E2E, {'PYTHON': py}))
    if node and args.prod:
        pasos.append(('Experiencia real en Chrome contra el sitio publicado (mide el arranque en frío; datos de prueba que se limpian solos)', [node, 'run_prod_ui.js'], E2E, {'PYTHON': py}))
        pasos.append(('Prueba de humo en producción (datos de prueba aislados y IA real; se limpian solos)', [node, 'run_prod_smoke.js'], E2E, {'PYTHON': py}))

    resumen = []
    for titulo, cmd, cwd, extra_env in pasos:
        print(f'\n{"=" * 100}\n▶ {titulo}\n  $ {" ".join(str(c) for c in cmd)}\n{"=" * 100}', flush=True)
        t0 = time.time()
        try:
            codigo = subprocess.run(cmd, cwd=str(cwd), env={**os.environ, **extra_env}).returncode
        except FileNotFoundError as err:
            print(f'No pude ejecutar el paso: {err}')
            codigo = 127
        resumen.append((titulo, codigo, time.time() - t0))

    print(f'\n{"=" * 100}\nRESUMEN\n{"=" * 100}')
    for titulo, codigo, seg in resumen:
        print(f'  {"✔" if codigo == 0 else "✘"}  {titulo}  ({seg:.0f} s)' + ('' if codigo == 0 else f'  → código de salida {codigo}'))
    ok = all(c == 0 for _, c, _ in resumen)
    print('\nTODO EN VERDE' if ok else '\nHAY PASOS CON FALLAS (revisa la salida de arriba)')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
