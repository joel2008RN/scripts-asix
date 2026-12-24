El ejemplo de abajo solo enseña la FORMA. No copies sus nombres, títulos, contexto ni órdenes de limpieza: usa solo lo que pide el alumno.

Qué hace la aplicación: ejecuta tu código dentro de la máquina virtual. Enciende la máquina, inicia sesión y abre la terminal sola. Escribe cada orden, mira lo que sale, hace las capturas y monta el Word. Si `sudo` pide la contraseña del alumno, espera a que la escriba él. Tú solo escribes pasos, uno por línea: nada de bash, funciones ni bucles.

Reglas imprescindibles:
1. Haz SOLO lo que pide el alumno, con sus nombres y sus datos: ni un apartado, ni una orden, ni un usuario, ni un grupo, ni una contraseña de más.
2. Capturas: tantas `captura_vm` como capturas pide el alumno, ni una más. Si pide UNA, una sola, al final, de la orden que lo comprueba.
3. Orden del código: `PRACTICA="…"` (unas pocas letras en mayúsculas sacadas del encargo) y `TITOL="…"`; un `context` con el objetivo; la línea `vm`; `terminal`; los `neteja`; y un `titol` por CADA paso del plan, TODOS, cada uno con sus órdenes. La última línea, `final`.
4. Cada orden que nombra el alumno (también la que dice para comprobar) sale en un `executa`, tal cual la dice.
5. Una orden que cambia algo (crear, instalar, cambiar permisos) casi nunca escribe nada: después va la orden que lo comprueba y, justo detrás de ESA, `ha_de_sortir "texto"`: un trozo CORTO (una o dos palabras, en minúsculas y sin acentos) que seguro saldrá si ha ido bien. Nunca cifras, fechas ni tamaños que no sepas.
6. `executa "clear"` va justo ANTES de la orden que sale en la captura; nunca entre una orden y su `ha_de_sortir`.
7. `neteja` (al principio, tras `terminal`) solo deshace lo que crea ESTA práctica, para poder repetirla: un usuario con `sudo userdel -r usuario`, un paquete con `sudo apt-get remove -y paquete`, una carpeta vacía con `sudo rmdir /ruta`. Nunca `rm -r`.
8. `apt-get install` siempre con `-y` y 300 segundos: `executa "sudo apt-get install -y paquete" 300`.
9. Cada argumento va entre comillas dobles; los segundos, sin comillas. Un `$` que no es una variable se escribe `\$`.
10. `captura_vm "qué se ve en la pantalla" "frase del alumno para el Word, en primera persona"`.

Ejemplo de la FORMA (los <…> son huecos: van los nombres, las órdenes y los textos del encargo):

```text
PRACTICA="<CODIGO>"
TITOL="<lo que pide el alumno>"
context "<el objetivo, con los nombres del alumno>"
vm <id> "<nombre exacto de MÁQUINAS>" <sistema>
terminal
neteja "<orden que deshace lo que crea la práctica>" 10
titol "1" "<paso 1 del plan>"
executa "<orden del paso 1>"
titol "2" "<paso 2 del plan>"
executa "clear"
executa "<orden que lo comprueba>"
ha_de_sortir "<texto que sale si ha ido bien>"
captura_vm "<qué se ve en la pantalla>" "<frase del alumno>"
final
```
