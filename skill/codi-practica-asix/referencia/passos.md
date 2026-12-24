Firma: `"texto"` es un argumento entre comillas dobles; `[...]` es opcional; `segons` y `n` son números sin comillas.

### El documento

| paso | qué hace |
|---|---|
| `titol "id" "titol"` | Abre un apartado de la práctica, con su número y su título. |
| `text "text"` | Un párrafo que sale en el documento, sin captura. |
| `context "text"` | Una nota para la IA que no sale en el documento (el primero, antes de cualquier título, es el objetivo). No sustituye $VAR: escribe en ella la cifra o el nombre tal cual. |

### Las máquinas

| paso | qué hace |
|---|---|
| `vm id ["nom"] ["sistema"]` | Elige la máquina en la que van las órdenes y capturas a partir de aquí (con el mismo id y nombre cada vez) y, opcionalmente, su sistema. Valores de «sistema»: windows | windows-server | ubuntu | ubuntu-server | kali | debian | metasploitable | linux. |
| `terminal ["mode"]` | Deja una terminal abierta y delante en la máquina actual; si ya la hay, no hace nada. Valores de «mode»: admin | powershell | powershell admin. |
| `xarxa_nat "nom" "adreça"` | Deja creada en VirtualBox una Red NAT con ese nombre y esa dirección. |
| `connecta_xarxa "nom"` | Conecta la máquina actual a una Red NAT. |
| `connecta_pont [targeta]` | Pasa el adaptador de la máquina actual a «Adaptador puente». |
| `sessio "usuari" "contrasenya"` | Inicia sesión gráfica con un usuario creado por la práctica (experimental). Se pueden poner varios seguidos (cada uno deja la sesión anterior desconectada; sin probar) y cerrar con un solo sessio_alumne. |
| `sessio_alumne` | Vuelve a la sesión del alumno y espera a que escriba su contraseña (experimental). Va una sola vez, al final de todas las sesiones de usuarios de la práctica. |

### Las órdenes

| paso | qué hace |
|---|---|
| `executa "ordre" [segons]` | Escribe una orden en la terminal, comprueba que ha quedado bien escrita, la ejecuta y espera a que vuelva el indicador. Los segundos son el MÁXIMO que puede tardar (por defecto 12), no una espera fija. |
| `executa_tot "ordre" "peu" [pàgines]` | Una orden que sale por páginas: captura cada página con ese pie y sale al final. |
| `repeteix_fins "ordre" "text" [segons]` | Repite la orden cada pocos segundos hasta que el texto (A|B, un trozo de texto, no una expresión regular) salga en su salida. |
| `executa_error "ordre" "text" [segons]` | Una orden que TIENE que fallar: tiene que salir alguno de esos textos (A|B, un trozo de texto sin mayúsculas ni acentos, no una expresión regular). |
| `neteja "ordre" [segons]` | Orden de limpieza para poder repetir la práctica: sus errores no cuentan. |
| `fitxer "ruta" ["mode"]` | Empieza un archivo de texto (solo Linux; ruta absoluta o que empiece por ~/, puede llevar una variable ya rellenada): lo que sigue son pasos «linia» hasta «fi_fitxer». Valores de «mode»: afegeix. |
| `linia ["text"]` | Un renglón del archivo (solo entre «fitxer» y «fi_fitxer»); vacío = renglón vacío. |
| `fi_fitxer` | Cierra el archivo y comprueba que dice exactamente lo escrito. |
| `escriu "text"` | Responde a lo que pregunta una orden (confirmaciones y contraseñas de la práctica; nunca la contraseña de sudo ni la del alumno). |
| `tecleja "text"` | Escribe un texto sin pulsar Intro. |
| `tecla "tecla"` | Pulsa una tecla o combinación (ctrl+c, alt+F4, Return…). |
| `llegeix var "tipus" ["a prop de"]` | Guarda en una variable (después se usa como $VAR) un dato leído de la salida de la última orden o de la pantalla. «re:» lleva una expresión con un solo grupo (p. ej. re:UID=(\d+)); el texto ancla sirve cuando hay varios valores. Valores de «tipus»: ip | mac | numero | paraula | linia | re:…. |

### Las ventanas

| paso | qué hace |
|---|---|
| `obre "programa" ["text"]` | Abre un programa por su nombre (en Windows, una orden de Win+R como lusrmgr.msc); si se indica un texto, espera a verlo. Solo no lo abre otra vez si su ventana ya está delante (con su nombre o ese texto en el título y el texto dentro). |
| `obre_admin "programa" ["text"]` | Abre un programa con permisos de administrador (solo Windows). |
| `clic_text "text" [n]` | Clic en un texto de la pantalla (el número dice cuál si sale varias veces). |
| `doble_clic_text "text" [n]` | Doble clic en un texto de la pantalla. |
| `clic_dret_text "text" [n]` | Clic derecho en un texto de la pantalla. |
| `clic_prop "text" "on" [píxels]` | Clic junto a un texto: encima, debajo, a la izquierda o a la derecha. Valores de «on»: sobre | sota | esquerra | dreta. |
| `omple "etiqueta" "text" ["on"] [n]` | Escribe en el campo que hay junto a una etiqueta y comprueba que ha quedado escrito. Valores de «on»: dreta | sota | dins. |
| `marca "etiqueta" [n]` | Deja marcada una casilla, opción o interruptor. |
| `desmarca "etiqueta" [n]` | Deja desmarcada una casilla, opción o interruptor. |
| `tria "etiqueta" "opció"` | Elige una opción en un desplegable. |
| `marca_cella "fila" "columna"` | Marca la casilla de una rejilla (fila y columna). Si la fila es parte de otra («Lectura» dentro de «Lectura y ejecución»), escribe la fila entera que quieres. |
| `desmarca_cella "fila" "columna"` | Desmarca la casilla de una rejilla (fila y columna). |
| `roda "direcció" [n]` | Gira la rueda del ratón hacia abajo o arriba. Valores de «direcció»: avall | amunt. |
| `roda_fins "text" ["direcció"]` | Gira la rueda hasta que el texto se vea. Valores de «direcció»: avall | amunt. |
| `clic_icona "nom" ["zona"]` | Clic en un botón sin texto, por el nombre que le da el sistema (no su forma); la zona es dalt, baix, esquerra, dreta, centre o dos juntas. |
| `doble_clic_icona "nom" ["zona"]` | Doble clic en un icono. |
| `clic_dret_icona "nom" ["zona"]` | Clic derecho en un icono. |
| `clic x y [segons]` | Clic en unas coordenadas (0 a 100, en % de la ventana). |
| `doble_clic x y [segons]` | Doble clic en unas coordenadas (0 a 100). |
| `clic_dret x y [segons]` | Clic derecho en unas coordenadas (0 a 100). |
| `mou x y` | Mueve el ratón a unas coordenadas (0 a 100). |

### Comprobaciones y capturas

| paso | qué hace |
|---|---|
| `espera_text "text" [segons]` | Espera a que un texto se vea en la pantalla. |
| `espera_no_text "text" [segons]` | Espera a que un texto DEJE de verse. |
| `espera_calma [segons]` | Espera a que la pantalla lleve un rato quieta. |
| `ha_de_sortir "text" [segons]` | Justo después de una orden o acción: tiene que verse alguno de esos textos (A|B) en la salida o en la ventana de delante, o el paso falla. Es un trozo de texto, sin mayúsculas ni acentos y no una expresión regular; las cifras y las IP tienen que coincidir exactas. Segundos: 8 por defecto. |
| `ressalta "text"` | Recuadro rojo alrededor de ese texto en la siguiente captura. |
| `captura_vm "què es veu" "text" ["retall"]` | Captura automática de la pantalla; el primer argumento es lo que debe verse (se comprueba) y el segundo es el texto que va al documento. Valores de «retall»: finestra | terminal | tot. |
| `captura "què" "text"` | Captura que prepara la persona (hay que evitarla). |

### Packet Tracer

| paso | qué hace |
|---|---|
| `pc "finestra"` | Las órdenes, clics y capturas siguientes van a una ventana de Packet Tracer. |
| `pc_obre "aparell" "pestanya" ["utilitat"]` | Abre la ventana de un aparato, su pestaña y, en Desktop, la utilidad. |
| `pc_ip "pc" "ip" "màscara" ["porta"]` | Pone la IP de un PC por su Command Prompt y lo comprueba. |

### Otros

| paso | qué hace |
|---|---|
| `manual "text"` | Una acción que hace la persona (hay que evitarla). |
| `pregunta var "text"` | Pide un dato a la persona (solo si no se puede leer). |
| `ip_de var id ["nom"]` | Guarda la IP de una máquina en una variable. |
| `espera segons` | Espera esos segundos sin hacer nada. |
| `final` | Última línea del código, siempre. |

### Condiciones y cabecera

Delante de cualquier paso que actúe (no `titol`, `text`, `context`, `fitxer`, `linia`, `final`), en este orden: `[condición] [dins] paso`.

| prefijo | qué hace |
|---|---|
| `si_falla` | El paso solo se hace si el anterior ha fallado (plan B; no en el primer paso). |
| `si_veu "texto"` | Solo si ese texto se ve ahora en pantalla (ventanas que a veces salen). |
| `si_no_veu "texto"` | Solo si ese texto NO se ve. |
| `si_surt "texto"` | Solo si ese texto sale en la salida de la última orden. |
| `dins "Título"` | El paso busca solo dentro de la ventana con ese título (solo en pasos que buscan en pantalla). |

Cabecera, antes de los pasos: `PRACTICA="ISO-A2.3"` y `TITOL="..."` (obligatorias); `MODUL`, `RA`, `PROFESSOR`, `CURS` (opcionales). Variables de la app: `$ALUMNE`, `$COGNOM`, `$NOM`, `$INICIALS`, `$USUARI`, `$USUARI_VM`, `$HOST_VM`. Las que crean `llegeix`, `pregunta` e `ip_de` se usan como `$VAR`. Un `$` que no es variable se escribe `\$`.

