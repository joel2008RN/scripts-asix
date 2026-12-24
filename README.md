# Scripts ASIX · ejecutor de prácticas

Scripts ASIX hace por ti las prácticas de clase en las máquinas virtuales de VirtualBox. Escribe las órdenes, abre las ventanas, pulsa los botones, saca las capturas y monta el documento Word.

La aplicación no piensa: hace lo que dice el «código de la práctica». Ese código lo escribe Claude con la skill `codi-practica-asix` (carpeta `skill/`). Tú le pasas el enunciado y él te devuelve el código.

**Lo único que te toca a ti son las contraseñas.** Todo lo demás lo hace la aplicación (más abajo, la lista completa).

## Qué necesitas

- Ubuntu (o Debian) con VirtualBox 7 y su pieza de Python (`vboxapi`). Esa pieza la trae el instalador de virtualbox.org, no el de la tienda de Ubuntu. Funciona en Wayland.
- Python 3.10, 3.11 o 3.12 (lo traen Ubuntu 22.04 y 24.04). Con Python 3.13 o más nuevo no se instala la pieza que lee la pantalla, y el instalador lo avisa.
- En cada máquina virtual: Configuración → Sistema → Dispositivo apuntador → «Tableta USB».
- La app de Claude, para usar la skill.
- Opcional: una clave gratuita de Gemini para que una IA revise y ayude (ver «La IA gratuita»).

## 1. Instalar la aplicación

```bash
bash instalar.sh
```

Te pide tu contraseña de administrador una vez (para instalar paquetes del sistema). Comprueba VirtualBox, descarga las piezas de Python (la primera vez, unos 300 MB), pasa las pruebas y deja «Scripts ASIX» en el menú de aplicaciones. Se puede repetir sin problema.

## 2. Instalar la skill en Claude

1. Abre la app de Claude y ve a la sección de skills (Configuración → Capacidades; el nombre exacto puede cambiar según la versión).
2. Si ya tenías una skill antigua de prácticas, bórrala: `script-practica-asix` ya no sirve. Si tenías una versión anterior de `codi-practica-asix`, sustitúyela.
3. Sube el archivo `skill/codi-practica-asix.skill` de esta carpeta.

## 3. Poner tus datos

1. Abre la aplicación: busca «Scripts ASIX» en el menú, o ejecuta `./abrir.sh`. Se abre una ventana en `http://127.0.0.1:8765/`.
2. Abre «Tus datos y teclado» (panel de la izquierda) y rellena tu nombre y apellidos, tu primer apellido sin acentos, tus iniciales en minúsculas y el usuario de las máquinas virtuales.
3. Elige el teclado de las máquinas (Español o Inglés) y pulsa «Guardar datos».

El código de la práctica usa estos datos sin llevarlos escritos (`$ALUMNE`, `$COGNOM`, `$NOM`, `$INICIALS`, `$USUARI`). Por eso el mismo código sirve para todos los compañeros.

## 4. Hacer una práctica

1. En Claude, con la skill, pega el enunciado entero (con sus imágenes y tablas) y pide «el código de la práctica». Si te pregunta qué sistema tiene cada máquina o qué parte te toca, contesta.
2. Claude te devuelve el código y un resumen: qué máquinas usa, cuántas capturas saca y **qué contraseñas tendrás que escribir y cuándo**. Léelo.
3. Copia el código. En Scripts ASIX pulsa «+ Pegar código nuevo», pégalo y pulsa «Preparar práctica».
4. La aplicación revisa el código. Un **error** impide ejecutarlo; un **aviso** no. Si salen errores o avisos, cópialos, pégalos en Claude y pídele que corrija el código.
5. Pulsa «▶ Ejecutar».
6. Cuando una máquina te pida una contraseña, escríbela en la ventana de esa máquina. La aplicación espera y sigue sola cuando la has puesto (el botón «Continuar» también vale).
7. Al terminar, todo queda en `~/practiques/<PRACTICA>/`: el Word (`<PRACTICA>-<apellido>.docx`), el `registro.txt` y las capturas de los pasos que fallaron. El botón «Abrir carpeta» te lleva allí.

Mientras trabaja puedes mirar la pantalla de la máquina en la propia aplicación. Botones útiles: «■ Parar», «Ver código», «Editar pasos» y «▶ Desde el paso elegido» (para seguir una práctica desde un punto).

No bloquees ni cierres la sesión de las máquinas mientras corre una práctica.

## Qué hace sola y qué te toca a ti

La aplicación hace sola:

- Encender las máquinas apagadas y despertar las dormidas. Si no sabe cuál es cuál, te lo pregunta una sola vez y lo recuerda.
- Esperar a que cada máquina arranque.
- Abrir las terminales y las ventanas que pide la práctica.
- Comprobar lo que escribe antes de pulsar Intro y esperar a que cada orden termine.
- Aceptar el aviso de administrador de Windows cuando solo pregunta Sí/No (se puede apagar, ver «Ajustes»).
- Leer los datos que salen en pantalla (una IP, un identificador) en vez de preguntártelos.
- Hacer las capturas y montar el Word.

Te toca a ti:

- **La contraseña de inicio de sesión** de cada máquina, si al empezar está en la pantalla de inicio o bloqueada. La aplicación te lo avisa con una sola tarjeta que lista todas las máquinas y sigue sola cuando estén dentro.
- **La contraseña de `sudo`, `su` o `passwd`** en la terminal, la ventana «Se necesita autenticación» de Ubuntu y el botón «Desbloquear…» de Usuarios.
- **La contraseña de administrador** si Windows la pide (el aviso con Sí/No no la pide).
- **Volver a tu sesión** si la práctica entra con otro usuario: la aplicación llega hasta la contraseña y espera a que la escribas. Si el código encadena varias sesiones, la vuelta es una sola vez al final. Cambiar de usuario es experimental.

Las contraseñas de la práctica (las que da el enunciado o las que se inventan para los usuarios que crea) sí van en el código. Las tuyas, nunca.

Packet Tracer es la excepción: ver más abajo.

## Ajustes nuevos

Están en «Tus datos y teclado».

- **«Aceptar sola el aviso de administrador de Windows»** (activado). La aplicación pulsa «Sí» cuando el aviso solo pregunta Sí/No y lo ha provocado la práctica. Si pide contraseña, nunca lo toca. La IA nunca lo acepta. Cada vez que lo acepta queda escrito en el informe. Desactívalo si prefieres aceptarlo tú: entonces la aplicación espera a que lo hagas.
- **«Mantener despiertas las máquinas»** (activado). Si una máquina lleva un rato sin recibir nada, la aplicación le mueve un poco el ratón para que no se oscurezca ni se bloquee. Esto todavía no está probado en una máquina real.
- **«Plantilla de Word propia»**. Elige un archivo `.docx` tuyo (por ejemplo, el del centro) y el documento se monta con él. Si el archivo no se puede abrir, sale el documento normal.

## Si un paso falla

El ajuste «Si un paso falla» tiene tres modos:

- **Parar y preguntarme**: se para y te cuenta qué ha pasado.
- **No parar: reintentar y seguir**: lo reintenta y sigue; lo dejado a medias queda en los avisos del informe.
- **No preguntar: que lo resuelva la IA gratuita**: antes de dar el paso por perdido prueba lo que sabe hacer sola y, si hay IA, le pide ayuda.

En cualquier modo, si fallan tres pasos de acción seguidos (o seis en el mismo apartado), la práctica se para y te pregunta si seguir o parar.

Antes de rendirse, la aplicación mira otra vez a los 2 segundos, prueba el plan B del código si lo hay, usa lo que recordaba de otras veces y el rescate (más abajo) y reintenta. Todo queda anotado en el informe.

### Si se equivoca de sitio

A veces pulsa algo que se parece a lo que buscaba y no es (por ejemplo, «Red de SSH» en vez de «Red») y se abre una ventana que no tocaba. Entonces:

1. **Se da cuenta**: lo que tenía que salir después no sale y la pantalla ha cambiado de una forma que no encaja con el paso.
2. **Lo cierra sin aceptar nada**: con Escape o con el botón «Cancelar» de esa ventana, y comprueba que la pantalla vuelve a estar como antes.
3. **Lo vuelve a hacer**: primero sola, sin volver a pulsar donde se equivocó (por ejemplo, girando la lista para encontrar el «Red» bueno); si no lo consigue y has elegido el modo de la IA, le cuenta a la IA lo que ha pasado y le pide cómo hacerlo bien.
4. **Si no puede**, te lo dice, deja la pantalla como estaba antes del error y sigue sin ese paso (y sin los que dependían de él). Al acabar, ese paso lo haces tú a mano.

Para volver atrás nunca pulsa «Aceptar», «Sí», «No», «Guardar», «Aplicar» ni Intro: solo Escape, el botón «Cancelar» o «Cerrar» de esa ventana, o deshacer justo lo que hizo (volver a pulsar la casilla que marcó, girar la lista al revés). Por su cuenta solo vuelve atrás cuando dudaba al pulsar (pulsó un texto parecido, no el que decía el código). Si pulsó justo lo que decía el código y aun así se abre algo que estorba, lo decide la IA; sin IA no se deshace nada. Lo que el código ya prevé (una confirmación con `si_veu`) tampoco se deshace. Si una ventana pide una contraseña o un permiso, no la toca: te pide que la cierres tú. En el modo «Parar y preguntarme» no vuelve atrás por su cuenta: te para y te cuenta lo que ha visto. Como mucho vuelve a hacer cuatro pasos por práctica; a partir de ahí solo cierra lo que abrió y sigue. Lo que aprende (el sitio donde no hay que pulsar y lo que sí funcionó) lo recuerda para la próxima vez; si falla dos veces, lo olvida.

## La IA gratuita (opcional)

Una IA con clave gratuita puede hacer dos cosas: **revisar** cada paso (pone «bien», «fallo» o «duda») y **ayudar** cuando un paso falla en el modo «que lo resuelva la IA gratuita». Solo puede elegir una acción corta (un clic, una tecla, esperar, pedirte algo). No escribe órdenes ni contraseñas.

Para activarla:

1. Consigue una clave gratuita de Gemini en `https://aistudio.google.com/apikey` (cuenta de Google, sin tarjeta).
2. En una terminal, en la carpeta de la aplicación: `.venv/bin/python poner_clave.py`. Pega la clave y pulsa Intro; no se ve al escribirla. **Nunca la pegues en el chat ni en un archivo de este proyecto.**
3. En «Tus datos y teclado», marca «Que una IA gratuita revise cada paso».

La clave se guarda en `~/.config/scripts-asix-ia.json`, fuera de esta carpeta. Cada compañero usa la suya, así que no gasta nada de nadie más. Si el cupo gratuito se agota, la IA se apaga con un aviso y la práctica sigue igual. «Probar la IA» manda dos casos de ejemplo y dice si contesta bien.

**Nemotron de NVIDIA, como reserva (opcional, viene apagada).** Sirve para cuando a Gemini se le acaba el cupo gratis del día. Saca tu clave gratis en `https://build.nvidia.com` (con una cuenta; cada alumno, la suya) y ponla con `.venv/bin/python poner_clave.py NVIDIA`, que la guarda y la enciende. Usa un Nemotron que mira imágenes; si se retira o se queda sin cupo, prueba otro Nemotron, nunca otra IA. Con Gemini la app está probada a fondo; con Nemotron todavía no.

Qué recibe la IA:

- Las órdenes del código, el texto leído en la pantalla de la máquina, los títulos de cada apartado y los textos de contexto que Claude puso en el código (de qué va la práctica y qué se espera de cada orden). También recibe una chuleta de ASIX (`skill/codi-practica-asix/referencia/context-ia.md`) para entender mejor lo que ve.
- Alguna captura de la pantalla de una **máquina virtual**, si el modelo sabe mirar imágenes.

Qué no recibe:

- **Nunca una contraseña.** Lo que el código escribe con `escriu` y las contraseñas escritas dentro de las órdenes más típicas (`net user nombre clave /add`, `chpasswd`, `echo … | passwd`, `-p clave`, `IDENTIFIED BY`, `net use … /user:`…) se tachan antes de enviar. Se tachan las más comunes, no todas: una escrita de una forma rara podría colarse. Por eso, en las prácticas, usa contraseñas de práctica y no las tuyas reales. Las de `sudo` y de inicio de sesión las escribes tú en la máquina y no se ven en pantalla.
- **Nunca imágenes de tu ordenador** (la ventana de Packet Tracer): de ahí solo sale texto, y ninguna IA decide teclas ni clics en él.

Con la versión gratuita de Gemini, Google puede usar lo que le envías para mejorar sus productos. Si no quieres, no actives la IA.

## Packet Tracer

Packet Tracer no va dentro de una máquina virtual: está en tu ordenador. La aplicación solo ve y maneja **sus ventanas**, y solo si están delante.

Qué hace sola: abrir la ventana de cada aparato y su pestaña, escribir en la consola del router y en el Command Prompt de los PC, poner la IP de un PC, pasar las páginas de `--More--` y sacar capturas de esa ventana (nunca del escritorio entero).

Qué te toca:

- **Montar la topología** (arrastrar los aparatos y tirar los cables). Es lo único manual de estas prácticas. El código te dará al principio la lista exacta de aparatos, modelos, nombres y cables. Si el enunciado trae un archivo `.pkt`, ábrelo tú y te ahorras el montaje.
- **Aceptar el permiso de GNOME** para compartir pantalla, una vez por ejecución. Mientras trabaja, GNOME enseña su aviso de «pantalla compartida». Conviene activar «No molestar», para que ningún aviso se pinte encima de las capturas.

Requisitos: el escritorio GNOME (el de Ubuntu). Si la pantalla está ampliada y las posiciones no cuadran, la aplicación no toca nada y lo dice. El título del aparato tiene que ser tal cual: `R1` no vale para una ventana «R10». Nunca pulsa teclas del sistema (Super, Alt+Tab, Alt+F4…).

## Problemas frecuentes

- **Una máquina sale negra.** Suele estar dormida: la aplicación la despierta sola. Si no, mira en VirtualBox si está en marcha.
- **Escribe letras raras o en mayúsculas.** Cambia «Teclado de la VM» en «Tus datos y teclado». La aplicación también lo detecta, lo corrige solo en esa máquina y lo avisa.
- **Se ha parado y no hace nada.** Mira la ventana de cada máquina: lo normal es que esté esperando una contraseña. Escríbela. Si ya la has escrito, pulsa «Continuar».
- **Escribe unas letras raras en la terminal y las borra sin pulsar Intro.** Está aprendiendo la letra de esa terminal (ver «Cómo escribe una orden»). No ejecuta nada: déjala acabar.
- **Un paso `obre` dice que la ventana «ya está delante» y no la abre otra vez.** La ventana de delante ya era la de ese programa (su título lo dice y el texto que espera se ve dentro): no hace falta abrirla. Si no era la buena, pide a Claude que ponga como texto el título de la ventana nueva.
- **El código sale con avisos o errores.** Pégalos en Claude y pídele que corrija el código. No lo arregles a mano si no sabes qué hace cada paso.
- **No encuentra un botón.** Dile a Claude en qué idioma está la máquina y pídele el código otra vez. La aplicación ya prueba sola el mismo botón en castellano, catalán e inglés.
- **Quiero repetir la práctica.** El código bien hecho borra antes lo que crea (usuarios, grupos, carpetas), así que se puede ejecutar otra vez. Si falló a medias, usa «▶ Desde el paso elegido».
- **Se apaga la IA con un aviso de «cupo».** Llegaste al límite gratuito del día. La práctica sigue; la IA vuelve al día siguiente.
- **Sale «Falta la pieza de Python de VirtualBox».** Tu VirtualBox es el de la tienda de Ubuntu. Instálalo desde virtualbox.org y vuelve a abrir la aplicación.
- **Quiero saber cuándo ha mandado algo a la máquina.** Con la aplicación cerrada, ábrela con `SCRIPTS_ASIX_TRACE=/tmp/traza.txt ./abrir.sh`. Ese archivo apunta la hora, cuántas teclas manda y dónde hace clic. Nunca apunta qué escribe, así que tus contraseñas no salen.
- **Las pruebas fallan al instalar.** Mira `/tmp/scripts-asix-pruebas.log`. La aplicación puede funcionar igualmente.

## Pruebas

```bash
.venv/bin/python -m unittest tests
```

Comprueban el validador, la lectura de pantalla, los iconos, el rescate, la escritura de órdenes y el revisor con máquinas y servicios de IA de mentira: no hace falta ninguna máquina virtual ni ninguna clave. Cada parte tiene además su archivo `tests_<parte>.py` (por ejemplo, `.venv/bin/python -m unittest tests_dsl`).

```bash
.venv/bin/python bench_ia.py
```

Mide cuánto acierta la IA que tengas activada (gasta unas 8 preguntas de tu cupo).

## Cómo funciona por dentro (para curiosos)

### Cómo escribe una orden

Teclear a ciegas rompía muchas prácticas: una tecla que no entra, el teclado en otro idioma, el Bloq Mayús, una ventana que roba el foco. Cada orden sigue este guion: **escribir, comprobar que ha salido bien escrito, Intro, esperar a que la terminal vuelva a pedir órdenes**.

- Si lo escrito no coincide con la orden, lo borra y lo repite más despacio. Nunca ejecuta una orden a medias.
- Los segundos de una orden son un máximo: en cuanto vuelve el indicador, sigue.
- Si la terminal pide una contraseña, se para y espera a que la escribas tú.
- Jamás teclea una orden mientras la terminal no esté esperando una.
- La primera vez que usa una terminal, **aprende su letra**: escribe cuatro líneas de prueba (letras y símbolos) sin pulsar Intro, las lee y las borra. Tarda unos segundos, no ejecuta nada y en el registro sale «Aprendo la letra de esta terminal». Es normal: así luego lee mejor lo que sale en esa terminal.

### Qué hace cuando un paso no encuentra lo que busca

Antes de dar el paso por fallido, prueba por su cuenta, de lo más inocente a lo más atrevido, y comprueba cada prueba (si no sirve, la deshace):

1. El mismo botón con otro nombre (en catalán, castellano o inglés).
2. La ventana de detrás.
3. Esperar un poco más (en los pasos de espera).
4. Más abajo o más arriba en la lista.
5. Dentro de un menú cerrado.
6. Escape, por si algo lo tapa. Es lo único que no se puede deshacer, así que va el último y nunca en formularios.

El rescate no toca la pantalla de bloqueo ni una ventana que pida contraseña o permisos: se para y espera a que lo hagas tú. Del aviso de administrador de Windows solo se ocupa el ajuste «Aceptar sola…».

### Cómo encuentra un icono sin texto

Por capas, de la más barata a la más cara: la memoria de lo que ya encontró; el modelo local (si está instalado) con el nombre que da el sistema; los rótulos que salen al pasar el ratón; la IA, si hay una configurada; y, si nada sirve, te pide que lo señales una vez con un clic. Lo aprendido se guarda en `~/.local/share/scripts-asix/memoria/iconos/`.

### El modelo local (opcional)

[Holo2-4B](https://huggingface.co/Hcompany/Holo2-4B) (licencia Apache 2.0) señala iconos y traduce nombres de botones. Funciona con [llama.cpp](https://github.com/ggml-org/llama.cpp), sin internet y sin claves. Ocupa 5,5 GB en disco y unos 7 GB de memoria de la tarjeta gráfica mientras está encendido. La aplicación lo enciende sola cuando lo necesita y lo apaga al cerrarse.

```bash
curl -fsSL https://llama.app/install.sh | sh
mkdir -p ~/.local/share/scripts-asix/modelos && cd ~/.local/share/scripts-asix/modelos
curl -LO https://huggingface.co/mradermacher/Holo2-4B-GGUF/resolve/main/Holo2-4B.Q8_0.gguf
curl -LO https://huggingface.co/mradermacher/Holo2-4B-GGUF/resolve/main/Holo2-4B.mmproj-f16.gguf
```

Si no está instalado, la aplicación funciona igual: salta esas capas. Para apagarlo sin desinstalarlo: `SCRIPTS_ASIX_EYE=off ./abrir.sh`. El modelo nunca decide solo si hay un rótulo del sistema: propone y el sistema confirma.

## Archivos

| Archivo | Para qué sirve |
|---|---|
| `server.py` | Servidor local de la ventana |
| `dsl.py` | El lenguaje del código de práctica y su validador (la skill lleva una copia) |
| `engine.py` | Motor que ejecuta los pasos y monta el Word |
| `steps_term.py`, `steps_gui.py`, `steps_pc.py` | Pasos de terminal, de ventanas y de Packet Tracer |
| `vm.py`, `fleet.py` | Control de las máquinas: pantalla, ratón, teclado, encendido |
| `ocr.py`, `glyphs.py`, `screen.py`, `term.py`, `gui.py` | Lectura de la pantalla, de la terminal y de las ventanas |
| `icons.py`, `eyes.py` | Encontrar iconos sin texto; modelo local (opcional) |
| `rescue.py`, `recover.py` | Qué probar cuando un paso falla |
| `rectify.py`, `undo.py` | Darse cuenta de que pulsó en el sitio equivocado, cerrar lo que abrió sin aceptar nada y volver a hacer el paso |
| `~/.local/share/scripts-asix/memoria/evitar.json` | Los sitios donde se equivocó en cada paso, para no volver a pulsarlos (fuera de esta carpeta) |
| `review.py`, `ai.py`, `bench_ia.py` | La IA opcional: revisar, ayudar y medir |
| `host.py` | La ventana de Packet Tracer de este ordenador, con límites estrictos |
| `report.py` | El documento Word |
| `web/` | La ventana de la aplicación |
| `skill/` | La skill de Claude que escribe el código de cada práctica |
| `skill/empaqueta.py` | Rehace `skill/codi-practica-asix.skill` después de cambiar la skill (`python skill/empaqueta.py`) |
| `tests.py`, `tests_*.py` | Pruebas automáticas |

## Seguridad

- Las claves de las IA van en `~/.config/scripts-asix-ia.json`, fuera de esta carpeta, y no se suben a ningún sitio. Solo viajan por https y nunca se reenvían si el servicio redirige a otra dirección. Tampoco se guardan en registros ni las enseña la ventana.
- Si el archivo de claves dice un modelo, la app usa ese y ningún otro. Solo elige modelo por su cuenta donde no puede costar dinero.
- La aplicación nunca escribe tus contraseñas: la de `sudo`, la de inicio de sesión y las de administrador las escribes tú. Las contraseñas que lleva el código son solo las de la práctica.
- La IA elige entre acciones cortas (clic, tecla, esperar, pedirte algo) y solo con teclas seguras: nada que cierre, bloquee, apague o cambie de consola. Nunca pulsa botones que borran, apagan, reinician, formatean o cierran sesión, ni contesta «Sí» por ti. El revisor solo pone etiquetas (bien, fallo, duda).
- Si lo que hay en pantalla pide una contraseña o un permiso, la IA no hace nada más que esperar o avisarte.
- Para volver atrás después de equivocarse solo usa Escape, el botón «Cancelar» (o «Cerrar», «Ahora no»…) de la ventana que abrió, la rueda al revés, Alt+Tab, un clic en el mismo interruptor o vaciar un campo que estaba vacío; y si se ha cerrado sin querer la ventana del paso, la vuelve a abrir una vez con el mismo `obre` del guion (lo único en que se escribe una orden, la que puso el autor). Alt+F4 solo si la ventana es nueva, no es una terminal y no tiene nada que ver con el paso. Antes de cada tecla mira si lo que abrió sigue ahí: si ya no está, no toca nada. Por su cuenta, para volver atrás, **nunca** pulsa Intro, espacio, Supr ni Ctrl+Z, y nunca «Aceptar», «Sí», «No», «Aplicar», «Guardar», «No guardar», «Descartar», «Eliminar», «Continuar», «Permitir» ni nada parecido. La IA tampoco: solo puede pedir «atrás», y lo hace la aplicación con esta misma lista.
- En tu ordenador, la aplicación solo ve y toca la ventana de Packet Tracer, y solo si está delante.
- El repositorio es público: no subas a él tus contraseñas, tus claves, tus capturas ni documentos de clase.
