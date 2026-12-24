# Comprovació abans de lliurar i com corregir amb els avisos

## 1. Valida SEMPRE (cap error, cap avís)
Desa el codi en un fitxer i passa'l pel validador de la skill: `python3 scripts/valida.py codi.txt`. Acaba amb «0 errors, 0 avisos». Si no pots executar-lo, repassa a mà la llista de sota i digues-ho al resum. Un avís que no procedeix (p. ex. una pregunta que de debò no es pot llegir) s'explica al resum; la resta, es corregeix.

El validador només mira la sintaxi: un `text` mal escrit, un `ha_de_sortir` que no surt a la màquina real o un `ressalta` d'un text que no hi serà no els veu. Rellegeix-ho tot.

## 2. Llista abans de lliurar
- Capçalera `PRACTICA` i `TITOL`; acaba amb `final`; un pas per línia; res de bash.
- Un `context` general abans del primer `titol`; `vm id "Nom" "sistema"` de CADA màquina (mateix id i nom sempre).
- Cap `manual` ni `pregunta` evitable (encendre, iniciar sessió, obrir terminal, contrasenyes, IP o nom d'equip). A Packet Tracer, un únic `manual` (la topologia).
- Cap `escriu` darrere d'un `sudo`; la contrasenya de l'ALUMNE no és mai al codi; les de la pràctica, sí (`escriu`).
- Cap dada personal escrita (`$ALUMNE`, `$COGNOM`, `$NOM`, `$INICIALS`, `$USUARI`, `$USUARI_VM`); cap variable del sistema sense escapar (`\$HOME`).
- Cada ordre important porta `ha_de_sortir` (o una segona ordre que comprova l'efecte); cada error buscat, `executa_error`.
- Cada dada que surt a pantalla es llegeix (`llegeix`, `ip_de`), no es pregunta ni s'inventa.
- Cada pas que obre una finestra o canvia la pantalla porta `espera_text` o `ha_de_sortir` amb un text que només surt si ha anat bé (mai un tros de l'ordre acabada d'escriure).
- Textos de finestra exactes, en l'idioma de la màquina, amb alternatives `|` si hi ha dubte; `dins "Títol"` quan hi ha finestres apilades; cap coordenada (`clic`, `mou`…).
- `neteja` de tot el que es crea, al principi; `clear` / `cls` abans de cada captura.
- Segons generosos a les ordres llargues (`apt`, `nmap`); cap ordre que no acabi sola.
- Títols i numeració de l'enunciat; cap títol buit; teoria amb `text`.
- `captura_vm`: primer argument = què es veu (concret), segon = frase d'alumne.
- Cada `text` rellegit en veu alta (cap paraula de més o de menys, cap resultat inventat) i cada `ressalta` sobre un text que de debò surt just abans.
- Cap secret, nom real ni correu dins del codi; el professor, només si l'alumne l'ha dit.

## 3. Errors del validador
| Missatge | Arreglo |
|---|---|
| «cometes sense tancar» / «caràcter … fora de cometes» | Cada argument va entre cometes dobles; una ordre amb cometes dobles a dins, amb `\"` (o cometes simples a dins). |
| «un $ que no és una variable s'ha d'escapar» | `\$HOME`, `awk '{print \$1}'`. |
| «la variable $X no s'ha omplert abans» | Fes `llegeix`/`ip_de` abans, o escapa-la (`\$X`) si és de la màquina. Si és `$NOM1`, `$COGNOM2`…: variable seguida de text, amb claus (`${NOM}1`). |
| «ha_de_sortir/llegeix va després d'una ordre» | Posa abans un `executa` (o una acció). |
| «dins del bloc fitxer només hi pot haver linia» | Tanca amb `fi_fitxer`; dins, només `linia`. |
| «Pas desconegut … Volies dir …?» | Un pas inventat o mal escrit: mira `passos.md`. |
| «porta N arguments» | El nombre d'arguments és el de la firma de `passos.md`. |
| «pc_obre necessita un pc abans» | `pc "Cisco Packet Tracer"` abans. |
| «l'argument … ha de ser un d'aquests» | Un valor de llista (`vm` sistema, `terminal` mode, `retall`…): copia'n un de `passos.md`. |

## 4. Avisos del validador
| Avís | Què fer |
|---|---|
| «Ja no cal: l'aplicació ho fa sola» | Treu el `manual`/`pregunta`: l'app encén, inicia sessió, obre terminals, espera contrasenyes i llegeix IP i noms. |
| «El guió no té cap context» | Afegeix el `context` general. |
| «escriu després de sudo» | Treu l'`escriu` (la contrasenya de sudo és de l'alumne) o fes servir una shell de root / `chpasswd` (`terminal.md`). |
| «ressalta sense cap captura_vm després» | El `ressalta` va ABANS de la seva `captura_vm` i dins del mateix apartat: mou-lo. |
| «captura_vm: el primer argument…» | Posa què es veu, diferent del text del document. |
| «Un editor i tres o més tecleja» | Escriu el fitxer amb `fitxer … linia … fi_fitxer`. |
| «ordre de neteja al principi» | Fes-la amb `neteja`, no amb `executa`. |
| «ressalta sense cap captura_vm després» | Posa el `ressalta` abans de la captura. |

## 5. Avisos de l'informe de l'aplicació (si l'alumne te'ls enganxa)
| L'informe diu | Canvia al codi |
|---|---|
| «… seguía sin terminar después de N s» | Més segons a aquest `executa`. |
| ««X» está dentro del menú «Archivo»» / «Añade al código un clic_text con ese menú» | Posa abans `clic_text "Archivo"` i després el pas. |
| «(En el código pone «X»; en esta máquina se llama «Y».)» | Escriu «Y» (o `"X|Y"`): el text és d'un altre idioma. |
| «Para ir directo, indica cuál» | El text surt diverses vegades: afegeix el número `n` o, millor, `dins "Finestra"`. |
| «Algo tapaba «X»… lo he cerrado con Escape» | Hi havia un avís o un menú: espera'l (`espera_calma`) o tanca'l amb un pas. |
| «He tecleado … y no ha salido en la pantalla: la terminal no está delante» | Posa `terminal` abans (o torna-hi després d'una finestra). |
| «La orden pregunta «…» y el guion no contesta» | Posa l'`escriu` (o l'opció `-y`/`-f`) de la resposta. |
| «Se esperaba el error … y no ha salido» | L'`executa_error` espera un text que no surt: posa el missatge real (els dos idiomes separats per barra vertical) o mira si l'ordre va funcionar de debò. |
| «La IA cree que … no ha salido bien» | Mira el `ha_de_sortir`/`captura_vm` d'aquell punt: el text esperat era dubtós o l'ordre ha fallat de veritat. |
| «La IA dice que ya estaba hecho» | El pas sobra o el text d'espera ja es veia abans: canvia'l pel títol de la finestra nova. |
| «No veo la ventana «X»» (d'un `dins`) | El títol és un altre (o la finestra no s'ha obert): corregeix `dins` o l'`obre`. |
| «Todavía no sé cómo se llama el equipo… ($HOST_VM)» | Obre abans una terminal (`terminal`) a aquella màquina. |
| Es para i pregunta si seguir (han fallat 3 pasos seguits) | Busca el primer pas que falla: normalment un text de finestra inventat o una finestra no oberta. |

## 6. Com corregir
1. Troba la línia a l'informe (número de pas) i el motiu; no canviïs res més.
2. Torna a donar el codi SENCER (un sol bloc), validat, i digues quines línies has tocat.
3. Si no és clar quin text diu la màquina, demana a l'alumne una captura o que et llegeixi el rètol; no el tornis a inventar.
