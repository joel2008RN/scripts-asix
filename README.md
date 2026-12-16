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

`clic_icona "Paperera"` no necesita internet ni ninguna IA de pago. Va por capas, de la más barata a la más cara:

1. **Memoria**: si ya lo encontró otra vez, busca el recorte guardado.
2. **Modelo local + rótulo** (si el modelo está instalado): un modelo pequeño mira la captura y señala dónde cree que está; el programa deja el ratón ahí y solo lo da por bueno si el nombre que saca el sistema («Papelera», «Cerrar»…) coincide. Tarda unos segundos.
3. **Rótulos del sistema**: pasa el ratón por encima de cada icono y lee su nombre. Entiende catalán, castellano e inglés. Es lento (hasta 2 minutos en Windows), pero no se equivoca.
4. **IA** (si hay una configurada): con vista mira la captura numerada; sin vista elige entre los rótulos leídos.
5. **Modelo local sin rótulo**: para iconos a los que el sistema no pone nombre (la barra de arriba de Ubuntu). Solo si el modelo está bastante seguro; lo avisa en el informe para que se repase.
6. **El alumno lo señala** una vez con un clic sobre la imagen de la VM (o pulsa «Sí, es ese» si el modelo ya lo ha marcado), y queda guardado.

Lo aprendido se guarda en `~/.local/share/scripts-asix/memoria/iconos/`. Para que vuelva a buscar un icono, borra sus dos archivos de ahí.

### El modelo local (opcional)

Es [Holo2-4B](https://huggingface.co/Hcompany/Holo2-4B) (licencia Apache 2.0), un modelo hecho para decir en qué punto de una captura está un botón. Funciona en este ordenador con [llama.cpp](https://github.com/ggml-org/llama.cpp), sin internet y sin claves. Ocupa 5,5 GB en disco y unos 7 GB de memoria de la tarjeta gráfica mientras está encendido. La aplicación lo enciende sola la primera vez que busca un icono y lo apaga al cerrarse. En las máquinas virtuales no se instala nada.

```bash
curl -fsSL https://llama.app/install.sh | sh
mkdir -p ~/.local/share/scripts-asix/modelos && cd ~/.local/share/scripts-asix/modelos
curl -LO https://huggingface.co/mradermacher/Holo2-4B-GGUF/resolve/main/Holo2-4B.Q8_0.gguf
curl -LO https://huggingface.co/mradermacher/Holo2-4B-GGUF/resolve/main/Holo2-4B.mmproj-f16.gguf
```

Si no está instalado, la aplicación funciona igual, solo que salta las capas 2 y 5. Para apagarlo sin desinstalarlo: `SCRIPTS_ASIX_EYE=off ./abrir.sh`.

Qué se midió (16-12-2026, 114 iconos de cuatro pantallas de Ubuntu y Windows 10, con el nombre que les da el sistema como respuesta correcta):

| Cómo se le pregunta | Acierta |
|---|---|
| Una sola vez, con el nombre en castellano | 58 % |
| Tres veces (en inglés, tal cual y las dos juntas), probando hasta 4 sitios | 79 % |
| Cuando está «seguro» y no hay rótulo que lo confirme | 80 % |

Por eso el modelo nunca decide solo cuando hay rótulo: propone y el sistema confirma. También se midió que su «sí/no» al preguntarle si un icono es el que se busca no sirve (dice que sí casi siempre), así que no se usa para comprobar.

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
| `eyes.py` | El modelo local que mira la captura y señala dónde está un icono (opcional) |
| `ai.py` | IA de apoyo opcional (solo actúa cuando un paso falla) |
| `tests.py` | Pruebas automáticas |
| `web/` | La ventana de la aplicación |
| `skill/` | La skill de Claude que genera el código de cada práctica |

## Seguridad

- Las claves de las APIs van en `~/.config/scripts-asix-ia.json`, fuera de esta carpeta. No se suben.
- La aplicación nunca escribe la contraseña de `sudo` ni la de inicio de sesión: eso lo hace el alumno.
- La IA solo puede elegir entre acciones cortas (clic, tecla, esperar, saltar); no escribe comandas.
