"""Comprueba que backend/app.py se pueda leer con la versión de Python de la IMAGEN de producción (backend/Dockerfile).

Por qué existe: las pruebas corren en la computadora de quien programa (hoy Python 3.12) pero Cloud Run ejecuta la versión
del Dockerfile (hoy 3.11). Python 3.12 (PEP 701) permite cosas que 3.11 rechaza con SyntaxError, y un SyntaxError en
producción es una caída total que `py_compile` local NO detecta. Lo que se vigila:
  - f-strings con una barra invertida dentro de las llaves:       f"{re.sub(r'\\s+', ' ', x)}"
  - f-strings que repiten dentro de las llaves su misma comilla:  f"{d["clave"]}"
  - f-strings con comentarios o saltos de línea dentro de las llaves (en comillas simples)
  - la sintaxis de parámetros de tipo y `type X = ...` (solo 3.12)
Uso: python tests/check_python_imagen.py [ruta.py ...]   (por omisión, backend/app.py). Código 0 = sin problemas.
"""
import ast
import io
import re
import sys
import tokenize
from pathlib import Path

for _flujo in (sys.stdout, sys.stderr):
    _flujo.reconfigure(encoding='utf-8', errors='replace')

REPO = Path(__file__).resolve().parent.parent


def version_de_la_imagen():
    texto = (REPO / 'backend' / 'Dockerfile').read_text(encoding='utf-8')
    m = re.search(r'^\s*FROM\s+python:(\d+)\.(\d+)', texto, re.M | re.I)
    return (int(m.group(1)), int(m.group(2))) if m else None


def problemas_de_fstrings(fuente):
    """Recorre los tokens (Python 3.12 los separa por f-string) y marca lo que 3.11 no admite dentro de las llaves."""
    hallados = []
    pila = []   # una entrada por f-string abierta: {'q': delimitador, 'llaves': profundidad de llaves abiertas, 'fila': donde empezó}
    for tok in tokenize.generate_tokens(io.StringIO(fuente).readline):
        tipo, texto, (fila, _), _, _ = tok
        nombre = tokenize.tok_name.get(tipo, '')
        if nombre == 'FSTRING_START':
            delim = texto.lstrip('rRbBfFuU')
            if pila and pila[-1]['llaves'] > 0 and pila[-1]['q'][0] == delim[0]:
                hallados.append((fila, 'f-string anidada con la misma comilla que la de afuera'))
            pila.append({'q': delim, 'llaves': 0, 'fila': fila})
        elif nombre == 'FSTRING_END':
            if pila:
                pila.pop()
        elif pila:
            actual = pila[-1]
            if nombre == 'OP' and texto == '{':
                actual['llaves'] += 1
            elif nombre == 'OP' and texto == '}':
                actual['llaves'] = max(0, actual['llaves'] - 1)
            elif actual['llaves'] > 0 and nombre != 'FSTRING_MIDDLE':
                if nombre == 'STRING':
                    if actual['q'][0] in texto.lstrip('rRbBfFuU')[:1]:
                        hallados.append((fila, f'cadena con la misma comilla ({actual["q"][0]}) dentro de las llaves de una f-string'))
                    if '\\' in texto:
                        hallados.append((fila, 'barra invertida dentro de las llaves de una f-string'))
                elif nombre == 'COMMENT':
                    hallados.append((fila, 'comentario dentro de las llaves de una f-string'))
                elif nombre in ('NL', 'NEWLINE') and len(actual['q']) == 1:
                    hallados.append((fila, 'salto de línea dentro de las llaves de una f-string con comillas simples'))
                elif '\\' in texto:
                    hallados.append((fila, 'barra invertida dentro de las llaves de una f-string'))
    return hallados


def problemas_de_sintaxis_nueva(fuente):
    hallados = []
    for nodo in ast.walk(ast.parse(fuente)):
        if isinstance(nodo, getattr(ast, 'TypeAlias', ())):
            hallados.append((nodo.lineno, 'sentencia `type X = ...` (Python 3.12)'))
        if getattr(nodo, 'type_params', None):
            hallados.append((nodo.lineno, 'parámetros de tipo `def f[T]` / `class C[T]` (Python 3.12)'))
    return hallados


def main(rutas):
    version = version_de_la_imagen()
    if version is None:
        print('✘ No pude leer la versión de Python de backend/Dockerfile (línea FROM python:X.Y).')
        return 1
    print(f'Imagen de producción: Python {version[0]}.{version[1]} (backend/Dockerfile); este intérprete es {sys.version_info[0]}.{sys.version_info[1]}.')
    if version >= (3, 12):
        print('✔ La imagen ya usa Python 3.12 o superior: no hay restricciones de f-strings que vigilar.')
        return 0
    if sys.version_info < (3, 12):
        print('✔ Este intérprete es el de la imagen: py_compile ya valida exactamente lo que correrá en Cloud Run.')
        return 0
    malos = 0
    for ruta in rutas:
        fuente = Path(ruta).read_text(encoding='utf-8')
        hallados = sorted(set(problemas_de_fstrings(fuente) + problemas_de_sintaxis_nueva(fuente)))
        for fila, que in hallados:
            malos += 1
            print(f'✘ {ruta}:{fila}: {que}')
        print(f'{"✔" if not hallados else "✘"} {ruta}: {len(fuente.splitlines())} líneas revisadas, {len(hallados)} problema(s) para Python {version[0]}.{version[1]}')
    return 1 if malos else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:] or [str(REPO / 'backend' / 'app.py')]))
