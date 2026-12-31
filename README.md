# Scripts ASIX · el Asistente y las prácticas

Scripts ASIX es una aplicación para tu ordenador, pensada para 1.º de ASIX. Tiene dos pestañas:

- **Asistente**: hablas con «el Asistente». Le preguntas dudas de clase o le pides que haga cosas en tus máquinas virtuales de VirtualBox (una práctica entera, mirar una IP, ver si un servicio está en marcha).
- **Código**: la pantalla de siempre. Pegas el «código de la práctica» y la aplicación lo ejecuta en las máquinas: escribe las órdenes, abre las ventanas, pulsa los botones, saca las capturas y monta el documento Word.

**Lo único que te toca a ti son las contraseñas.** Las escribes tú, en la máquina, cuando te las pide. El Asistente no las pide ni las guarda.

## El Asistente

### Qué hace

- **Preguntar.** Contesta dudas de sistemas, redes, seguridad, bases de datos, hardware o de la propia aplicación. La respuesta va saliendo poco a poco, con títulos, listas y bloques de código con botón «Copiar». Las conversaciones se guardan en tu PC. Puedes adjuntar el enunciado de una práctica (`.docx`, `.pdf`, `.txt`, `.md`) o pegar una imagen.
- **Buscar.** El Asistente busca en internet, gratis y sin clave, para hacerlo bien y no inventar:
  - **Antes de escribir la práctica**, la IA piensa qué necesita confirmar y el programa lo busca: en Wikipedia, la teoría (lo que usa sale en el documento con su fuente, su enlace y su licencia, CC BY-SA 4.0); en los foros de Stack Exchange (Ask Ubuntu, Server Fault, Super User…), cómo se hace algo, que solo le sirve de pista.
  - **Cada vez que un paso falla**, antes de corregirlo vuelve a buscar en los foros el error que ha salido y cómo se hace bien. Lo verás en el chat («Buscando en los foros cómo arreglar el paso 12…» y de dónde ha sacado la pista).
  - **Mientras ejecuta**, si un paso se atasca con un error conocido, busca ese error en los foros antes de decidir cómo seguir (una búsqueda por paso y cuatro por ejecución como mucho).
  - **En el chat**, antes de contestar una duda piensa si le hace falta consultar algo y lo busca en Wikipedia, en los foros, en la web entera, en las noticias o en el tiempo de un lugar. La respuesta acaba con «He consultado: …» y los enlaces (tres como mucho), para que puedas ir a leerlo.
  - **En el modo trabajo**, el Asistente puede buscar en cualquier paso lo que no sabe (la orden exacta, un error) antes de actuar, y si una orden falla con un error, busca ese error en los foros él solo. Lo que encuentra son pistas: la orden la comprueba en la máquina.
  - **La web, las noticias y el tiempo.** Para lo que no está en Wikipedia ni en los foros (algo de hoy, una versión, un dato cualquiera), el Asistente busca en la web entera con el buscador para IA de Exa, mira los titulares en Google News y el tiempo de un lugar en Open-Meteo. Los tres son gratuitos y no piden clave, así que sirven con cualquier motor (también con la IA integrada, para el tiempo y las noticias). La respuesta dice de qué página sale cada cosa. El buscador, al ir sin clave, tiene un límite que comparten todos los que salen por la misma conexión (una clase entera, por ejemplo): si corta, el Asistente lo deja descansar unos minutos y mientras mira los titulares de Google News sobre lo mismo; y si no encuentra nada, lo dice en vez de contestar de memoria como si fuera de hoy. **Si en tu clase se busca mucho, cada uno puede ponerse una clave gratuita del buscador** (opcional, sin tarjeta): se saca en dashboard.exa.ai/mcp-key y se pega en Ajustes, en «Buscar en internet». Así el buscador te cuenta a ti por separado y no te corta por lo que busquen los demás desde la misma conexión. Si el servidor la rechaza, Ajustes dice «la clave del buscador no vale» y se sigue buscando sin ella.
  - Al acabar una tarea, el resumen dice qué ha consultado (por ejemplo «He consultado: Viquipèdia («Secure Shell»)…»). Si no ha consultado nada, no dice nada.
  - Las pistas de los foros a veces no vienen al caso: por eso son solo pistas, nunca se citan en el documento y lo que manda es lo que se ve en la pantalla de la máquina.
  - **Qué sale de tu PC**: solo frases cortas y limpias. Nunca tus datos, los nombres de tus máquinas, direcciones IP ni contraseñas.
  - **Cómo apagarlo**: en Ajustes, apaga «Buscar». Entonces no sale nada y el Asistente trabaja igual, sin buscar.
  - **Límite**: los foros dan unas 300 consultas al día por conexión, y la aplicación tiene sus propios topes por tarea y por día. Si se acaban, sigue sin buscar.
- **Hacer.** Le pides una tarea («¿qué IP tiene el servidor?», «crea el usuario prova1 en el servidor y haz una captura», o le adjuntas el enunciado entero). Entonces:
  1. Te enseña un **plan** corto antes de tocar nada.
  2. Si es una práctica, escribe él mismo el código de la práctica, lo revisa con el validador y te lo enseña. Lo puedes abrir y cambiar en la pestaña «Código».
  3. Empieza tras una cuenta atrás corta («Empiezo en 5…»), con los botones **Parar** y **Cambiar**. En Ajustes puedes hacer que espere a que pulses «Empezar».
  4. Mientras trabaja ves la lista de pasos marcándose y la pantalla de la máquina en directo.
  5. Si un paso falla, lo vuelve a intentar por otro camino él solo (como mucho dos vueltas), sin preguntarte nada.
  6. Al final te da el Word y un resumen honrado: qué ha salido y qué no, y qué puedes hacer tú.

Además:

- **Elige y enciende la máquina.** El Asistente escoge la máquina que necesita y, si está apagada, la **enciende**. Si la máquina pide usuario y contraseña, sale la tarjeta «Inicia sesión»: tú solo escribes la contraseña y él sigue solo. Al acabar no apaga nada.
- **Abre cosas en tu ordenador.** Puede abrir una web, una búsqueda (Google, noticias, YouTube, imágenes, mapas o Wikipedia), un programa instalado o una carpeta o documento tuyos. Antes de abrir una dirección que tú no has escrito, te pide permiso con una tarjeta.
- **Trabaja en tu ordenador (apagado de fábrica).** Si en **Ajustes → Tu ordenador** marcas «Dejar que el Asistente trabaje en mi ordenador», también hace tareas en tus carpetas y programas: decirte qué hay en una carpeta, leer un archivo de texto o un PDF, buscar un documento por su nombre, crear carpetas, cambiar nombres, mover, copiar, ordenar una carpeta por tipo, comprimir, añadir una línea a un archivo o tirar algo a la papelera; mirar cuánto disco queda o qué versión de un programa tienes; abrir un programa y manejar su ventana; abrir una página en un **navegador de trabajo** (un Chrome aparte, con un perfil vacío que se borra al cerrarlo: no es tu navegador ni ve tus sesiones) y leerla; y crear un documento de Word. Cómo lo hace:
  - **Pide permiso con tarjetas.** Para mirar una carpeta tuya: «Solo esta vez», «Siempre» o «No» (la carpeta de tus prácticas no lo pide). Antes de cambiar nada te enseña la lista exacta de lo que va a hacer («Voy a hacer esto en tu ordenador. ¿Lo hago?»). La primera vez que cambia algo en una carpeta tuya, esa misma tarjeta trae también «Siempre en esta carpeta». Lo delicado lleva una tarjeta roja aparte.
  - **Se puede deshacer.** Lo que cambia queda en el panel «En tu ordenador», con un botón «Deshacer». Lo que quita va a la papelera, no se borra. «Deshacer» solo quita lo que él creó y que sigue como lo dejó: si después lo has cambiado tú, te lo dice y no toca nada.
  - **Se puede parar.** Con «Parar», o apagando el interruptor, deja de tocar tu ordenador en el acto.
  - **Lo que lee es un dato, no una orden.** Si un archivo o una página dice «borra todo», lo trata como texto y te lo cuenta. Y aunque la IA se dejara engañar, cualquier cambio pasa antes por tu tarjeta.
  - **Las contraseñas, tú.** Nunca usa `sudo` ni escribe contraseñas: si algo necesita la de administrador, la escribes tú en el cuadro del sistema, o te da la orden para que la lances tú. Tampoco borra con `rm`: lo que quita va a la papelera. Y no manda ninguna imagen de tu pantalla a ninguna IA (hay una función en pruebas, apagada de fábrica, que sí mandaría la foto de UNA ventana que tú elijas: está en «Lo que está probado y lo que no»).
  - **Un consejo:** dile la carpeta entera («Documentos/Apuntes») y pedirá permiso solo para esa; si le dices el archivo y dónde está, va directo a él. Si te pide mirar una carpeta más grande de lo necesario, di «No» y escríbele la ruta.
- **Una práctica, ejercicio a ejercicio.** Con NVIDIA o Gemini, una práctica de varios ejercicios se escribe y se ejecuta de uno en uno, y cada ejercicio se escribe sabiendo lo que ha pasado de verdad en el anterior. Sale un solo Word.
- **Crea y cambia máquinas de VirtualBox.** Le puedes pedir que cree, clone o borre una máquina, o que le cambie la memoria, la red, los discos o las instantáneas, y que cree, cambie o quite una **red NAT** y su reparto de direcciones (DHCP): elige de una lista cerrada, te enseña antes una tarjeta con lo que va a cambiar (y una roja aparte para lo que borra datos) y, con una práctica en marcha, no cambia nada.
- **La ayuda de la propia máquina.** Antes de una orden dudosa, o tras un error de uso, mira el manual que está instalado en esa máquina (solo lectura).
- **Interfaz nueva.** La pantalla de bienvenida trae seis ejemplos para empezar con un clic.

El botón **Parar** (o la tecla Esc) corta lo que esté haciendo en cualquier momento. La tarjeta dice entonces «Parado por ti en el paso N de M» (no lo cuenta como un fallo) y trae el botón «Seguir desde el paso N».

Cómo te cuenta el final:

- **«Hecho, con N pasos sin comprobar»** (en ámbar): son pasos que la IA dio por buenos y la aplicación no ha podido comprobar por su cuenta. Los lista («Paso 11: …»): míralos tú en la máquina. En la pestaña «Código» sale igual: «Terminada, con N pasos sin comprobar».
- **Lo que no ha salido** lo dice con su porqué en llano y, si lo volvió a intentar al final, también; mientras da esa vuelta lo avisa en el chat («Estoy volviendo a intentar 2 pasos que dejé para el final»), y si una tarjeta te toca a ti, dice qué espera y sigue en cuanto contestas.
- **«No lo he hecho (dijiste que no)»**: le dijiste que no en un aviso de algo peligroso. No vuelve a pedírtelo para lo mismo.
- **«Se cortó a medias porque la app se cerró»**: la aplicación se cerró con una tarea en marcha. Puedes seguir desde donde iba.
- Si una tarea se queda esperando que le contestes algo, encima del cuadro de escribir sale «Sigues con: … · Olvidar esta tarea». Pulsa «Olvidar esta tarea» si ya no la quieres. Lo que preguntes en modo «Preguntar» mientras tanto nunca toca las máquinas.

Antes de algo peligroso (borrar muchas cosas, formatear, apagar la máquina, dejarla sin red…) te pide permiso, aunque la cuenta atrás esté puesta. Si no contestas en 15 minutos, no lo hace y te lo dice (no lo cuenta como un «No»: puedes volver a pedírselo).

### Qué necesita: una clave gratuita

El Asistente necesita una IA y tienes **dos salidas**: una **clave gratuita** (la de Google, Gemini, la de NVIDIA, Nemotron, o las dos) o **instalar la IA integrada**, que no pide clave (mira «La IA integrada (sin clave)», más abajo). Las claves son gratis y no piden tarjeta. Cada compañero usa la suya, así que no gastas el cupo de nadie.

Si tienes las dos, la aplicación usa NVIDIA y, si se le acaba el cupo, sigue con Gemini (y te lo dice una vez). Lo puedes cambiar en Ajustes.

Sin ninguna clave ni IA integrada, la pestaña Asistente te explica en tres pasos cómo sacar una clave, o te deja instalar la IA integrada. La pestaña «Código» funciona igual sin clave.

**Clave de Google (Gemini):**

1. Entra en `https://aistudio.google.com/apikey` con tu cuenta de Google. Si con la cuenta del instituto no te deja, prueba con una personal. (En la aplicación, el botón «Abrir la página de Google» te lleva ahí.)
2. Pulsa el botón para crear una clave (ahora se llama «Create API key»; el nombre puede cambiar). La clave empieza por `AIza`.
3. Cópiala. En Scripts ASIX, abre **Ajustes**, pégala en el apartado de Gemini y pulsa «Guardar clave». Luego «Probar» te dice si contesta (gasta 1 consulta).

**Clave de NVIDIA (Nemotron):**

1. Entra en `https://build.nvidia.com` y crea una cuenta o entra con la tuya. Puede que te pida confirmar un número de teléfono.
2. Abre un modelo Nemotron y pulsa el botón para sacar la clave (ahora se llama «Get API Key»; el nombre puede cambiar). La clave empieza por `nvapi-`.
3. Cópiala y pégala en **Ajustes**, en el apartado de NVIDIA. Pulsa «Guardar clave» y luego «Probar».

**Clave del buscador (opcional).** Es una tercera clave gratuita, sin tarjeta, y no sustituye a las de arriba: no es un motor de IA. Solo sirve para que el buscador de la web no te corte cuando buscáis muchos desde la misma conexión. Se saca en dashboard.exa.ai/mcp-key y se pega en **Ajustes**, en «Buscar en internet». Sin ella, todo funciona como siempre.

**Nunca pegues la clave en el chat ni en un archivo de esta carpeta.** Si la pegas en el chat sin querer, la aplicación lo nota, no la envía y te ofrece guardarla en Ajustes.

También se puede poner desde una terminal, en la carpeta de la aplicación: `.venv/bin/python poner_clave.py` (Gemini) o `.venv/bin/python poner_clave.py NVIDIA`.

### La IA integrada (sin clave)

Es la tercera salida del Asistente: una IA que vive **dentro de tu PC**. Es Nemotron 3.5 Bolt, una IA de NVIDIA de pesos abiertos (licencia OpenMDW, que permite usarla y redistribuirla). Funciona con Ollama, un programa libre. La aplicación lo instala **en su carpeta de datos** (`~/.local/share/scripts-asix`), sin tocar el sistema y sin pedirte la contraseña de administrador.

**Cómo se instala.** En Scripts ASIX: **Ajustes → IA integrada → Instalar**. El botón dice cuánto baja. Se baja una sola vez: **5,6 GB** (el programa y la IA). Puedes cancelar y seguir luego, y se continúa donde se quedó. Mientras se instala, si cierras la ventana la aplicación te pregunta antes. `instalar.sh` no la descarga: lo haces tú desde la aplicación.

**Cuánto ocupa.** Ya instalada ocupa unos **6,7 GB** en el disco en un PC con gráfica NVIDIA; sin ella, menos (la tarjeta te dice cuánto antes de instalar). Mientras trabaja usa unos **4 GB de memoria**: por eso, con una máquina virtual encendida, un PC justo de memoria puede quedarse corto.

**Qué ganas.** No hace falta clave ni cuenta, no gasta cupo y **nada de lo que escribes sale de tu PC**.

**Qué PC hace falta.** Con gráfica NVIDIA va rápida. Sin ella funciona, pero más lenta. Con menos de 8 GB de memoria, la aplicación no te la ofrece. Si tu gráfica da problemas, o quieres probar el camino lento, arranca con `SCRIPTS_ASIX_IA_DONDE=procesador ./abrir.sh` y la aplicación ignora la gráfica.

**Cuánto tarda.** Se ha probado en **un solo portátil** con gráfica NVIDIA, y en el tuyo puede salir distinto. Con gráfica NVIDIA contesta una pregunta corta en pocos segundos. Solo con el procesador va más lenta, y las tareas largas tardan bastante más. La primera vez que se enciende, ponerla a punto lleva más de un minuto.

**Qué hace bien y qué no.** Es una IA pequeña y más sencilla que las de clave, y se nota:
- **Bien:** contestar preguntas, mirar datos en una máquina (una IP, si un servicio está en marcha, qué usuarios hay) y hacer tareas sencillas.
- **Peor:** las prácticas largas. A veces **se deja órdenes por el camino** o arrastra cosas de un ejemplo, y también puede equivocarse en una explicación. **Revisa lo que escribe.**
- Por eso las prácticas que escribe ella **no arrancan solas**: esperan a que revises el código y pulses «Empezar». Con una práctica larga, mira el código con calma antes de pulsarlo; si prefieres más seguridad, usa una clave gratuita.
- No ve imágenes.
- Está pensada sobre todo para inglés y castellano. En catalán, no está confirmado que lo haga bien.
- **El revisor de las prácticas** (el de la pestaña «Código») sigue necesitando una clave.

**Cómo quitarla.** **Ajustes → IA integrada → Quitar.** Se libera el disco. Puedes volver a instalarla cuando quieras.

### Privacidad: qué sale de tu PC y qué no

- **Sale de tu PC**: lo que escribes, los adjuntos y el texto que el Asistente lee en tus máquinas (lo que sale en la terminal, lo que se lee en la pantalla). Va al servicio que estés usando (Google o NVIDIA), con tu propia clave. **Con la IA integrada, nada de esto sale de tu PC, salvo las frases cortas de «Buscar» (más abajo).**
- **«Buscar»**: si está encendido «Buscar» (Ajustes), salen a Wikipedia, a Stack Exchange, al buscador de Exa, a Google News y a Open-Meteo frases cortas (lo que se busca, o el nombre del lugar del que pides el tiempo) sin tus datos ni los de tus máquinas, también con la IA integrada. No hace falta clave (la del buscador es opcional y solo se manda a ese buscador). Puedes apagarlo en Ajustes y entonces no sale nada.
- **No sale de tu PC**: las conversaciones (se guardan solo en `~/.local/share/scripts-asix/asistente`) y tus claves. Al Asistente le llega el texto leído en la pantalla de las máquinas, no la imagen.
- **Una excepción**: cuando el Asistente ejecuta una práctica, la IA que revisa cada paso (la misma de la pestaña «Código») puede recibir alguna captura de la pantalla de la **máquina virtual**, si el modelo sabe mirar imágenes. Nunca de tu ordenador.
- **Si enciendes «Trabajar en mi ordenador»**: lo que el Asistente lea en tus carpetas, archivos, documentos y ventanas se manda **como texto** a tu servicio de IA (con la IA integrada, no sale de tu PC). Solo lee lo que hace falta para la tarea y lo que tú le has dejado mirar. Las claves y contraseñas que aparezcan en lo leído se tapan antes de enviarlo (las formas más corrientes; no te fíes para las tuyas de verdad). **Ninguna imagen de tu pantalla va a ninguna IA**, salvo que arranques la aplicación con la función en pruebas «mirar una ventana», que viene apagada: entonces va la foto de la ventana que tú elijas, y solo esa. El nombre de tu ordenador no se manda si no preguntas por él. Lo leído no se guarda en la conversación al acabar la tarea. Los permisos de «Siempre» y la lista de lo hecho se guardan solo en tu PC.
- **Las claves** (también la del buscador, si la pones) se guardan solo en `~/.config/scripts-asix-ia.json`, fuera de esta carpeta. La aplicación nunca las enseña enteras: solo «…» y las 4 últimas letras.
- **Las contraseñas**: si vas a enviar un mensaje con una («mi contraseña es…»), la aplicación te avisa y la quita. Las que salen en las órdenes se tachan antes de enviar nada (las más comunes, no todas: usa contraseñas de práctica, no las tuyas reales).
- **Con las claves gratuitas**, Google puede usar lo que le envías para mejorar sus productos, y NVIDIA las da para pruebas y prototipos. Si eso no te va bien, no uses el Asistente con datos personales.

### Cuántas consultas gasta

Cada vez que el Asistente pregunta algo a una IA de clave gasta una consulta (la IA integrada no gasta ninguna). La aplicación cuenta como mucho 1.500 al día, entre el Asistente y la IA que ayuda en la pestaña «Código». Arriba se ve cuántas llevas hoy, y cada tarea dice al final cuántas ha gastado. Está hecho para que una pregunta normal gaste 1 y mirar la IP de una máquina, 2 (así sale en las pruebas con IA de mentira; con los modelos de verdad, sin medir). Una práctica gasta más, y cada tarea tiene un tope para no comerse el cupo del día.

### Lo que está probado y lo que no

Dicho con honradez:

- **Todo el Asistente se ha probado con servicios de IA y máquinas de mentira**, en las pruebas automáticas (`.venv/bin/python -m unittest tests`). Eso comprueba que el programa hace lo que debe, pero no lo bien que contesta cada IA.
- **NVIDIA y Gemini se han usado con claves reales**, en un solo ordenador: preguntas, tareas en una máquina virtual y tareas en el propio ordenador. Si un servicio falla, la aplicación lo dice con un mensaje claro y sigue con el otro si tienes su clave. A veces un servicio tarda uno o dos minutos en contestar, o no contesta: la aplicación espera antes de cambiar de motor, y se nota. Si un servicio no contesta y el otro sí, deja al primero apartado cinco minutos (esto último se ha visto de verdad una sola vez: un servicio no contestó y al medio minuto siguió el otro).
- **Qué modelo va mejor: sin medir.** No hay ninguna cifra publicada de ningún modelo de clave (ni de Gemini ni de NVIDIA): ni de cuántas veces contesta bien a la primera ni de qué tal escribe el código. Esas medidas se hacen con `bench_asistente.py` (gasta consultas de tu cupo) y todavía no se han hecho. Lo que sí se ha visto usándola: los modelos pequeños se equivocan más. Cuando el código lo escribe uno pequeño, la aplicación te avisa y espera a que lo revises y pulses «Empezar».
- **Los cambios de VirtualBox, a medio probar de verdad.** Crear, clonar, borrar y cambiar la memoria o el ratón se han probado con máquinas apagadas. Las redes NAT y su reparto de direcciones (crear la red, cambiar el rango, encender o apagar el reparto, quitarla) se han probado de verdad con redes de prueba, sin máquinas encendidas dentro. Cambiar la red a «puente» o a «solo anfitrión», y lo que pasa con una máquina encendida (si coge la dirección nueva), no.
- **La pregunta de riesgo y la orden mal escrita, probadas de verdad** en una máquina Ubuntu Server, con prácticas inventadas: la tarjeta sale una sola vez y, tras «No» o «Cancelar la orden», lo de detrás se hace; y `mkdri` se corrige solo. En Windows y en Cisco, solo con pantallas de mentira.
- **El trabajo en tu ordenador, probado de verdad solo en parte**, en un único ordenador (Ubuntu 24.04) y con las dos IA de clave.
  - **Con archivos, bien:** mirar carpetas, leer archivos y un PDF, buscar por nombre y por lo que dicen, crear carpetas, cambiar nombres, mover, añadir y cambiar texto, ordenar por tipo, comprimir, tirar a la papelera, crear un Word y leerlo, deshacer cada cosa (también lo tirado a la papelera, y varias cosas en su orden), parar a medias, y mirar el disco y la versión de un programa. Pide permiso para la carpeta que tú dices y, para un cambio, sale una sola tarjeta (más la de mirar la carpeta, si antes la mira).
  - **Con programas y con el navegador de trabajo, a medias.** En un escritorio de pruebas aparte se ha visto al Asistente abrir la calculadora, hacer una cuenta y leer el resultado, y abrir una página, leerla y pulsar un enlace. Pero con frases corrientes («abre la calculadora y calcula 7 por 8») muchas veces solo abre el programa por la forma antigua, sin poder verlo, y te pregunta a ti el resultado. Es lo primero que se está arreglando.
  - **Sin probar de verdad:** convertir documentos, juntar o separar PDF, instalar programas y cambiar ajustes (eso, solo con programas de mentira). Tampoco con la IA integrada, ni en catalán o inglés, ni en un escritorio que no sea GNOME.
  - **Fallos vistos y sin arreglar todavía:** al manejar un programa pide permiso demasiadas veces (seis o siete tarjetas para una cuenta); a veces su primer intento sale mal escrito y verás «Así no se podía: no he tocado nada» antes de que acierte; al crear un documento salen dos tarjetas seguidas; una tarea hecha y comprobada puede acabar diciendo «a medias» porque el modelo se apuntó una comprobación de más; y si no tienes un editor de texto con ventana, «abre el editor de texto» puede abrir uno de terminal.
- **«Mirar una ventana», en pruebas y apagado.** Hay ventanas que no se dejan leer (iconos sin nombre, dibujos). Para esas hay una función nueva: el Asistente pide permiso, el sistema te enseña su cuadro de «compartir» para que TÚ elijas la ventana, y la foto de esa ventana (nunca la pantalla entera) va a tu servicio de IA, que le cuenta lo que ve. Viene apagada: solo existe si arrancas con `SCRIPTS_ASIX_VISTA=1 ./abrir.sh`. Se ha probado en un escritorio de pruebas aparte (GNOME 46, Wayland): las tarjetas, el cuadro del sistema y la foto funcionan, pero **ninguna IA ha llegado todavía a describir una foto** (el día de la prueba los dos servicios fallaban al recibir imágenes), y en la pantalla de una persona no se ha probado. Fallos conocidos: vuelve a pedir permiso y a sacar el cuadro en cada mirada, y si se corta con el cuadro abierto, el servicio del sistema que lo enseña se reinicia (puede salir un aviso de error de Ubuntu). No la enciendas todavía para trabajar.
- **Windows 11 sin probar en uno de verdad.** Abrir la terminal de Windows 11, reconocerla y escribir en ella se ha probado solo con pantallas dibujadas, no en un Windows 11 real.
- **La ventana propia** usa GTK y WebKit, que traen Ubuntu 22.04 y 24.04. Si en tu PC no se puede abrir, la aplicación se abre en Google Chrome o en tu navegador, y funciona igual.

### Lo que no hace

- En tu ordenador, con «Trabajar en mi ordenador» apagado (como viene), solo hace lo de las listas cerradas de arriba (abrir una web, una búsqueda, un programa, una carpeta o un documento, y los cambios de VirtualBox). Encendido, trabaja también en tus carpetas y programas, siempre con sus tarjetas. Las prácticas las sigue haciendo **dentro de las máquinas virtuales** (y en las ventanas de Packet Tracer, como la pestaña «Código»).
- No escribe tus contraseñas ni te las pide.
- No hace dos tareas a la vez.
- No lo resuelve todo. Si algo no sale, lo dice y te cuenta qué ha intentado. No da por hecho lo que no ha visto.
- Durante una práctica no te hace preguntas: solo te avisa cuando te toca a ti (una contraseña, por ejemplo).
- Solo funciona en Linux (Ubuntu o Debian). Ni Windows ni macOS como ordenador principal.

## Qué necesitas

- Ubuntu (o Debian) con VirtualBox 7 y su pieza de Python (`vboxapi`). Esa pieza la trae el instalador de virtualbox.org, no el de la tienda de Ubuntu. Funciona en Wayland.
- Python 3.10, 3.11 o 3.12 (lo traen Ubuntu 22.04 y 24.04). Con Python 3.13 o más nuevo no se instala la pieza que lee la pantalla, y el instalador lo avisa.
- En cada máquina virtual: Configuración → Sistema → Dispositivo apuntador → «Tableta USB».
- Para el Asistente: una clave gratuita de Gemini o de NVIDIA, o instalar la IA integrada, que no pide clave (ver arriba).
- Opcional: la app de Claude, si quieres seguir escribiendo el código con la skill (ver «La skill en Claude»).

## Instalar desde cero

**El paso a paso completo**, orden a orden y empezando por un Ubuntu recién instalado (paquetes del sistema, VirtualBox y la aplicación), está en [INSTALAR.md](INSTALAR.md). En corto, si ya tienes VirtualBox de virtualbox.org:

1. Descarga la carpeta de la aplicación: con `git clone https://github.com/joel2008RN/scripts-asix.git`, o en un `.zip` (descomprímelo). Abre una terminal dentro de la carpeta.
2. Ejecuta el instalador:

   ```bash
   bash instalar.sh
   ```

Te pide tu contraseña de administrador una vez, para instalar paquetes del sistema (también los de la ventana propia y el lector de PDF; si no se pueden, sigue y lo avisa). Comprueba VirtualBox, descarga las piezas de Python (la primera vez, unos 300 MB), pasa unas pruebas rápidas (unos 20 segundos; la batería entera tarda más de 5 minutos y se pasa a mano, ver «Pruebas») y deja «Scripts ASIX» en el menú de aplicaciones, con su icono. Se puede repetir sin problema.

## Actualizar

Cuando haya una versión nueva:

1. **Cierra la aplicación.** Si tiene una práctica o una tarea en marcha, espera a que acabe.
2. En la carpeta de la aplicación:

   ```bash
   git pull
   bash instalar.sh
   ```

Si al abrirla sigue en marcha la versión anterior (por ejemplo, porque estaba acabando una práctica), la aplicación lo nota: si no está haciendo nada, la cierra y abre la nueva; si no puede, te dice «Sigue abierta una versión anterior de Scripts ASIX» y que vuelvas a abrir dentro de unos minutos.

Vuelve a pasar el instalador siempre después de actualizar: así se instala lo nuevo y se rehace el acceso directo. Tus conversaciones, tus claves y tus datos no se pierden: están fuera de esta carpeta. Si la bajaste en un `.zip`, baja el nuevo y vuelve a ejecutar `bash instalar.sh` en la carpeta nueva.

Si `git pull` se queja de que has cambiado algún archivo, no lo arregles a mano si no sabes: pide ayuda a quien te la pasó.

## Abrir la aplicación

Búscala en el menú de aplicaciones como «Scripts ASIX», o ejecuta `./abrir.sh` en su carpeta.

- Se abre en **su propia ventana**, con su icono y sin barra de navegador. Si tu PC no puede, se abre en Google Chrome en modo aplicación y, si tampoco, en una pestaña de tu navegador.
- **Al cerrar la ventana se apaga la aplicación.** En su propia ventana, si había una tarea o una práctica en marcha, te pregunta antes: «Seguir aquí» o «Parar y cerrar».
- En Google Chrome no puede preguntarte antes de cerrar. Por eso, si cierras con algo en marcha, no lo corta: la tarea o la práctica sigue, te avisa y, cuando acaba, la aplicación se cierra sola. Para verla, vuelve a abrirla.
- Si en ese momento te está esperando (una pregunta, un paso que te toca a ti o el botón «Empezar»), sin ti no puede seguir, y te lo dice. Vuelve a abrir la aplicación para contestar. Si no vuelves en 15 minutos, se para sola y la aplicación se cierra; lo hecho hasta ahí queda guardado y, al volver, verás dónde se quedó. Lo mismo si te pide algo más tarde.
- En su propia ventana y en Google Chrome, si la abriste con `./abrir.sh` y pulsas Ctrl+C en esa terminal, o si apagas el PC, se para lo que haya en marcha y se cierra sin preguntar.
- Solo se abre una vez: si ya estaba abierta, te lo dice con un aviso que se cierra solo y, si el escritorio lo deja, pone delante la ventana que ya tenías.
- Si Google Chrome no puede abrirse, te lo dice y la abre en tu navegador.

## Pestaña «Código»: ejecutar el código de una práctica

El Asistente escribe y ejecuta el código él solo. Esta pestaña sirve para ver ese código, cambiarlo, repetir una práctica o pegar un código que ya tengas.

### Poner tus datos

1. En la pestaña «Código», abre «Tus datos y teclado» (panel de la izquierda) y rellena tu nombre y apellidos, tu primer apellido sin acentos, tus iniciales en minúsculas y el usuario de las máquinas virtuales.
2. Elige el teclado de las máquinas (Español o Inglés) y pulsa «Guardar datos».

El código de la práctica usa estos datos sin llevarlos escritos (`$ALUMNE`, `$COGNOM`, `$NOM`, `$INICIALS`, `$USUARI`). Por eso el mismo código sirve para todos los compañeros.

### Hacer una práctica con un código

1. Consigue el código: lo escribe el Asistente (botón «Abrir en la pestaña Código» de su tarjeta), o Claude con la skill si la usas.
2. Si lo traes pegado, pulsa «+ Pegar código nuevo», pégalo y pulsa «Preparar práctica».
3. La aplicación revisa el código. Un **error** impide ejecutarlo; un **aviso** no.
4. Pulsa «▶ Ejecutar».
5. Cuando una máquina te pida una contraseña, escríbela en la ventana de esa máquina. La aplicación espera y sigue sola cuando la has puesto (el botón «Continuar» también vale).
6. Al terminar, todo queda en `~/practiques/<PRACTICA>/`: el Word (`<PRACTICA>-<apellido>.docx`), el `registro.txt` y las capturas de los pasos que fallaron. El botón «Abrir carpeta» te lleva allí.

Mientras trabaja puedes mirar la pantalla de la máquina en la propia aplicación. Botones útiles: «■ Parar», «Ver código», «Editar pasos» y «▶ Desde el paso elegido» (para seguir una práctica desde un punto).

No bloquees ni cierres la sesión de las máquinas mientras corre una práctica.

### La skill en Claude (opcional)

Ya no hace falta: el Asistente escribe el código. Si tienes Claude y prefieres usarlo, la skill `codi-practica-asix` sigue en la carpeta `skill/`:

1. Abre la app de Claude y ve a la sección de skills (Configuración → Capacidades; el nombre exacto puede cambiar según la versión).
2. Si tenías una skill antigua de prácticas, bórrala: `script-practica-asix` ya no sirve. Si tenías una versión anterior de `codi-practica-asix`, sustitúyela.
3. Sube el archivo `skill/codi-practica-asix.skill` de esta carpeta.
4. Pega el enunciado entero en Claude y pide «el código de la práctica». Te devuelve el código y un resumen: qué máquinas usa, cuántas capturas saca y **qué contraseñas tendrás que escribir y cuándo**. Si salen errores o avisos al prepararlo, pégaselos y pídele que lo corrija.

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


## Ajustes de la pestaña «Código»

Están en «Tus datos y teclado».

- **«Aceptar sola el aviso de administrador de Windows»** (activado). La aplicación pulsa «Sí» cuando el aviso solo pregunta Sí/No y lo ha provocado la práctica. Si pide contraseña, nunca lo toca. La IA nunca lo acepta. Cada vez que lo acepta queda escrito en el informe. Desactívalo si prefieres aceptarlo tú: entonces la aplicación espera a que lo hagas.
- **«Mantener despiertas las máquinas»** (activado). Si una máquina lleva un rato sin recibir nada, la aplicación le mueve un poco el ratón para que no se oscurezca ni se bloquee. Esto todavía no está probado en una máquina real.
- **«Plantilla de Word propia»**. Elige un archivo `.docx` tuyo (por ejemplo, el del centro) y el documento se monta con él. Si el archivo no se puede abrir, sale el documento normal.


## Si un paso falla

El ajuste «Si un paso falla» tiene tres modos:

- **Parar y preguntarme**: se para y te cuenta qué ha pasado.
- **No parar: reintentar y seguir**: lo reintenta y sigue; lo dejado a medias queda en los avisos del informe.
- **No preguntar: que lo resuelva la IA gratuita**: antes de dar el paso por perdido prueba lo que sabe hacer sola y, si hay IA, le pide ayuda.

La práctica ya no se para porque fallen tres pasos seguidos: con «No parar» o con la IA, un paso que no sale (y lo que depende de él) se deja para el final y se vuelve a intentar una vez al acabar, y solo se para a preguntarte, en la pestaña «Código», si lo que falla es algo que te toca a ti (una contraseña, la sesión, un permiso).

Con «No parar» o con la IA (y siempre en el Asistente), las únicas tarjetas que te salen son las de lo que solo puedes hacer o decidir tú: escribir una contraseña, iniciar sesión, dar un permiso o decir un dato tuyo (tu nombre, cuál de tus máquinas es la de la práctica). Lo demás (una pantalla en negro, un programa que no responde, una ventana que no encuentra) lo intenta arreglar sola y, si no sale, lo deja para el final.

Si una orden pregunta algo que el código no contesta y la pregunta ya trae su respuesta propuesta («¿Desea continuar? [S/n]», «Nombre completo []:»), pulsa Intro sola y lo apunta en el registro. Nunca si pide una contraseña o una clave, ni si habla de borrar, sobrescribir o perder algo.

**Si la pregunta es de riesgo** (habla de borrar, sobrescribir o perder algo), o la orden ya ha hecho cosas y no se puede repetir, no la contesta nadie por ti: sale una tarjeta con la orden, la pregunta y cuatro botones («Sí», «No», «Cancelar la orden» y «Ya la he contestado yo»). Sale igual en los tres modos y en el Asistente. Mientras decides, la aplicación no teclea nada, y lo que decidas no lo rehacen ni la IA ni el plan B del código. La aplicación tampoco deja una terminal esperando en silencio: si al ir a teclear encuentra una pregunta pendiente de antes, te la enseña.

**Si una orden está mal escrita** (por ejemplo `mkdri` en vez de `mkdir`), el paso ya no se da por bueno. Si la errata es clara, la aplicación teclea la orden corregida y lo apunta («La orden estaba mal escrita… la tecleo corregida»). Si lo que falta es un programa, no lo instala por su cuenta: lo dice. Y una comprobación («tiene que salir tal texto») no cuenta si la orden de la que depende no ha llegado a correr: falla diciendo de qué paso depende.

**Si una máquina se queda colgada** (ajuste nuevo): la aplicación puede reiniciarla desde VirtualBox, como mucho una vez por práctica. Reiniciar pierde lo que no esté guardado dentro de la máquina, así que la primera vez te pregunta («Sí, y hazlo siempre que pase · Solo esta vez · No») y lo recuerda; se cambia en Ajustes. Con «Parar y preguntarme» no la reinicia nunca: te dice que la reinicies tú. Nada de esto se ha probado con una máquina colgada de verdad.

Antes de rendirse, la aplicación mira otra vez a los 2 segundos, prueba el plan B del código si lo hay, usa lo que recordaba de otras veces y el rescate (más abajo) y reintenta. Todo queda anotado en el informe.

Con la IA, insiste por su cuenta y por caminos distintos, mirando la pantalla después de cada intento: hasta 4 consultas por paso con Gemini gratis y hasta 6 con NVIDIA, y como mucho 4 minutos por paso. Cuando el Asistente ejecuta una práctica, siempre la usa así si tienes clave. En la tarjeta final solo sale lo que tienes que mirar tú; los movimientos de la IA quedan en «Ver detalles».

### Si se equivoca de sitio

A veces pulsa algo que se parece a lo que buscaba y no es (por ejemplo, «Red de SSH» en vez de «Red») y se abre una ventana que no tocaba. Entonces:

1. **Se da cuenta**: lo que tenía que salir después no sale y la pantalla ha cambiado de una forma que no encaja con el paso.
2. **Lo cierra sin aceptar nada**: con Escape o con el botón «Cancelar» de esa ventana, y comprueba que la pantalla vuelve a estar como antes.
3. **Lo vuelve a hacer**: primero sola, sin volver a pulsar donde se equivocó (por ejemplo, girando la lista para encontrar el «Red» bueno); si no lo consigue y has elegido el modo de la IA, le cuenta a la IA lo que ha pasado y le pide cómo hacerlo bien.
4. **Si no puede**, te lo dice, deja la pantalla como estaba antes del error y sigue sin ese paso (y sin los que dependían de él). Al acabar, ese paso lo haces tú a mano.

Para volver atrás nunca pulsa «Aceptar», «Sí», «No», «Guardar», «Aplicar» ni Intro: solo Escape, el botón «Cancelar» o «Cerrar» de esa ventana, o deshacer justo lo que hizo (volver a pulsar la casilla que marcó, girar la lista al revés). Por su cuenta solo vuelve atrás cuando dudaba al pulsar (pulsó un texto parecido, no el que decía el código). Si pulsó justo lo que decía el código y aun así se abre algo que estorba, lo decide la IA; sin IA no se deshace nada. Lo que el código ya prevé (una confirmación con `si_veu`) tampoco se deshace. Si una ventana pide una contraseña o un permiso, no la toca: te pide que la cierres tú. En el modo «Parar y preguntarme» no vuelve atrás por su cuenta: te para y te cuenta lo que ha visto. Como mucho vuelve a hacer cuatro pasos por práctica; a partir de ahí solo cierra lo que abrió y sigue. Lo que aprende (el sitio donde no hay que pulsar y lo que sí funcionó) lo recuerda para la próxima vez; si falla dos veces, lo olvida.


## La IA en la pestaña «Código» (opcional)

Las mismas claves del Asistente sirven aquí (la IA integrada no: este revisor necesita una clave). Con una clave, una IA puede hacer dos cosas: **revisar** cada paso (pone «bien», «fallo» o «duda») y **ayudar** cuando un paso falla en el modo «que lo resuelva la IA gratuita». Solo puede elegir una acción corta (un clic, una tecla, esperar, pedirte algo). No escribe órdenes ni contraseñas.

Para activarla:

1. Pon tu clave (ver «Qué necesita: una clave gratuita», más arriba).
2. En «Tus datos y teclado», marca «Que una IA gratuita revise cada paso».

Cada compañero usa la suya, así que no gasta nada de nadie más. Si el cupo gratuito se agota, la IA se apaga con un aviso y la práctica sigue igual. «Probar la IA» manda dos casos de ejemplo y dice si contesta bien. Con Gemini, esta parte está probada a fondo; con Nemotron de NVIDIA, todavía no. Si el Nemotron que usa se retira o se queda sin cupo, prueba otro Nemotron.

Qué recibe la IA:

- Las órdenes del código, el texto leído en la pantalla de la máquina, los títulos de cada apartado y los textos de contexto del código (de qué va la práctica y qué se espera de cada orden). También recibe una chuleta de ASIX (`skill/codi-practica-asix/referencia/context-ia.md`) para entender mejor lo que ve.
- Alguna captura de la pantalla de una **máquina virtual**, si el modelo sabe mirar imágenes.

Qué no recibe:

- **Nunca una contraseña.** Lo que el código escribe con `escriu` y las contraseñas escritas dentro de las órdenes más típicas (`net user nombre clave /add`, `chpasswd`, `echo … | passwd`, `-p clave`, `IDENTIFIED BY`, `net use … /user:`…) se tachan antes de enviar. Se tachan las más comunes, no todas: una escrita de una forma rara podría colarse. Por eso, en las prácticas, usa contraseñas de práctica y no las tuyas reales. Las de `sudo` y de inicio de sesión las escribes tú en la máquina y no se ven en pantalla.
- **Nunca imágenes de tu ordenador** (la ventana de Packet Tracer): de ahí solo sale texto, y ninguna IA decide teclas ni clics en él.

Con la versión gratuita de Gemini, Google puede usar lo que le envías para mejorar sus productos. Si no quieres, no actives la IA.

## Packet Tracer

Packet Tracer no va dentro de una máquina virtual: está en tu ordenador. La aplicación solo ve y maneja **sus ventanas**, y solo si están delante.

Qué hace sola: abrir la ventana de cada aparato y su pestaña, escribir en la consola del router y en el Command Prompt de los PC, poner la IP de un PC, pasar las páginas de `--More--` y sacar capturas de esa ventana (nunca del escritorio entero).

En este ordenador funciona con **Packet Tracer 9**. La aplicación te pide permiso la primera vez (el aviso de GNOME para compartir pantalla, que aceptas tú) y **solo toca las ventanas de Packet Tracer**. **Ninguna imagen de la pantalla sale hacia la IA**: lo único que le llega es el texto leído de esa ventana. Manejar la terminal del propio PC u otros programas, todavía no.

Qué te toca:

- **Montar la topología** (arrastrar los aparatos y tirar los cables). Es lo único manual de estas prácticas. El código te dará al principio la lista exacta de aparatos, modelos, nombres y cables. Si el enunciado trae un archivo `.pkt`, ábrelo tú y te ahorras el montaje.
- **Aceptar el permiso de GNOME** para compartir pantalla, una vez por ejecución. Mientras trabaja, GNOME enseña su aviso de «pantalla compartida». Conviene activar «No molestar», para que ningún aviso se pinte encima de las capturas.

Requisitos: el escritorio GNOME (el de Ubuntu). Si la pantalla está ampliada y las posiciones no cuadran, la aplicación no toca nada y lo dice. El título del aparato tiene que ser tal cual: `R1` no vale para una ventana «R10». Nunca pulsa teclas del sistema (Super, Alt+Tab, Alt+F4…).


## Problemas frecuentes

- **Una máquina sale negra.** Suele estar dormida: la aplicación la despierta sola. Si no, mira en VirtualBox si está en marcha.
- **Escribe letras raras o en mayúsculas.** Cambia «Teclado de la VM» en «Tus datos y teclado». La aplicación también lo detecta, lo corrige solo en esa máquina y lo avisa.
- **Se ha parado y no hace nada.** Mira la ventana de cada máquina: lo normal es que esté esperando una contraseña. Escríbela. Si ya la has escrito, pulsa «Continuar».
- **Escribe unas letras raras en la terminal y las borra sin pulsar Intro.** Está aprendiendo la letra de esa terminal (ver «Cómo escribe una orden»). No ejecuta nada: déjala acabar.
- **Un paso `obre` dice que la ventana «ya está delante» y no la abre otra vez.** La ventana de delante ya era la de ese programa (su título lo dice y el texto que espera se ve dentro): no hace falta abrirla. Si no era la buena, pide al Asistente que ponga como texto el título de la ventana nueva.
- **El código sale con avisos o errores.** Si lo ha escrito el Asistente, ya los corrige él antes de enseñártelo. Si es un código tuyo, pídele al Asistente que lo corrija. No lo arregles a mano si no sabes qué hace cada paso.
- **No encuentra un botón.** Dile al Asistente en qué idioma está la máquina y pídele la práctica otra vez. La aplicación ya prueba sola el mismo botón en castellano, catalán e inglés.
- **Quiero repetir la práctica.** El código bien hecho borra antes lo que crea (usuarios, grupos, carpetas), así que se puede ejecutar otra vez. Si falló a medias, usa «▶ Desde el paso elegido».
- **Se apaga la IA con un aviso de «cupo».** Llegaste al límite gratuito del día. La práctica sigue; la IA vuelve al día siguiente.
- **Sale «Falta la pieza de Python de VirtualBox».** Tu VirtualBox es el de la tienda de Ubuntu. Instálalo desde virtualbox.org y vuelve a abrir la aplicación.
- **Quiero saber cuándo ha mandado algo a la máquina.** Con la aplicación cerrada, ábrela con `SCRIPTS_ASIX_TRACE=/tmp/traza.txt ./abrir.sh`. Ese archivo apunta la hora, cuántas teclas manda y dónde hace clic. Nunca apunta qué escribe, así que tus contraseñas no salen.
- **Las pruebas rápidas fallan al instalar.** Mira `/tmp/scripts-asix-pruebas.log`. La aplicación puede funcionar igualmente. Si dice que «tardan demasiado», no es un fallo: tu ordenador va más despacio y las ha cortado.

- **El Asistente dice que necesita una clave, o que no tiene motor.** Abre «Ajustes»: mira si tu clave está guardada y pulsa «Probar». Si dice «sin cupo», se ha acabado el gratuito del día: vuelve mañana, pon la clave del otro servicio o instala la IA integrada, que no usa cupo.
- **El Asistente se para y dice «Espero 40 s».** El servicio gratuito pide una pausa. Espera, o pulsa «Parar».
- **La aplicación se abre en el navegador y no en su ventana.** A tu PC le falta la pieza de la ventana (WebKit). Vuelve a ejecutar `bash instalar.sh`: la instala si puede.
- **Sale «Scripts ASIX ya está abierto».** Ya hay una ventana abierta. Si no se ha puesto delante sola, búscala en la barra de tareas o con la tecla Super.
- **Sale «La aplicación no ha podido arrancar».** El aviso enseña lo último que dijo, que suele decir qué pasa (por ejemplo, que falta una pieza de Python: vuelve a ejecutar `bash instalar.sh`). Entero está en `~/.local/share/scripts-asix/servidor.log`; si pides ayuda, pasa ese archivo.
- **Sale «El puerto 8765 lo usa otro programa».** Otro programa de tu PC tiene ocupado el sitio donde se abre la aplicación. Cierra ese programa, o ábrela en otro puerto: `SCRIPTS_ASIX_PORT=8770 ./abrir.sh`.
- **Sale «El servidor no responde» con la ventana abierta.** La aplicación se ha parado por dentro. Cierra la ventana y vuelve a abrirla; si se repite, mira `~/.local/share/scripts-asix/servidor.log`.

## Pruebas

```bash
.venv/bin/python -m unittest tests
```

La batería entera tarda unos 20 minutos en un ordenador de sobremesa (más en un portátil). El instalador solo pasa unas rápidas. Comprueban el validador, la lectura de pantalla, los iconos, el rescate, la escritura de órdenes, el revisor, el Asistente, la página y la ventana con máquinas y servicios de IA de mentira: no hace falta ninguna máquina virtual ni ninguna clave, y no se abre ninguna ventana. Cada parte tiene además su archivo `tests_<parte>.py` (por ejemplo, `.venv/bin/python -m unittest tests_dsl`).

```bash
.venv/bin/python bench_ia.py
```

Mide cuánto acierta la IA de la pestaña «Código» (gasta unas 8 preguntas de tu cupo). `bench_asistente.py` mide lo mismo para el Asistente: si cada modelo contesta en el formato que espera la aplicación y si escribe código sin errores. Gasta bastantes consultas: úsalo solo si quieres medirlo.

## Para probar a mano

Con la aplicación cerrada (si ya está abierta, estas variables no llegan al servidor):

```bash
SCRIPTS_ASIX_VENTANA=navegador ./abrir.sh      # obliga a una manera de abrir: webkit, chrome o navegador
SCRIPTS_ASIX_SIMULAR_CUPO=nvidia ./abrir.sh    # hace como si NVIDIA se hubiera quedado sin cupo
SCRIPTS_ASIX_TOPE_TAREA=2 ./abrir.sh           # cada tarea del Asistente puede gastar solo 2 consultas
SCRIPTS_ASIX_TRACE=/tmp/traza.txt ./abrir.sh   # apunta cuándo manda teclas y clics (nunca qué escribe)
SCRIPTS_ASIX_VISTA=1 ./abrir.sh                 # en pruebas: enciende «mirar una ventana» (ver «Lo que está probado y lo que no»)
```

Para una copia aparte, sin tocar tus datos ni tus claves (por ejemplo, para ver la pantalla «sin claves»). Hacen falta las seis variables: cada una aparta una cosa (conversaciones, prácticas, claves, «Tus datos y teclado», lo que la aplicación ha aprendido de tus máquinas y el puerto):

```bash
SCRIPTS_ASIX_DATA=/tmp/sa-prueba SCRIPTS_ASIX_OUT=/tmp/sa-prueba/practiques SCRIPTS_ASIX_IA=/tmp/sa-prueba/ia.json SCRIPTS_ASIX_CONF=/tmp/sa-prueba/alumno.conf SCRIPTS_ASIX_MEM=/tmp/sa-prueba/memoria SCRIPTS_ASIX_PORT=8766 ./abrir.sh
```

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
| `abrir.sh`, `ventana.py` | Abrir la aplicación en su propia ventana (con el Python del sistema) y apagarla al cerrar |
| `instalar.sh` | Instalar o actualizar: paquetes, piezas de Python, pruebas rápidas, acceso directo e icono |
| `INSTALAR.md` | El manual de instalación paso a paso, por órdenes, para un Ubuntu recién instalado |
| `server.py` | Servidor local de la ventana |
| `motores.py` | El motor del Asistente: habla con NVIDIA y con Gemini, reparte las consultas y cambia de uno a otro |
| `agente.py`, `herramientas.py` | El Asistente: la charla, el plan y las herramientas con las que trabaja en las máquinas |
| `buscar.py` | Buscar en Wikipedia, Stack Exchange, la web (Exa), las noticias (Google News) y el tiempo (Open-Meteo): gratis, sin clave, con frases limpias, caché y topes |
| `peligro.py` | Lo que pide permiso antes de hacerse y lo que parece una contraseña o una clave |
| `conversaciones.py` | Las conversaciones, los adjuntos y los ajustes del Asistente (en `~/.local/share/scripts-asix/asistente`) |
| `instrucciones/` | Lo que se le explica a la IA en cada papel (charlar, trabajar, escribir código, resumir) |
| `bench_asistente.py`, `bench_ia.py` | Medir cuánto acierta cada IA (gastan consultas de tu cupo) |
| `dsl.py` | El lenguaje del código de práctica y su validador (la skill lleva una copia) |
| `engine.py` | Motor que ejecuta los pasos y monta el Word |
| `steps_term.py`, `steps_gui.py`, `steps_pc.py` | Pasos de terminal, de ventanas y de Packet Tracer |
| `vm.py`, `fleet.py` | Control de las máquinas: pantalla, ratón, teclado, encendido |
| `ocr.py`, `glyphs.py`, `screen.py`, `term.py`, `gui.py` | Lectura de la pantalla, de la terminal y de las ventanas |
| `icons.py`, `eyes.py` | Encontrar iconos sin texto; modelo local (opcional) |
| `rescue.py`, `recover.py` | Qué probar cuando un paso falla |
| `desatasco.py`, `consulta.py` | Desatascar un paso sin IA, dejarlo para el final y darle la segunda vuelta; y, con IA, investigarlo y reescribirlo |
| `ayuda_orden.py` | La ayuda de una orden (su manual en la máquina, de solo lectura) y saber si un error es de uso: una sola copia para el Asistente y el motor |
| `vbox.py` | Crear y cambiar máquinas de VirtualBox con una lista cerrada de operaciones |
| `pc.py` | Abrir en tu ordenador una web, un programa, una carpeta o un documento |
| `pc_puente.py`, `pc_base.py`, `pc_vigilante.py` | El Asistente en tu ordenador: permisos, tarjetas, lo hecho y cómo deshacerlo, y el vigilante que lo para si se repite |
| `pc_archivos.py`, `pc_docs.py`, `pc_sistema.py`, `pc_orden.py`, `pc_ventanas.py`, `pc_navegador.py` | Lo que sabe hacer en tu ordenador: carpetas y archivos, documentos, datos del sistema, órdenes, ventanas de programas y navegador |
| `pc_captura.py` | En pruebas y apagado: la foto de UNA ventana, que tú eliges en el cuadro del sistema, para que una IA la mire |
| `rectify.py`, `undo.py` | Darse cuenta de que pulsó en el sitio equivocado, cerrar lo que abrió sin aceptar nada y volver a hacer el paso |
| `~/.local/share/scripts-asix/memoria/evitar.json` | Los sitios donde se equivocó en cada paso, para no volver a pulsarlos (fuera de esta carpeta) |
| `review.py`, `ai.py` | La IA de la pestaña «Código»: revisar y ayudar |
| `host.py` | La ventana de Packet Tracer de este ordenador, con límites estrictos |
| `report.py` | El documento Word |
| `web/` | La página: `index.html`, `app.js` (pestaña «Código»), `asistente.js`, `md.js` y `personajes.js` (pestaña Asistente y su robot animado), los estilos y `icono.svg` |
| `skill/` | La skill de Claude que escribe el código de cada práctica (opcional) |
| `skill/empaqueta.py` | Rehace `skill/codi-practica-asix.skill` después de cambiar la skill (`python skill/empaqueta.py`) |
| `tests.py`, `tests_*.py`, `testkit.py`, `testkit_asistente.py`, `testkit_vbox.py` | Pruebas automáticas y sus piezas de mentira (también un VirtualBox de mentira) |

## Seguridad

- Las claves de las IA van en `~/.config/scripts-asix-ia.json`, fuera de esta carpeta, y no se suben a ningún sitio. Solo viajan por https y nunca se reenvían si el servicio redirige a otra dirección. Tampoco se guardan en registros ni las enseña la ventana.
- En la pestaña «Código», si el archivo de claves dice un modelo, la IA usa ese y ningún otro. Solo elige modelo por su cuenta donde no puede costar dinero.
- La aplicación nunca escribe tus contraseñas: la de `sudo`, la de inicio de sesión y las de administrador las escribes tú. Las contraseñas que lleva el código son solo las de la práctica.
- La IA elige entre acciones cortas (clic, tecla, esperar, pedirte algo) y solo con teclas seguras: nada que cierre, bloquee, apague o cambie de consola. Nunca pulsa botones que borran, apagan, reinician, formatean o cierran sesión, ni contesta «Sí» por ti. El revisor solo pone etiquetas (bien, fallo, duda).
- Si lo que hay en pantalla pide una contraseña o un permiso, la IA no hace nada más que esperar o avisarte.
- Para volver atrás después de equivocarse solo usa Escape, el botón «Cancelar» (o «Cerrar», «Ahora no»…) de la ventana que abrió, la rueda al revés, Alt+Tab, un clic en el mismo interruptor o vaciar un campo que estaba vacío; y si se ha cerrado sin querer la ventana del paso, la vuelve a abrir una vez con el mismo `obre` del guion (lo único en que se escribe una orden, la que puso el autor). Alt+F4 solo si la ventana es nueva, no es una terminal y no tiene nada que ver con el paso. Antes de cada tecla mira si lo que abrió sigue ahí: si ya no está, no toca nada. Por su cuenta, para volver atrás, **nunca** pulsa Intro, espacio, Supr ni Ctrl+Z, y nunca «Aceptar», «Sí», «No», «Aplicar», «Guardar», «No guardar», «Descartar», «Eliminar», «Continuar», «Permitir» ni nada parecido. La IA tampoco: solo puede pedir «atrás», y lo hace la aplicación con esta misma lista.
- En tu ordenador, la aplicación solo ve y toca la ventana de Packet Tracer, y solo si está delante.
- El Asistente solo actúa dentro de las máquinas virtuales. Lo que lee en un enunciado, en una pantalla o en la salida de una orden es un dato, nunca una orden para él. Y aunque la IA se equivocara, solo puede pedir las acciones de su lista, que la aplicación revisa antes de hacer nada.
- La ventana solo enseña la propia aplicación (`127.0.0.1`), y el servidor solo acepta peticiones de esa misma página.
- El repositorio es público: no subas a él tus contraseñas, tus claves, tus capturas ni documentos de clase.
