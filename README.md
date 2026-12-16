# Scripts ASIX · ejecutor de prácticas

Aplicación local que ejecuta, paso a paso, una práctica dentro de una máquina virtual de VirtualBox:
escribe comandas, pulsa teclas, hace clic en textos e iconos, saca capturas y monta el documento Word.

No lleva IA dentro: el «código de la práctica» lo escribe una skill de Claude (carpeta `skill/`) y la
aplicación solo lo ejecuta. Opcionalmente, cuando un paso falla, puede pedir ayuda a una IA gratuita
(Ollama en local o una API con plan gratuito).

## Requisitos

- Linux con VirtualBox 7 y su módulo de Python (`vboxapi`). Funciona en Wayland: controla la VM
  directamente, no el escritorio.
- Python 3.12.
- En la VM: «Tableta USB» como dispositivo apuntador.

## Instalación

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
```

## Uso

```bash
./abrir.sh
```

Se abre una ventana en `http://127.0.0.1:8765/`. Se pega el código que da la skill, se pulsa
«Preparar práctica» y luego «Ejecutar». El resultado queda en `~/practiques/<PRACTICA>/`.

## Cómo encuentra un icono sin texto

`clic_icona "Paperera"` no necesita ninguna IA. Va por capas, de la más barata a la más cara:

1. **Memoria**: si ya lo encontró otra vez, busca el recorte guardado.
2. **Rótulos del sistema**: pasa el ratón por encima de cada icono y lee el nombre que saca el propio sistema («Papelera», «Cerrar»…). Entiende catalán, castellano e inglés.
3. **IA** (si hay una configurada): con vista mira la captura numerada; sin vista elige entre los rótulos leídos.
4. **El alumno lo señala** una vez con un clic sobre la imagen de la VM, y queda guardado.

Lo aprendido se guarda en `~/.local/share/scripts-asix/memoria/iconos/`. Para que vuelva a buscar un icono, borra sus dos archivos de ahí.

## Pruebas

```bash
.venv/bin/python -m unittest tests -v
```

Comprueban el validador, la lectura de pantalla y las respuestas de la IA, sin necesitar ninguna VM.

## Archivos

| Archivo | Para qué sirve |
|---|---|
| `server.py` | Servidor local y validador del código de práctica |
| `engine.py` | Motor que ejecuta los pasos, comprueba resultados y monta el Word |
| `vm.py` | Control de la VM (pantalla, ratón, teclado), lectura de pantalla e iconos |
| `icons.py` | Encontrar iconos sin texto: nombres, sinónimos, zonas y candidatos |
| `ai.py` | IA de apoyo opcional (solo actúa cuando un paso falla) |
| `tests.py` | Pruebas automáticas |
| `web/` | La ventana de la aplicación |
| `skill/` | La skill de Claude que genera el código de cada práctica |

## Seguridad

- Las claves de las APIs van en `~/.config/scripts-asix-ia.json`, fuera de esta carpeta. No se suben.
- La aplicación nunca escribe la contraseña de `sudo` ni la de inicio de sesión: eso lo hace el alumno.
- La IA solo puede elegir entre acciones cortas (clic, tecla, esperar, saltar); no escribe comandas.
