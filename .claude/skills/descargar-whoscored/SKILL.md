---
name: descargar-whoscored
description: Descarga el HTML completo (match center) de todos los partidos de una liga/temporada en WhoScored usando el navegador de Playwright MCP, y los guarda en partidos_html/. Usar cuando el usuario pida "descargar partidos de whoscored", "bajar el html de [liga] de whoscored" o similar para cualquier competición/temporada. También cubre el flujo de un solo partido (ver Paso 6): bajar WhoScored + FotMob de un partido puntual y generar de una vez su CSV de eventos y sus 4 PNG de dashboard.
---

SOP para descargar en bloque el HTML de partidos de WhoScored (match center "live") para una liga y temporada dadas, evitando el bloqueo de Cloudflare y sin agotar el contexto de la conversación.

## ⚠️ Regla obligatoria: WhoScored + FotMob, siempre juntos

Ningún partido queda "completo" con solo el HTML de WhoScored. **Todo partido que se descarga tiene que quedar respaldado por las dos fuentes: WhoScored (eventos, posiciones, red de pases) Y FotMob (xG/xGOT, corners, field tilt, big chances)** — sin excepción, y sin que el usuario tenga que pedirlo cada vez.

Esto aplica tanto a descargas de liga/temporada completa (Pasos 1-5) como al flujo de un solo partido (Paso 6). Al terminar cualquier descarga de WhoScored:

1. Bajar el FotMob correspondiente de inmediato, en la misma tarea (no dejarlo para "después" ni asumir que el usuario lo va a pedir aparte) — usar `descargar_fotmob_generico.py` con el `--league-id`/`--ccode3` de la liga (ver Paso 3.1 más abajo para la tabla de IDs ya confirmados) y un `--fixtures` consolidado de los mismos partidos que se acaban de bajar.
2. Si algún partido queda sin match en FotMob (`[SIN MATCH ID]`), probar con un `--alias-json` para el/los equipo(s) cuyo nombre no coincide por substring entre WhoScored y FotMob (ver Paso 3.1) antes de darlo por perdido.
3. Correr **`python3 actualizar_todo.py`** (NO `parser.py` suelto) para procesar todo de
   punta a punta: parser.py -> reinyección de FotMob -> verificación dura de que ningún
   partido quedó sin FotMob -> corners/leaders. Si la verificación falla, el script termina
   con exit code 1 y lista los partidos afectados — no seguir al commit en ese caso.
4. Si por lo que sea FotMob no tiene datos para un partido puntual (no jugado, liga no cubierta, etc.), decirlo explícitamente en el reporte final — no dar la descarga por "terminada" en silencio sin FotMob.

**⚠️ Nunca correr `parser.py` suelto y asumir que ya terminó.** `parser.py` reescribe
cada JSON de partido desde cero SIN el bloque `"fotmob"` (lo elimina en cada corrida) y
depende de un paso SEPARADO (`fotmob_parser.actualizar_fotmob`) para reponerlo. Si algo
corta el proceso entre esos dos pasos — la sesión se reinicia, se mata el proceso, se corre
uno sin el otro a mano — **TODO `data/` queda sin FotMob en silencio**, no solo los
partidos nuevos (bug real, detectado el 2026-10-11: una corrida de `parser.py` se cortó a
mitad de camino por un reinicio de sesión y dejó 8706/9870 partidos — prácticamente la base
de datos entera — sin FotMob, sin que nada lo avisara hasta que alguien lo revisó a mano).
`actualizar_todo.py` existe exactamente para que esto sea un solo paso atómico con
verificación obligatoria al final, en vez de una secuencia de pasos que se puede cortar a
medias.

## Por qué este método

WhoScored está protegido por Cloudflare: peticiones simples con `urllib`/`requests` devuelven la pantalla de bloqueo (ver `revisar_bloqueo_whoscored.py`). Una sesión de navegador real controlada por Playwright (vía el MCP `mcp__playwright__*`) sí pasa el check de Cloudflare sin necesidad de ninguna técnica de evasión: basta con navegar normalmente. Una vez la sesión está "autorizada", incluso peticiones `fetch()` hechas *desde dentro* de esa página (mismo origen, con las cookies ya puestas) devuelven el HTML completo sin bloqueo.

## Paso 1 — Identificar la competición y temporada en WhoScored

1. Navegar (`mcp__playwright__browser_navigate`) a la página de la competición, p.ej. `https://www.whoscored.com/regions/{regionId}/tournaments/{tournamentId}/{slug}`. Si no se conoce la URL exacta, buscar en Google `whoscored <liga>` o navegar desde whoscored.com y usar el buscador.
2. En el snapshot de la página, localizar el link "Fixtures": tiene la forma
   `/regions/{regionId}/tournaments/{tournamentId}/seasons/{seasonId}/stages/{stageId}/fixtures/{slug}`
   — el `{stageId}` es la pieza clave que se necesita para el paso 2.
3. Confirmar con el selector de temporada (combobox en la página) que `{seasonId}`/`{stageId}` corresponden a la temporada pedida (p.ej. "2025/2026").

## Paso 2 — Obtener la lista completa de partidos (IDs) vía el endpoint JSON de datos

WhoScored expone un endpoint interno que devuelve todos los partidos de un mes para un `stageId`:

```
GET /tournaments/{stageId}/data/?d=YYYYMM&isAggregate=false
```

No hace falta pasearse por la calendarización de la UI (mes a mes con clicks) — se puede pedir este endpoint directamente para cada mes de la temporada usando `fetch()` desde dentro de la página ya navegada (mismo origen, cookies incluidas), vía `mcp__playwright__browser_evaluate`:

```js
async () => {
  const months = ['202508','202509','202510','202511','202512','202601','202602','202603','202604','202605']; // ajustar al rango real de la temporada
  const all = {};
  for (const m of months) {
    const res = await fetch(`/tournaments/{stageId}/data/?d=${m}&isAggregate=false`, {headers: {'X-Requested-With':'XMLHttpRequest'}});
    all[m] = await res.json();
  }
  return JSON.stringify(all);
}
```

Guardar el resultado con el parámetro `filename` del evaluate (NUNCA dejar que se devuelva inline — el JSON de una temporada completa pesa cientos de KB y satura el límite de tokens de la respuesta de la tool).

Luego, con un script Python (Bash tool), parsear ese JSON: cada mes tiene `tournaments[0].matches[]`, con `id`, `homeTeamName`, `awayTeamName`, `homeScore`, `awayScore`, `startTime`, `status`, `elapsed`. Deduplicar por `id` (los meses solapan) y ordenar por `startTime`. Verificar que el total de partidos únicos coincide con lo esperado (p.ej. 306 para una liga de 18 equipos a doble vuelta, 380 para 20 equipos). Guardar esta lista consolidada en un JSON en el scratchpad — este archivo es el que consume el paso 3.

**⚠️ Nunca filtrar "partidos jugados" solo con `homeScore is not None`/`awayScore is not None`.** Un partido EN VIVO también tiene `homeScore`/`awayScore` (el marcador parcial del momento), así que ese filtro solo no distingue un partido que ya terminó de uno que va por el minuto 60. Filtrar por `status == 6` (equivalente a `elapsed == "FT"`) para quedarse solo con partidos realmente finalizados. Esto importa sobre todo cuando se descarga "la fecha más reciente" el mismo día en que se está jugando: si se captura un partido en vivo, tanto el HTML de WhoScored como el de FotMob quedan con datos a medias y el marcador que se usa para el nombre del archivo queda MAL (bug real, detectado el 2026-10-10: "Real Madrid 0-0 Villarreal" se descargó a mitad de partido y terminó 1-0; "Napoli 2-0 Frosinone" terminó 3-0; "Chicago Fire 1-1 New York City FC" terminó 2-1 — los tres quedaron con marcador y HTML incompletos hasta que se re-descargaron después de que el partido realmente terminara).

Un `status` que no es ni 6 (FT) ni "en vivo" (3) puede ser un partido abandonado/suspendido (`elapsed: "Abd"`, status 5) — esos sí pueden quedar con pocos eventos (un abandono a los 10-15 minutos, por ejemplo) de forma legítima; no es un bug, pero conviene avisarle al usuario que ese partido específico es un caso especial (no un partido completo) en vez de darlo por sentado en silencio.

Nota: si por algún motivo el endpoint de datos no existe para esa competición, hay un plan B más lento: en la página de "Fixtures" existe un botón `#dayChangeBtn-prev` que retrocede un mes en la vista; se puede hacer click con `document.getElementById('dayChangeBtn-prev').click()` (vía evaluate, para evitar que un pop-up de notificaciones intercepte el click real) y extraer los links de partido visibles con `document.querySelectorAll('a[href*="/matches/"][href*="/live/"]')`, repitiendo hasta cubrir toda la temporada.

## Paso 3 — Descargar el HTML de cada partido

Para cada partido de la lista consolidada, comprobar primero el formato de nombre de archivo ya usado en `partidos_html/` para esa liga (o una liga similar ya descargada, p.ej. Premier League) con:

```bash
ls partidos_html | grep "<Liga>" | head -5
```

El patrón habitual es:

```
{Local} {golesLocal} - {golesVisitante} {Visitante} - {Liga} {temporada con guion bajo}.html
```

p.ej. `Bayern Munich 6 - 0 RB Leipzig - Bundesliga 2025_2026.html`.

Para cada partido, un único `browser_evaluate`:

```js
async () => {
  const res = await fetch('https://www.whoscored.com/matches/<ID>/live');
  return await res.text();
}
```

con `filename` = `partidos_html/<nombre exacto>.html`. Esto escribe el HTML directo a disco sin devolverlo inline (cada página pesa ~1-1.5MB; devolverlo inline rompe el límite de tokens de la tool).

No usar `browser_navigate` para esto — el `fetch()` desde la página ya cargada es más rápido (no carga imágenes/anuncios/scripts) y ya se ha confirmado que devuelve el HTML completo con el bloque `matchCentreData` embebido (los mismos datos que tendría la página renderizada).

### ⚠️ Bug conocido del MCP: el `filename` de `browser_evaluate` a veces guarda el resultado como JSON-string en vez de texto plano

Detectado el 2026-07-14 (Bundesliga/Ligue 1/Serie A/Eredivisie): en vez de escribir el HTML devuelto por el `fetch()` tal cual, el paquete `@playwright/mcp` (instalado vía `npx -y @playwright/mcp@latest`, o sea sin versión fija — el comportamiento puede cambiar de una sesión a otra sin aviso) guardó el archivo como si hubiera hecho `JSON.stringify(html)`: el archivo entero queda envuelto en comillas, con `\r\n` y `\"` escapados en vez de saltos de línea y comillas reales. `parser.py` truena con `Expecting property name enclosed in double quotes` porque el bloque `matchCentreData` que busca también queda doble-escapado.

Es recuperable sin volver a descargar (el HTML original vive intacto dentro del string JSON) — después de CADA tanda de descargas, antes de pasar a `parser.py`, correr esto:

```python
import glob, json

reparados = 0
for f in glob.glob("partidos_html/*<Liga> <temporada>.html"):
    with open(f, "rb") as fh:
        primero = fh.read(1)
    if primero != b'"':
        continue  # archivo sano, HTML crudo normal
    with open(f, encoding="utf-8") as fh:
        contenido = fh.read()
    html = json.loads(contenido)  # des-escapa
    assert isinstance(html, str) and "matchCentreData" in html
    with open(f, "w", encoding="utf-8") as fh:
        fh.write(html)
    reparados += 1

print(f"Reparados: {reparados}")
```

Si `reparados` da 0, no hubo bug esta vez. Si da más de 0, quedó arreglado in-place; no hace falta re-descargar nada.

## Paso 3.1 — Descargar FotMob para el mismo lote (obligatorio, ver regla del principio)

Terminado el HTML de WhoScored de un lote, bajar el FotMob correspondiente ANTES de pasar al Paso 4/5 — no es un paso aparte que se pueda dejar para otra sesión. Se hace con `descargar_fotmob_generico.py` (no necesita el navegador Playwright MCP, es un script Python standalone con su propio Playwright headless — se puede correr en paralelo sin pisar la sesión del MCP):

```bash
python3 descargar_fotmob_generico.py --league-id <ID> --season "<YYYY/YYYY o YYYY>" --ccode3 <CCODE> \
  --fixtures <ruta al JSON consolidado del Paso 2, con homeScore/awayScore reales> \
  --liga-label "<Liga>" --temporada-label "<temporada>" \
  [--alias-json <ruta a un JSON de alias si hace falta>]
```

IDs de liga y ccode3 ya confirmados (verificados contra la API real de FotMob, no adivinados):

| Liga | `--league-id` | `--ccode3` |
|---|---|---|
| Premier League | 47 | ENG |
| LaLiga | 87 | ESP |
| Bundesliga | 54 | GER |
| Ligue 1 | 53 | FRA |
| Serie A | 55 | ITA |
| MLS | 130 | USA |

`--temporada-label` normalmente en formato con guion (`2026-2027`) salvo para ligas de un solo año tipo MLS (`2026`, igual que `--season`).

Es idempotente (salta lo que ya está en `partidos_fotmob/`), así que correrlo de nuevo sobre el mismo `--fixtures` no duplica nada — conviene reintentar una vez automáticamente si queda algo pendiente por timeout de red antes de darlo por fallido.

**Alias de equipos ya confirmados** (el nombre de WhoScored no es substring del nombre de FotMob tras normalizar, así que sin alias el partido queda `[SIN MATCH ID]`):

```json
{
  "Deportivo de A Coruna": "Deportivo A Coruna",
  "Bayern Munich": "Bayern Munchen",
  "Borussia M.Gladbach": "Borussia Monchengladbach"
}
```

(separar en un `alias_laliga.json` y un `alias_bundesliga.json`, o uno combinado — da igual, el script solo usa las claves que coincidan con los equipos del `--fixtures` que se le pasó). Si aparece un `[SIN MATCH ID]` nuevo de un equipo no listado acá, el patrón para resolverlo es: abrir `https://www.fotmob.com/leagues/<ID>/fixtures/x?season=<season con barra>` (la API vieja `/api/data/leagues?...` da 401 desde 2026-12) y comparar los nombres de equipo reales de FotMob contra el de WhoScored para armar el alias — y agregarlo a esta tabla para la próxima vez. Ojo con variantes con/sin tilde del mismo nombre (ej. "Deportivo A Coruña" vs "Deportivo A Coruna") — agregar ambas si no es obvio cuál usa FotMob en cada partido.

## Paso 4 — Delegar el volumen a un agente en background

Descargar una temporada completa son 300+ llamadas de tool, una por partido. Para no saturar el contexto de la conversación principal, lanzar un `Agent` (`subagent_type: general-purpose`, `run_in_background: true`) que:

- Reciba en el prompt la ruta al JSON consolidado del paso 2, la convención de nombre exacta, y el snippet de fetch+filename del paso 3.
- Aclarar explícitamente que NO debe usar `browser_navigate` ni devolver el HTML inline, y que debe saltarse archivos que ya existan (para poder resumir si se corta a medias).
- Pida que verifique periódicamente (`matchCentreData` presente, tamaño >500KB) y que reintente una vez si un fetch falla o vuelve corto (posible bloqueo de Cloudflare reaparecido), y que se detenga y reporte si el bloqueo persiste en vez de insistir.
- El agente en background reutiliza la MISMA sesión del navegador Playwright MCP (mismo proceso), así que no hace falta re-autenticar ni volver a pasar Cloudflare.

## Paso 5 — Verificar de forma independiente

Al terminar el agente, NO fiarse solo de su reporte — verificar con bash:

```bash
ls partidos_html | grep -c "<Liga> <temporada>"
find partidos_html -name "*<Liga> <temporada>.html" -size -500k | wc -l   # debe dar 0
grep -L "matchCentreData" partidos_html/*"<Liga> <temporada>.html" | wc -l  # debe dar 0
```

Comparar el conteo final contra el número esperado de partidos de la temporada.

**Esto solo confirma que el string `matchCentreData` está presente — NO que el JSON sea válido ni que el contenido corresponda al partido correcto.** Para una verificación real del contenido, parsear el JSON embebido y confirmar que coincide con lo esperado. El bloque va como `matchCentreData: {...}` pero con las comillas internas escapadas (`\"`), así que hay que des-escapar antes de parsear:

```python
import json, glob

def extract_match_centre_json(content):
    key = 'matchCentreData: {'
    idx = content.find(key)
    if idx == -1:
        return None
    brace_start = idx + len(key) - 1
    depth = 0
    i = brace_start
    while i < len(content):
        c = content[i]
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return content[brace_start:i+1].replace('\\"', '"')
        i += 1
    return None

for f in glob.glob('partidos_html/*<Liga> <temporada>.html'):
    content = open(f, encoding='utf-8', errors='ignore').read()
    raw = extract_match_centre_json(content)
    data = json.loads(raw)  # debe parsear sin error
    assert data.get('home', {}).get('name') and data.get('away', {}).get('name')
    assert len(data.get('events', []) or []) > 50  # partido real trae cientos/miles de eventos
```

Correr esto sobre TODOS los archivos de la liga (no solo una muestra) antes de dar la descarga por completa — es barato (segundos) y es la única forma de confirmar que el contenido es real y utilizable, no solo que el archivo "parece" tener el tamaño correcto.

## Cuidado con competiciones que tienen varios "stages" en la misma temporada

Algunas ligas (p.ej. Eredivisie) dividen la temporada en varios `stageId` distintos dentro del mismo `seasonId`: la liga regular y, además, un stage de playoffs (p.ej. "Eredivisie ECL Playoff"). El link "Show"/"Summary" al que redirige el selector de temporada puede apuntar por defecto al stage de playoffs en vez de al de liga regular.

Antes de asumir el `stageId`, revisar si existe un combobox adicional de "stages" en la página (además de tournaments/seasons) y comprobar sus opciones vía evaluate:

```js
() => Array.from(document.querySelectorAll('select')).map((sel,i)=>({i, id:sel.id, options: Array.from(sel.options).map(o=>({value:o.value,text:o.text,selected:o.selected}))}))
```

Elegir el `stageId` cuyo texto sea el nombre de la liga regular (no "Playoff", "Relegation", "Championship Round", etc.), y verificar con el endpoint de datos que el conteo de partidos coincide con lo esperado (equipos × (equipos-1)) antes de seguir.

## Aprendizajes de la primera ejecución (Bundesliga 25/26)

- El popup de suscripción a notificaciones push (`.webpush-swal2-container`) intercepta clicks reales del mouse; si se necesita clickear algo en la UI, hacerlo vía `element.click()` en JS (evaluate) en vez de `browser_click`, o eliminar el overlay primero con `document.querySelector('.webpush-swal2-container')?.remove()`.
- Los IDs de partido de WhoScored NO son contiguos por competición/temporada de forma fiable en toda la temporada (hay bloques contiguos localmente por reprogramaciones, pero no se puede asumir un rango numérico completo sin gaps para toda la temporada) — por eso el paso 2 (endpoint de datos) es más fiable que adivinar rangos de ID.
- `mcp__playwright__browser_click` requiere el parámetro `target` (no `ref`) con la referencia exacta del snapshot.

## Paso 6 — Partido individual: WhoScored + FotMob + CSV + dashboards, de una sola vez

Cuando lo que se pide es UN partido puntual (no una liga/temporada completa) y además se quiere terminar con el CSV de eventos y las 4 imágenes de dashboard listas — no solo el HTML crudo — el flujo completo es:

### 6.1 — HTML de WhoScored del partido

Igual que el Paso 3, pero para un solo `matchId` (buscarlo navegando a la página del partido en whoscored.com, o vía el endpoint de datos del Paso 2 si ya se tiene el `stageId` de esa competición). Un solo `browser_evaluate` con `fetch('https://www.whoscored.com/matches/<ID>/live')` y `filename` apuntando a la carpeta del partido (NO a `partidos_html/` si es un partido suelto fuera de una liga trackeada, p.ej. Mundial — en ese caso el destino es la carpeta propia del partido, ej. `~/Documents/Mundial/<Ronda>/<NN. Equipo1 vs Equipo2>/`).

### 6.2 — HTML de FotMob del mismo partido

FotMob no tiene el mismo bloqueo de Cloudflare que WhoScored, pero de todas formas conviene usar la sesión de navegador ya autenticada por consistencia. Con la página de FotMob del partido ya navegada (`browser_navigate` a `https://www.fotmob.com/match/<matchId>` o a la URL de "H2H" que se obtiene buscando el partido en fotmob.com), un `browser_evaluate` con:

```js
async () => {
  const res = await fetch(window.location.href);
  return await res.text();
}
```

y `filename` apuntando al HTML de FotMob dentro de la misma carpeta del partido. Esto guarda exactamente el mismo contenido que el usuario venía guardando a mano con Cmd+S: una página con el bloque `<script id="__NEXT_DATA__">` embebido, que es lo único que necesita `fotmob_parser.py` (función `extraer_datos_fotmob`) para sacar xG/xGOT — no hace falta el JSON crudo del Network tab salvo que este fetch falle.

Si el partido todavía no se jugó o FotMob no trae stats (`extraer_datos_fotmob` lanza `ValueError` en ese caso), avisar y no continuar al paso 6.3 hasta que haya HTML post-partido.

### 6.3 — Generar el CSV + los 4 PNG de dashboard

Con ambos HTML ya en la carpeta del partido, usar la función ya existente en el repo (NO reescribir la lógica de dibujo desde cero):

- Módulo: `/Users/jairobuenaventura/Desktop/touchline/mundial_dashboard.py`, función `generar_reporte(whoscored_html, fotmob_html, gw_label, output_dir)`.
- Intérprete: el venv ya preparado con todas las dependencias (mplsoccer, highlight_text, scikit-learn, scipy, seaborn, pandas, numpy, matplotlib) en `/Users/jairobuenaventura/Desktop/touchline/.venv_mundial/bin/python3`. Si no existe, recrearlo con `python3 -m venv .venv_mundial && .venv_mundial/bin/pip install mplsoccer highlight_text scikit-learn scipy seaborn pandas numpy matplotlib`.
- `gw_label`: string descriptivo de la ronda ("Jornada 5", "Dieciseisavos", "Final", etc.) — no tiene que ser un entero.
- `output_dir`: la misma carpeta del partido; ahí se guardan `{Home}_vs_{Away}.csv` y los 4 PNG (`_Dashboard`, `_Player_Dashboard`, `_KPI_Summary`, `_Tactical_Insights`), con `{Home}`/`{Away}` tomados del nombre de equipo tal como viene en el JSON de WhoScored (en inglés).

La función ya resuelve automáticamente, sin pedir nada al usuario:
- **xG/xGOT**: los saca de `fotmob_parser.extraer_datos_fotmob(fotmob_html)`, emparejando cuidadosamente el lado home/away de FotMob (que puede venir en español y en distinto orden) contra el home/away de WhoScored.
- **PLAYER_HOME / PLAYER_AWAY** (jugador destacado para el panel individual): el jugador de campo (no arquero) con la calificación final más alta de WhoScored (`stats.ratings`, último valor por minuto) de cada equipo.
- **Goles de tanda de penales**: si el partido fue a penales (existen eventos con período `PenaltyShootout`), se excluyen del conteo de goles y de todas las visualizaciones de tiros/xT — el marcador que se muestra es el de tiempo reglamentario + prórroga, no el de la tanda.

### 6.4 — Colores del equipo (`TEAM_COLORS` dentro de `mundial_dashboard.py`)

Antes de generar los PNG, confirmar que ambos equipos del partido están en el diccionario `TEAM_COLORS` y que su color de local y de visitante:
1. **No sea blanco (`#FFFFFF`) ni un tono casi blanco** — el fondo del campo en el dashboard es blanco, así que un color de equipo blanco/gris muy claro lo hace ilegible (bug real ya encontrado y corregido para Canadá, Japón, Alemania, Senegal y Ghana).
2. **No choque con el color asignado al rival en ese partido específico** (mismo color o demasiado parecido para ambos lados).

Si el equipo no está en `TEAM_COLORS`, o su color choca/es blanco para este partido, conseguir los colores oficiales (idealmente pidiéndole al usuario una fuente, ej. footylogos.com/es/team-color-codes/<competición>) antes de generar las imágenes — no usar el color de fallback genérico del script (`#F50900`/`#0115F5`) si se puede evitar, porque no representa al equipo real.

### 6.5 — Para varios partidos a la vez

Si son varios partidos (una ronda completa, por ejemplo), delegar el batch (6.1–6.3 repetido por partido) a un `Agent` en background igual que en el Paso 4, para no saturar el contexto de la conversación principal — pasándole en el prompt la lista exacta de carpetas + nombres de HTML esperados, y pidiéndole que reporte por partido el marcador calculado, los jugadores elegidos y el origen del xG (FotMob real vs. algún fallback).
