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
bash instalar.sh
```

Instala los paquetes del sistema que falten, comprueba VirtualBox, descarga las piezas de Python, pasa las pruebas y deja «Scripts ASIX» en el menú de aplicaciones. Se puede repetir sin problema.

## Uso

```bash
./abrir.sh
```

Se abre una ventana en `http://127.0.0.1:8765/`. Se pega el código que da la skill, se pulsa
«Preparar práctica» y luego «Ejecutar». El resultado queda en `~/practiques/<PRACTICA>/`.

## Cómo escribe una orden para que no falle

Teclear a ciegas es lo que más prácticas rompía: una tecla que no entra, el teclado de la máquina en otro idioma, el Bloq Mayús puesto, una ventana que roba el foco. Ahora cada `executa` sigue el mismo guion que usan las pruebas automáticas de los sistemas operativos (openQA): **escribir → comprobar que ha salido bien escrito → Enter → esperar a que la terminal vuelva a pedir órdenes**.

- Antes de pulsar Enter lee el renglón recién escrito. Si no coincide con la orden, lo borra y lo vuelve a escribir más despacio; nunca ejecuta una orden a medias.
- Si las letras salen como en otro teclado, cambia el teclado **solo de esa máquina**, lo avisa y lo recuerda (`teclados.json` en la memoria de la app). Si salen en mayúsculas, quita el Bloq Mayús.
- Los segundos de `executa` son un **máximo**: en cuanto vuelve el indicador (`$`, `#`, `C:\>`, `PS>`, `Router#`) sigue. Si la orden pide una contraseña, se para y se la pide al alumno.
- No teclea dentro de un programa que no llegó a abrirse (`vim` sin instalar), ni contesta una pregunta que no se ha hecho (`rm -i` de un archivo que no existe), ni pulsa `q` en un paginador que ya había terminado.
- Los errores conocidos que salen en la salida de esa orden (no los de órdenes anteriores) quedan como avisos.

Medido el 17-12-2026: tanda de 48 pasos en Ubuntu (carpetas, `ping`, `more`, `nano`, `vi`, `rm -i`, un `nvim` que no existe a propósito) sin ningún fallo que no fuera el buscado, a unos 5 s por orden; tanda de 22 pasos en Windows 10 (cmd y PowerShell) sin fallos; y con el teclado mal elegido a propósito, lo detecta y lo corrige en la primera orden.

`ip_de VAR id "Nombre"` guarda en una variable la IP de una máquina preguntándosela a VirtualBox (sin entrar en ella); si VirtualBox no la sabe, se la pide al alumno.

## La red de VirtualBox

Dos pasos montan la red sin tocar la ventana de VirtualBox (la app se lo pide directamente a VirtualBox):

- `xarxa_nat "ISO1" "22.22.22.0/24"` crea la red NAT con DHCP. Si ya existe igual no hace nada; si existe con otra dirección, no la toca y avisa.
- `connecta_xarxa "ISO1"` conecta a esa red la máquina del último `vm`, aunque esté encendida, y deja apuntado dónde estaba antes.

Probado de verdad creando y borrando una red de prueba. Conectar una máquina está probado solo con VirtualBox de mentira.

## La pantalla de este ordenador (Packet Tracer)

Las prácticas de Cisco Packet Tracer no van dentro de una máquina virtual: el programa está en el ordenador del alumno. El paso `pc "Título de la ventana"` hace que los pasos siguientes (`executa`, `clic_text`, `tecla`, `captura_vm`…) vayan a esa ventana en vez de a una VM.

- Solo sirve para ventanas de **Packet Tracer** (lista cerrada en `host.py`). Las capturas son el recorte de esa ventana, nunca el escritorio entero.
- Antes de cada tecla y de cada clic comprueba que esa ventana es la que está delante; si otra se pone delante a media frase, se para en vez de seguir escribiendo. No pulsa combinaciones del sistema (Super, Alt+Tab, Alt+F4 ni ningún Alt+tecla de función), no abre programas en el ordenador y pide permiso al alumno una vez por ejecución (y otra vez si se deja de compartir la pantalla).
- El título tiene que ser el del aparato tal cual: `pc "R1"` no vale para una ventana «R10».
- La captura es el trozo de pantalla que ocupa la ventana: si justo entonces el sistema pinta encima el aviso de un mensaje, saldría. Conviene activar «No molestar» (la app lo recuerda al pedir permiso).
- Con la pantalla ampliada (escala distinta del 100 %) y posiciones que no cuadran, la app no toca nada y lo dice.
- Hace falta el escritorio GNOME (el de Ubuntu): usa su vía oficial para ver la pantalla y manejar ratón y teclado, sin instalar nada. Mientras trabaja, GNOME enseña su aviso de «pantalla compartida». En otros escritorios el paso se deja al alumno con un mensaje claro.
- Probado el 17-12-2026 con Packet Tracer 9: colocar un router, abrir su ventana, contestar el diálogo inicial, `enable`, configurar una interfaz, `show ip interface brief`, guardar la configuración y tres capturas con su Word. Montar la topología (arrastrar y cablear), abrir la pestaña CLI de cada aparato y configurar la IP de los PC siguen siendo cosa del alumno (`manual`): eso no está probado con la app.

## Revisión con IA (opcional)

Con la casilla «Que una IA gratuita revise cada paso» (en «Tus datos y teclado»), una IA mira el texto que ha salido después de cada orden y de cada captura y pone una etiqueta: **bien**, **fallo** (con el motivo) o **duda**. Se ve en cada paso («IA ✓», «IA ✗ …») y en el resumen final.

- **No gasta nada de nadie más**: usa la clave de cada uno, en `~/.config/scripts-asix-ia.json`. La de Gemini es gratis en `https://aistudio.google.com/apikey` (cuenta de Google, sin tarjeta). Vale cualquier servicio con el formato de «chat completions» (Gemini, Groq, OpenRouter, Cerebras, Mistral…) o un modelo en el propio ordenador con Ollama.
- Con `"model": ""` elige solo el modelo gratuito vigente (los nombres de Gemini cambian cada pocos meses). Si un modelo deja de existir o agota su cupo, prueba el siguiente; si no queda ninguno, **se apaga con un aviso y la práctica sigue igual**.
- Solo opina: no toca la máquina. En modo «parar y preguntarme», si ve un fallo se para a contárselo al alumno; en los modos sin parar lo deja en los avisos.
- Para no gastar el cupo gratuito manda los pasos en tandas (unas 8 preguntas por minuto como mucho; una práctica de 100 órdenes son unas 50 preguntas).
- Qué se envía: las órdenes del guion, el texto leído en la pantalla de la máquina de prácticas y los títulos del apartado. Lo que la práctica contesta con `escriu` (las contraseñas de `passwd`, `su`…) y los datos del alumno con nombre de contraseña se tachan antes de enviar. Una contraseña escrita dentro de una orden (`net user nombre contraseña /add`) sí se envía: es parte de la orden. Las de `sudo` y de inicio de sesión las escribe el alumno y no se ven en pantalla. Con la versión gratuita de Gemini, Google puede usar ese texto para mejorar sus productos.
- En el modo «que lo resuelva la IA» (aparte del revisor), cuando un paso falla en una máquina virtual se envía además la captura de su pantalla. De la pantalla de este ordenador (Packet Tracer) solo sale texto, y solo si el revisor está encendido: ninguna IA decide teclas ni clics aquí.
- «Probar la IA» manda dos casos de ejemplo y dice si contesta y acierta. `bench_ia.py` mide cualquier IA con 37 casos reales (Linux, Windows, Cisco, capturas) y cuenta aciertos, falsas alarmas y fallos que se le escapan.

Probado el 17-12-2026 con un servicio de mentira que habla el mismo formato (protocolo, tandas, cupo agotado, modelo retirado, marcas en la ventana) en Ubuntu y en Windows. El revisor mira cada orden (`executa`), cada acción (abrir un programa, clics en textos e iconos, campos y casillas, lo tecleado dentro de un programa) y cada captura. De las capturas de una máquina virtual manda también la imagen, si el modelo ve; de las de este ordenador (Packet Tracer), solo el texto. Solo opina: para que además se intenten arreglar los fallos hay que elegir «que lo resuelva la IA gratuita» en «Si un paso falla».

Cuando un paso falla y está elegido «que lo resuelva la IA», a la IA se le cuenta de qué va la práctica, el apartado, los diez pasos anteriores y cómo salieron, lo ya probado, los pasos siguientes y la pantalla (texto e imagen). Se le pide que razone antes de decidir, y lo que piensa se enseña en la app («La IA piensa: …») y queda en `registro.txt`. Para decidir se intenta primero el modelo más capaz, con 15 s de margen; si está saturado se usa el rápido.

Medido con Gemini de verdad el 17-12-2026 (clave gratuita, modelo `gemini-3.5-flash-lite`): **42 de 42 casos acertados** (37 órdenes y capturas y 5 acciones), sin falsas alarmas ni fallos escapados, a 2,2 s por tanda de 6. Los modelos «flash» grandes estaban saturados ese día (errores 503 o más de 45 s), por eso la app usa primero el «lite» y salta los saturados. Para guardar la clave sin que se vea: `.venv/bin/python poner_clave.py`.

## Qué hace cuando un paso no encuentra lo que busca

Antes, si `clic_text "Guardar como..."` no veía ese texto, el paso fallaba y ya está. Ahora prueba por su cuenta, de lo más inocente a lo más atrevido, y cada prueba se comprueba sola (¿se ve ya el texto?); si no sirve, la deshace:

1. **El mismo botón con otro nombre**: el código dice «Desa» y en la máquina pone «Guardar». Usa una tabla de equivalencias exactas en catalán, castellano e inglés y, si está instalado, la traducción del modelo local.
2. **La ventana de detrás**: cambia con Alt+Tab, mira, y si tampoco está vuelve a la de antes.
3. **Esperar otra vez** (solo en `espera_text`): por si la orden aún no ha acabado.
4. **Más abajo o más arriba en la lista**: gira la rueda encima de cada lista que se ve y va mirando. Si no lo encuentra, deja la lista donde estaba.
5. **Dentro de un menú cerrado**: si la ventana tiene barra de menús (Archivo, Edición…), los abre uno a uno.
6. **Escape**, por si algo lo tapa (un aviso, el menú Inicio). Es lo único que no se puede deshacer: va lo último, nunca en formularios, y con el alumno delante (modo «preguntar») no se pulsa solo: se le ofrece un botón «Pulsar Escape y reintentar».

Además, si un texto sale varias veces y al hacer clic en el primero no pasa nada (suele ser un título), prueba con el siguiente.

Todo lo que ha tenido que rescatar queda en los avisos del informe, con la corrección que conviene hacer en el código, y lo que funcionó se recuerda para la próxima vez. Nunca toca la pantalla de bloqueo, el aviso de permiso de administrador ni una ventana que pida contraseña: se para y lo contesta el alumno; si sigue ahí, el paso falla sin pulsar nada.

Qué se midió (16-12-2026, máquinas de Ubuntu 26.04 y Windows 10):

| Prueba | Resultado |
|---|---|
| Fallos provocados a propósito en las dos máquinas (nombre en catalán, menú sin abrir, ventana detrás, carpeta o apartado fuera de la vista, panel que tapa, texto repetido) | 9 de 9 resueltos sin ayuda |
| Botón que no existe | falla limpio en 20 a 60 s y deja la pantalla como estaba |
| La misma práctica por segunda vez | aplica lo que recordaba, sin volver a buscar |
| Ventana de contraseña de Ubuntu abierta en mitad de un paso | se para y la pide al alumno; no la cierra ni escribe nada |
| Práctica entera escrita con las reglas de la skill, en Ubuntu (40 pasos) y en Windows (40 pasos) | las dos completas, 11 capturas correctas |

Cada rescate tardó entre 3 y 20 segundos. El peldaño de Escape está comprobado en las pruebas automáticas; en las máquinas no llegó a hacer falta, porque lo que tapaba se cerraba ya al cambiar de ventana.

También se probó dejar que el modelo local decidiera qué hacer mirando la pantalla, que es lo que hacen los agentes tipo «computer use». Con 16 fallos reales de Windows acertó 6 de los 7 que se usaron para afinar la pregunta y solo 3 de los 9 que no había visto, y cambiaba de respuesta según cómo se le preguntara. Por eso el rescate va con reglas que se comprueban solas y el modelo solo traduce nombres (43 de 47 bien, usando su primera respuesta; las demás se descartan porque inventa: «Sistema» → «Configuración»).

## Cómo encuentra un icono sin texto

`clic_icona "Paperera"` no necesita internet ni ninguna IA de pago. Va por capas, de la más barata a la más cara:

1. **Memoria**: si ya lo encontró otra vez, busca el recorte guardado.
2. **Modelo local + rótulo** (si el modelo está instalado): un modelo pequeño mira la captura y señala dónde cree que está; el programa deja el ratón ahí y solo lo da por bueno si el nombre que saca el sistema («Papelera», «Cerrar»…) coincide. Tarda unos segundos.
3. **Rótulos del sistema**: pasa el ratón por encima de cada icono y lee su nombre. Entiende catalán, castellano e inglés. Es lento (hasta 2 minutos en Windows), pero no se equivoca.
4. **IA** (si hay una configurada): con vista mira la captura numerada; sin vista elige entre los rótulos leídos.
5. **Modelo local sin rótulo**: para iconos a los que el sistema no pone nombre (la barra de arriba de Ubuntu). Solo si el modelo está bastante seguro; lo avisa en el informe para que se repase.
6. **El alumno lo señala** una vez con un clic sobre la imagen de la VM (o pulsa «Sí, es ese» si el modelo ya lo ha marcado), y queda guardado.

Después de pulsar un icono, el ratón se aparta a una zona vacía de la pantalla: así el cartelito del icono no sale en la captura ni hace creer al paso siguiente que ya se ha abierto la ventana que espera.

Lo aprendido se guarda en `~/.local/share/scripts-asix/memoria/iconos/`. Para que vuelva a buscar un icono, borra sus dos archivos de ahí.

### El modelo local (opcional)

Es [Holo2-4B](https://huggingface.co/Hcompany/Holo2-4B) (licencia Apache 2.0), un modelo hecho para decir en qué punto de una captura está un botón. Aquí hace dos trabajos: señalar iconos y traducir el nombre de un botón al idioma de la máquina. Funciona en este ordenador con [llama.cpp](https://github.com/ggml-org/llama.cpp), sin internet y sin claves. Ocupa 5,5 GB en disco y unos 7 GB de memoria de la tarjeta gráfica mientras está encendido. La aplicación lo enciende sola la primera vez que lo necesita y lo apaga al cerrarse. En las máquinas virtuales no se instala nada.

```bash
curl -fsSL https://llama.app/install.sh | sh
mkdir -p ~/.local/share/scripts-asix/modelos && cd ~/.local/share/scripts-asix/modelos
curl -LO https://huggingface.co/mradermacher/Holo2-4B-GGUF/resolve/main/Holo2-4B.Q8_0.gguf
curl -LO https://huggingface.co/mradermacher/Holo2-4B-GGUF/resolve/main/Holo2-4B.mmproj-f16.gguf
```

Si no está instalado, la aplicación funciona igual, solo que salta las capas 2 y 5 de los iconos y, en el rescate, traduce solo con la tabla. Para apagarlo sin desinstalarlo: `SCRIPTS_ASIX_EYE=off ./abrir.sh`.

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

Comprueban el validador, la lectura de pantalla, los iconos, el rescate (con una máquina virtual de mentira), la escritura de órdenes (con una terminal de mentira), los límites de la pantalla del PC y el revisor (con un servicio de IA de mentira), sin necesitar ninguna VM ni ninguna clave.

```bash
.venv/bin/python bench_ia.py
```

Mide cuánto acierta la IA que tengas activada (gasta unas 8 preguntas de tu cupo).

## Archivos

| Archivo | Para qué sirve |
|---|---|
| `server.py` | Servidor local y validador del código de práctica |
| `engine.py` | Motor que ejecuta los pasos, comprueba resultados y monta el Word |
| `vm.py` | Control de la VM (pantalla, ratón, teclado), lectura de pantalla e iconos |
| `icons.py` | Encontrar iconos sin texto: nombres, sinónimos, zonas y candidatos |
| `rescue.py` | Qué probar cuando un paso no encuentra su texto: equivalencias, menús y listas |
| `eyes.py` | El modelo local: señala dónde está un icono y traduce nombres de botones (opcional) |
| `host.py` | La ventana de Packet Tracer de este ordenador: verla y manejarla, con límites estrictos |
| `ai.py` | IA opcional con la clave de cada uno: desatascar un paso que falla y revisar cada paso |
| `bench_ia.py` | Mide cuánto acierta el revisor con la IA que tengas puesta |
| `tests.py` | Pruebas automáticas |
| `web/` | La ventana de la aplicación |
| `skill/` | La skill de Claude que genera el código de cada práctica |

## Seguridad

- Las claves de las APIs van en `~/.config/scripts-asix-ia.json`, fuera de esta carpeta. No se suben. Solo viajan por https y nunca se reenvían si el servicio redirige a otra dirección.
- Si el archivo de claves dice un modelo, la app usa ese y ningún otro. Solo elige modelo por su cuenta donde no puede costar dinero: en el propio ordenador, entre los «flash» de Gemini y entre los «:free» de OpenRouter.
- La aplicación nunca escribe la contraseña de `sudo` ni la de inicio de sesión: eso lo hace el alumno.
- La IA solo puede elegir entre acciones cortas (clic, tecla, esperar, saltar); no escribe comandas. El revisor solo pone etiquetas (bien, fallo, duda): lo que conteste de más se descarta.
- La clave de la IA viaja solo en la cabecera de la petición; no se guarda en registros ni la enseña la ventana.
- En el ordenador del alumno la app solo ve y toca la ventana de Packet Tracer, y solo si está delante (ver arriba).
- El rescate tampoco decide botones que borran, apagan o desinstalan: un nombre así solo vale si es la traducción exacta de lo que pedía el paso.
- Si la máquina está pidiendo una contraseña (la ventana de autenticación de Ubuntu, `sudo` en la terminal), el rescate no pulsa Escape ni ninguna otra cosa.
