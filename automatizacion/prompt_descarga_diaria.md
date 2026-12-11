# Tarea diaria automática: descargar la última fecha jugada (WhoScored + FotMob)

Esto corre SIN supervisión humana (tarea programada de macOS, 6am/5pm/11pm hora Bogotá), así que
tenés que completar todo el flujo de punta a punta y dejar un log claro, sin pedirle nada
a nadie.

## Qué hacer

Para cada una de estas 8 ligas, en su temporada en curso, descargar los partidos que ya
terminaron (`status == 6` / `elapsed == "FT"` en el endpoint de datos de WhoScored — ver
`.claude/skills/descargar-whoscored/SKILL.md`, que ya documenta el SOP completo, la regla
obligatoria de WhoScored+FotMob juntos, y por qué nunca hay que confiar solo en que
`homeScore`/`awayScore` no sean null) que todavía no estén en `data/`:

| Liga | WhoScored stageId | FotMob league-id | ccode3 |
|---|---|---|---|
| Premier League | 25544 | 47 | ENG |
| LaLiga | 25662 | 87 | ESP |
| Bundesliga | 25666 | 54 | GER |
| Ligue 1 | 25554 | 53 | FRA |
| Serie A | 25518 | 55 | ITA |
| MLS | 24960 | 130 | USA |
| Eredivisie | 25537 | 57 | NED |
| Champions League | 25800 | 42 | INT |

**Champions League** juega entre semana (martes/miércoles), así que una corrida diaria
cualquiera (6am/5pm/11pm) la agarra igual que a las demás -- no hace falta tratarla distinto
por el calendario. Dos cosas puntuales de esta liga:
- El equipo noruego Bodø/Glimt tiene un alias propio: en WhoScored/nuestros archivos se
  llama "Bodoe-Glimt" (con dash, nunca con la barra "/" original -- rompe el nombre del
  archivo), y en FotMob aparece como "Bodø/Glimt" (con la ó especial) -- usar
  `--alias-json` con `{"Bodoe-Glimt": "Bodø/Glimt"}` si un partido suyo da `[SIN MATCH ID]`.

**`--season` para `descargar_fotmob_generico.py` siempre va con barra (`"2026/2027"`), en
TODAS las ligas de varios años (no solo Champions League) -- confundido antes con
`--temporada-label`, que sí va con guion (`"2026-2027"`) porque es un parámetro distinto
(arma el nombre de archivo, no se manda a FotMob). Si `--season` se pasa con guion, el
script lo detecta y falla con un error claro (`FotMob devolvio la temporada X y se pidio Y`)
en vez de descargar mal en silencio -- confirmado el 2026-12-10 cuando se intentó así en
varias ligas europeas por este mismo malentendido.

(URLs de fixtures / temporada completa: ver el skill, Paso 1 — si alguna de estas ligas ya
pasó a la temporada 2027/2028 o MLS a 2027, hay que re-detectar el `stageId`/season nuevo
siguiendo el Paso 1 del skill en vez de asumir que estos siguen vigentes.)

**MLS playoffs (noviembre-diciembre):** viven en un `stageId` de WhoScored SEPARADO de la
temporada regular -- `26132` para 2026 ("Major League Soccer Playoff" en el selector de
stages de la página, distinto del `24960` de siempre). Si la revisión diaria de MLS con el
stageId regular da "0 faltantes" en noviembre/diciembre, igual hay que chequear el stage de
playoffs aparte (mismo endpoint de datos: `/tournaments/26132/data/?d=YYYYMM&...`) — detectado
el 2026-11-30 porque faltaba toda la postemporada (incluida la serie que eliminó a Inter Miami
vs Columbus Crew) sin que nada lo avisara. El `stageId` de playoffs cambia cada año junto con
la temporada regular (ver el combobox de "stages" en la página de fixtures, Paso 1 del skill,
sección "Cuidado con competiciones que tienen varios stages").
Partidos con marcador idéntico entre temporada regular y playoffs (coincidencia real, ej.
"Portland Timbers 2 - 2 FC Dallas" en 2026: 23 jul regular vs 29 nov playoff) pisan el mismo
nombre de archivo si no se revisa antes de escribir -- confirmar con `git status`/diff si un
archivo de playoff se va a escribir sobre uno que `git status` ya marca como modificado (no
nuevo) antes de seguir, y si choca, usar el sufijo de fecha `(YYYY-MM-DD)` para desambiguar
tanto en WhoScored como en FotMob (para FotMob, `descargar_fotmob_generico.py` no soporta el
sufijo directamente — hay que llamar a mano `buscar_match_id_en_calendario(..., fecha_esperada_iso=...)`
y `descargar_match_details()` del mismo módulo, pasando la fecha exacta para desambiguar, y
guardar el resultado con el nombre sufijado a mano).

Seguí el SOP del skill `descargar-whoscored` al pie de la letra: Paso 1-3 para WhoScored
(con el filtro de `status == 6`), Paso 3.1 para FotMob (con la tabla de `--league-id`/
`--ccode3` de arriba y los alias de equipo ya documentados ahí — `Deportivo de A Coruna`,
`Bayern Munich`, `Borussia M.Gladbach`), Paso 5 para verificar. El HTML de partidos nuevos
va directo a `data/<Liga>/<Temporada>/`, no a `partidos_html/`.

Si algún partido quedó con `status == 5` (`Abd`/abandonado) o cualquier estado raro que no
sea 3 (en vivo, ignorar) ni 6 (FT, descargar), anotalo en el log como caso especial en vez
de tratarlo como un partido normal.

**Pendiente puntual (anotado el 2026-12-03):** faltan 8 partidos del juego 1 de Round One de
playoffs MLS 2026 (stageId `26132`, 21-25 nov): NE-Philadelphia, Dallas-Portland,
Miami-Columbus, Nashville-Cincinnati, Chicago-Charlotte, Vancouver-RSL, St. Louis-LAFC y
San Jose-Houston. La pagina de WhoScored devolvia error del servidor. Reintentalos; si siguen
fallando, anotalo en el log y no inventes datos. Si el nombre de archivo choca con uno de
temporada regular, usa el sufijo de fecha. Si ya estan en `data/`, ignora esta nota.

**FotMob:** `descargar_fotmob_generico.py` se corrigio el 2026-12-03 (la API de calendario
daba 401; ahora lee la pagina publica). Usalo como indica el skill.

## Después de descargar

1. `python3 actualizar_todo.py` (NO corras `parser.py` suelto — este script encadena
   parser.py + reinyección de FotMob + verificación dura de que ningún partido quedó sin
   FotMob + corners/leaders, todo en un solo paso atómico). Si la sesión se corta entre
   `parser.py` y la reinyección de FotMob corriéndolos por separado, TODO `data/` queda sin
   FotMob en silencio (pasó de verdad el 2026-10-11) — por eso este script existe y por eso
   es obligatorio usarlo en vez de los pasos sueltos.
2. Confirmar que `actualizar_todo.py` terminó con exit code 0. Si terminó con código
   distinto de 0 (ya sea por `[ERROR]` de parser.py o por la verificación de FotMob
   fallida), NO sigas al commit — dejá todo tal cual está y escribí el error completo al
   final del log para que se revise a mano.
3. Si no hubo NINGÚN partido nuevo en ninguna liga, no hagas commit vacío — solo dejá
   constancia en el log de que se revisó y no había nada nuevo, y terminá ahí.
4. Si hubo partidos nuevos y todo salió limpio: `git add` solo lo relevante (nunca
   `git add -A` — `data/`, `partidos_fotmob/`, y cualquier script que hayas tenido que tocar),
   commit con mensaje descriptivo (qué ligas, cuántos partidos, terminando con
   `Co-Authored-By: Claude Sonnet 5 <noreply@anthropic.com>`), `git push origin main`.
   **`data/jugadores.json` ya NO se commitea** (está en `.gitignore` desde 2026-11-02, pasó
   los 100MB duros de GitHub y rompía el push) — se sigue regenerando local en cada corrida
   para que `index.html` vía localhost y los scripts de perfiles/Transfermarkt lo sigan
   usando, simplemente ya no viaja a GitHub. No uses `git add -f` para forzarlo.
5. **NO corras `vercel --prod`.** El usuario pidió explícitamente (2026-10-14) dejar de
   desplegar a Vercel en cada corrida -- el deploy se volvió pesado (~97MB subidos por
   corrida, sobre todo por `data/jugadores.json` que se reescribe completo cada vez) y por
   ahora no hace falta: lo que importa es que `data/` y el localhost queden al día, no el
   sitio en producción. El deploy manual se retoma más adelante si el usuario lo pide.
6. Verificar con un `curl` a `http://localhost:8000/data/lista.json` que el total de
   partidos subió respecto a antes de la corrida. Si el local no responde (puerto 8000
   caído), relanzarlo: `cd "$REPO" && python3 -m http.server 8000 > /tmp/touchline_server.log 2>&1 &`
   (también lo cubre el LaunchAgent de `com.touchline.localhost.plist`, pero conviene
   confirmar que esté vivo en vez de asumirlo).

## Log

Escribí un resumen al final (partidos nuevos por liga, errores si los hubo, si se hizo
commit/push/deploy o no, y por qué) — esto se redirige a un archivo de log por quien llama
este prompt, no hace falta que lo guardes vos en otro lado.

## Dashboards (NO los generes vos)

Los dashboards (4 PNG por partido) los genera `descarga_diaria.sh` por su cuenta, con
`automatizacion/generar_dashboards.sh`, DESPUÉS de que termines vos. No hace falta que los
generes, ni que los commitees: `dashboards/` está en `.gitignore` y `.vercelignore`.
