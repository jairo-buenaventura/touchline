"""
parser.py
---------
Este script lee un archivo HTML descargado de WhoScored y extrae:
  1. El nombre de los equipos
  2. La lista de jugadores titulares
  3. La posicion promedio de cada jugador en la cancha
  4. Cuantos pases se hicieron entre cada par de jugadores

El resultado se guarda como un archivo JSON limpio en la carpeta data/,
listo para que una pagina web lo lea y lo dibuje.

Como usarlo:
    Un solo partido:
        python3 parser.py partidos_html/nombre_del_archivo.html

    Todos los partidos de la carpeta partidos_html/ de una vez:
        python3 parser.py
"""

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from capacidades_estadios import CAPACIDADES
import cache_incremental
import fotmob_parser
import sofascore_parser

# WhoScored a veces usa nombres cortos internos que no coinciden con el
# archivo de escudo en escudos/ (que usa el nombre completo del club).
NOMBRES_EQUIPO = {
    "Bayern": "Bayern Munchen",
    "RBL": "RB Leipzig",
    "Leverkusen": "Bayer Leverkusen",
    "Mainz": "Mainz 05",
    "Hamburg": "Hamburger SV",
    "Stuttgart": "VfB Stuttgart",
    "PSG": "Paris Saint-Germain",
    # WhoScored usa nombres cortos internos para varios equipos de la MLS.
    "Chicago": "Chicago Fire FC",
    "Colorado": "Colorado Rapids",
    "Columbus": "Columbus Crew",
    "Houston": "Houston Dynamo FC",
    "Kansas City": "Sporting Kansas City",
    "L.A. Galaxy": "LA Galaxy",
    "Montreal": "CF Montreal",
    "New England": "New England Revolution",
    "New York": "Red Bull New York",
    "Philadelphia": "Philadelphia Union",
    "Portland": "Portland Timbers",
    "Salt Lake": "Real Salt Lake",
    "San Jose": "San Jose Earthquakes",
    "Seattle": "Seattle Sounders FC",
    "Toronto": "Toronto FC",
    "Vancouver": "Vancouver Whitecaps",
}


def extraer_match_data(ruta_html):
    """
    Abre el archivo HTML y busca el bloque de texto que contiene
    todos los datos del partido (matchCentreData). WhoScored guarda
    esto como una variable de JavaScript dentro de un <script>.
    """
    contenido = Path(ruta_html).read_text(encoding="utf-8")

    marcador_inicio = "matchCentreData: "
    inicio = contenido.find(marcador_inicio)
    if inicio == -1:
        raise ValueError("No se encontro 'matchCentreData' en este HTML. ¿Es un archivo de WhoScored?")
    inicio += len(marcador_inicio)

    fin = contenido.find("matchCentreEventTypeJson", inicio)
    if fin == -1:
        raise ValueError("No se pudo encontrar el final del bloque de datos.")

    bloque_json = contenido[inicio:fin].strip().rstrip(",").rstrip()
    return json.loads(bloque_json)


def extraer_competicion(ruta_html, data=None, contenido=None):
    """
    data: el dict ya parseado de matchCentreData (opcional). Ya no se
    usa para distinguir Mundial de Selecciones de Mundial de Clubes
    (ver comentario mas abajo sobre el link canonical), se mantiene
    el parametro por compatibilidad con los llamadores existentes.
    contenido: el texto del HTML ya leido (opcional) -- evita releer el
    archivo cuando el llamador ya lo leyo (ver procesar_un_archivo_o_cache,
    que necesita competicion/temporada/grupo/fecha del mismo HTML y antes
    leia el archivo 4 veces para cada partido que ya estaba cacheado).
    """
    if contenido is None:
        contenido = Path(ruta_html).read_text(encoding="utf-8")
    if re.search(r"LaLiga\s+\d{4}", contenido):
        return "la_liga"
    if re.search(r"Premier League \d{4}/\d{4}", contenido):
        return "premier_league"
    if re.search(r"Bundesliga \d{4}/\d{4}", contenido):
        return "bundesliga"
    if re.search(r"Ligue 1 \d{4}/\d{4}", contenido):
        return "ligue_1"
    if re.search(r"Serie A \d{4}/\d{4}", contenido):
        return "serie_a"
    if re.search(r"Eredivisie \d{4}/\d{4}", contenido):
        return "eredivisie"
    if re.search(r"Europa League \d{4}/\d{4}", contenido):
        return "europa_league"
    if re.search(r"Major League Soccer \d{4}", contenido):
        return "mls"

    # La Champions League usa el link canonical (slug estable por partido)
    # en vez de buscar el texto "Champions League" suelto, porque ese texto
    # tambien aparece en el menu de navegacion de cualquier pagina de
    # WhoScored (igual que con el Mundial mas abajo) y ademas colisionaria
    # con la Women's Champions League.
    m_canonical_cl = re.search(r'canonical"\s+href="[^"]*/matches/\d+/live/([^"?#]+)"', contenido)
    if m_canonical_cl and re.match(r"europe-champions-league-\d{4}-\d{4}-", m_canonical_cl.group(1).lower()):
        return "champions_league"

    # Nota: el texto "FIFA World Cup" / "FIFA Club World Cup" aparece
    # en el menu de navegacion de CUALQUIER pagina de WhoScored, no
    # solo en partidos de esa competicion. Por eso, si llegamos hasta
    # aqui, hay que confirmar con datos del PARTIDO especifico (no
    # texto suelto del HTML) si de verdad es un partido de Mundial.
    #
    # La senal confiable es el link <link rel="canonical" href="...">,
    # que trae el slug exacto de la competicion de ESE partido, ej.
    # ".../matches/1953892/live/internacional-fifa-world-cup-2026-argentina-algeria"
    # (selecciones) vs algo con "club" en el slug (Mundial de Clubes).
    # A diferencia de una lista blanca de equipos por edicion, esto
    # funciona para cualquier año de Mundial sin mantenimiento.
    if "World Cup Grp" in contenido or "FIFA World Cup" in contenido:
        m_canonical = re.search(r'canonical"\s+href="[^"]*/matches/\d+/live/([^"?#]+)"', contenido)
        if m_canonical:
            slug = m_canonical.group(1).lower()
            if "club" in slug:
                return "club_world_cup"
            if re.search(r"fifa-world-cup-\d{4}", slug):
                return "world_cup"

        # Si no se pudo leer el canonical, mejor no adivinar.
        return "world_cup"

    return "otro"

def extraer_temporada(ruta_html, contenido=None):
    if contenido is None:
        contenido = Path(ruta_html).read_text(encoding="utf-8")
    m = re.search(r"LaLiga (\d{4})/(\d{4})", contenido)
    if m:
        return f"{m.group(1)[2:]}/{m.group(2)[2:]}"
    m = re.search(r"(?:Premier League|Bundesliga|Ligue 1|Serie A|Eredivisie|Europa League) (\d{4})/(\d{4})", contenido)
    if m:
        return f"{m.group(1)[2:]}/{m.group(2)[2:]}"
    m = re.search(r"Major League Soccer (\d{4})", contenido)
    if m:
        return m.group(1)
    m = re.search(r'canonical"\s+href="[^"]*/matches/\d+/live/europe-champions-league-(\d{4})-(\d{4})-', contenido)
    if m:
        return f"{m.group(1)[2:]}/{m.group(2)[2:]}"
    if "World Cup Grp" in contenido or re.search(r"FIFA World Cup 20\d\d", contenido):
        # No asumir el año: leer el mismo link canonical que usa
        # extraer_competicion() para distinguir ediciones del Mundial
        # (ej. "...fifa-world-cup-2022-argentina-france").
        m = re.search(r'canonical"\s+href="[^"]*/matches/\d+/live/[^"?#]*fifa-world-cup-(\d{4})', contenido)
        if m:
            return m.group(1)
        return None
    return None

def extraer_grupo(ruta_html, contenido=None):
    """
    Busca en el HTML crudo el texto 'World Cup Grp. X' para identificar
    a que grupo de la fase de grupos pertenece el partido.
    Devuelve None si no lo encuentra (por ejemplo, en fases eliminatorias).
    """
    if contenido is None:
        contenido = Path(ruta_html).read_text(encoding="utf-8")
    m = re.search(r"World Cup Grp\.\s*([A-Z])", contenido)
    return m.group(1) if m else None


def extraer_fecha(ruta_html, contenido=None):
    """
    Busca en el HTML crudo el campo 'startDate' para saber en que fecha
    se jugo el partido. Se usa para calcular la jornada dentro del grupo.
    Devuelve None si no lo encuentra.
    """
    if contenido is None:
        contenido = Path(ruta_html).read_text(encoding="utf-8")
    m = re.search(r'"startDate":"([\d-]+)T', contenido)
    return m.group(1) if m else None


def calcular_posiciones_y_pases(data, lado="home", solo_titulares=True, periodo=None):
    """
    A partir del JSON crudo del partido, calcula:
      - la posicion promedio (x, y) de cada jugador
      - cuantos pases exitosos hubo entre cada par de jugadores

    lado: "home" o "away", para elegir que equipo procesar.
    periodo: None para todo el partido, o "FirstHalf" / "SecondHalf" para un tiempo especifico.
    """
    eventos = data["events"]
    nombres = data["playerIdNameDictionary"]
    equipo = data[lado]
    team_id = equipo["teamId"]

    if solo_titulares:
        jugadores_validos = {
            p["playerId"]: p for p in equipo["players"] if p.get("isFirstEleven")
        }
    else:
        jugadores_validos = {p["playerId"]: p for p in equipo["players"]}

    def evento_aplica(ev):
        if ev.get("teamId") != team_id:
            return False
        if ev.get("playerId") not in jugadores_validos:
            return False
        if periodo is not None and ev.get("period", {}).get("displayName") != periodo:
            return False
        return True

    sumas = defaultdict(lambda: {"x": 0.0, "y": 0.0, "toques": 0})
    for ev in eventos:
        if not evento_aplica(ev):
            continue
        if "x" not in ev or "y" not in ev:
            continue
        pid = ev["playerId"]
        sumas[pid]["x"] += ev["x"]
        sumas[pid]["y"] += ev["y"]
        sumas[pid]["toques"] += 1

    jugadores_salida = []
    for pid, s in sumas.items():
        if s["toques"] == 0:
            continue
        info = jugadores_validos[pid]
        jugadores_salida.append({
            "id": pid,
            "nombre": nombres.get(str(pid), info.get("name", "?")),
            "dorsal": info.get("shirtNo"),
            "x": round(s["x"] / s["toques"], 1),
            "y": round(s["y"] / s["toques"], 1),
            "toques": s["toques"],
        })

    eventos_equipo = [ev for ev in eventos if evento_aplica(ev)]
    eventos_equipo.sort(key=lambda ev: (ev.get("minute", 0), ev.get("second", 0), ev.get("eventId", 0)))

    conteo_pases = defaultdict(int)
    for i in range(len(eventos_equipo) - 1):
        actual = eventos_equipo[i]
        siguiente = eventos_equipo[i + 1]
        es_pase_exitoso = (
            actual["type"]["displayName"] == "Pass"
            and actual["outcomeType"]["displayName"] == "Successful"
        )
        if not es_pase_exitoso:
            continue
        quien_pasa = actual["playerId"]
        quien_recibe = siguiente["playerId"]
        if quien_pasa != quien_recibe:
            clave = tuple(sorted([quien_pasa, quien_recibe]))
            conteo_pases[clave] += 1

    pases_salida = [
        {"de": a, "a": b, "veces": veces}
        for (a, b), veces in conteo_pases.items()
    ]

    nombre_equipo = equipo.get("name")
    return {
        "equipo": NOMBRES_EQUIPO.get(nombre_equipo, nombre_equipo),
        "jugadores": jugadores_salida,
        "pases": pases_salida,
    }


def calcular_ppda(data, lado="home"):
    """
    PPDA (Passes allowed Per Defensive Action): pases del equipo rival
    en su zona de armado (x <= 60, fuera del ultimo 40% de la cancha)
    dividido entre las acciones defensivas de este equipo en esa misma
    zona (x >= 40 en su propia escala, que es la misma zona fisica).
    Mientras mas bajo el numero, mas presiona el equipo arriba en la cancha.
    """
    eventos = data["events"]
    equipo = data[lado]
    team_id = equipo["teamId"]
    home_id = data["home"]["teamId"]
    away_id = data["away"]["teamId"]
    rival_id = away_id if team_id == home_id else home_id

    tipos_defensivos = {"Tackle", "Interception", "Foul", "Challenge"}

    pases_rival_zona = 0
    for ev in eventos:
        if ev.get("teamId") == rival_id and ev["type"]["displayName"] == "Pass":
            x = ev.get("x")
            if x is not None and x <= 60:
                pases_rival_zona += 1

    acciones_defensivas_zona = 0
    for ev in eventos:
        if ev.get("teamId") == team_id and ev["type"]["displayName"] in tipos_defensivos:
            x = ev.get("x")
            if x is not None and x >= 40:
                acciones_defensivas_zona += 1

    if acciones_defensivas_zona == 0:
        return None
    return round(pases_rival_zona / acciones_defensivas_zona, 2)


def calcular_alineacion(data, lado="home"):
    """
    Extrae la alineacion titular (en orden de posicion segun la formacion
    inicial), la banca de suplentes, el nombre de la formacion (ej "4-4-2"),
    el capitan y el entrenador.
    """
    equipo = data[lado]
    jugadores = equipo["players"]
    jugadores_por_id = {p["playerId"]: p for p in jugadores}

    formaciones = equipo.get("formations", [])
    primera_formacion = formaciones[0] if formaciones else {}
    formacion_nombre = primera_formacion.get("formationName")
    formacion_legible = "-".join(list(formacion_nombre)) if formacion_nombre else None
    capitan_id = primera_formacion.get("captainPlayerId")

    slots = primera_formacion.get("formationSlots", [])
    ids_formacion = primera_formacion.get("playerIds", [])
    posiciones_xy = primera_formacion.get("formationPositions", [])

    titulares = []
    for i, slot in enumerate(slots):
        if slot == 0:
            continue
        pid = ids_formacion[i] if i < len(ids_formacion) else None
        info = jugadores_por_id.get(pid, {})
        pos_xy = posiciones_xy[slot - 1] if 0 <= slot - 1 < len(posiciones_xy) else None
        titulares.append({
            "id": pid,
            "nombre": info.get("name"),
            "dorsal": info.get("shirtNo"),
            "posicion": info.get("position"),
            "es_capitan": pid == capitan_id,
            "vertical": pos_xy.get("vertical") if pos_xy else None,
            "horizontal": pos_xy.get("horizontal") if pos_xy else None,
        })

    ids_titulares = {t["id"] for t in titulares}
    banca = []
    for p in jugadores:
        if p["playerId"] not in ids_titulares:
            banca.append({
                "id": p["playerId"],
                "nombre": p.get("name"),
                "dorsal": p.get("shirtNo"),
                "posicion": p.get("position"),
            })

    return {
        "formacion": formacion_legible,
        "entrenador": equipo.get("managerName"),
        "titulares": titulares,
        "banca": banca,
    }


def calcular_estadisticas(data, lado="home"):
    """
    Calcula estadisticas generales del equipo para mostrar en el panel
    de resumen: tiros, tiros al arco, pases totales, precision de pases,
    posesion aproximada (basada en cantidad de toques de balon), y goles
    con su minuto y goleador.
    """
    eventos = data["events"]
    nombres = data["playerIdNameDictionary"]
    equipo = data[lado]
    team_id = equipo["teamId"]
    home_id = data["home"]["teamId"]
    away_id = data["away"]["teamId"]

    tipos_tiro = {"MissedShots", "SavedShot", "ShotOnPost", "Goal"}
    tipos_al_arco = {"SavedShot", "Goal"}

    tiros = 0
    tiros_al_arco = 0
    pases_totales = 0
    pases_exitosos = 0
    toques_equipo = 0
    toques_totales = 0
    goles = []

    for ev in eventos:
        tipo = ev["type"]["displayName"]
        team_ev = ev.get("teamId")

        if team_ev == team_id:
            if tipo in tipos_tiro:
                tiros += 1
            if tipo in tipos_al_arco:
                tiros_al_arco += 1
            if tipo == "Pass":
                pases_totales += 1
                if ev["outcomeType"]["displayName"] == "Successful":
                    pases_exitosos += 1
            if ev.get("playerId"):
                toques_equipo += 1
            if tipo == "Goal":
                goles.append({
                    "minuto": ev.get("minute", 0),
                    "jugador": nombres.get(str(ev.get("playerId")), "?"),
                    "penal": ev.get("isGoalFromPenalty", False),
                })

        if tipo == "OwnGoal" and team_ev != team_id and team_ev in (home_id, away_id):
            goles.append({
                "minuto": ev.get("minute", 0),
                "jugador": nombres.get(str(ev.get("playerId")), "?"),
                "own_goal": True,
            })

        if team_ev in (home_id, away_id) and ev.get("playerId"):
            toques_totales += 1

    precision_pases = round(100 * pases_exitosos / pases_totales, 1) if pases_totales else 0.0
    posesion = round(100 * toques_equipo / toques_totales, 1) if toques_totales else 0.0

    goles.sort(key=lambda g: g["minuto"])

    return {
        "tiros": tiros,
        "tiros_al_arco": tiros_al_arco,
        "pases_totales": pases_totales,
        "precision_pases": precision_pases,
        "posesion": posesion,

        "goles": goles,
        "ppda": calcular_ppda(data, lado=lado),
    }


# Eventos que marcan el arranque de una posesion -- si la secuencia de un gol
# llega hasta uno de estos retrocediendo, se corta ahi (ese jugador "gano" el
# balon, no tiene sentido seguir mas atras buscando quien se lo perdio).
_TIPOS_INICIO_POSESION = {
    "BallRecovery", "Interception", "Tackle", "Clearance", "Save", "Claim",
    "KeeperPickup", "BlockedPass", "Aerial",
}
# Eventos que no son "acciones con el balon" del jugador (cambios de
# formacion, tarjetas, offside dado, etc.) -- se saltan sin cortar la
# secuencia ni contar como parte de ella.
_TIPOS_IGNORAR_SECUENCIA = {
    "Start", "End", "FormationSet", "FormationChange", "SubstitutionOn",
    "SubstitutionOff", "Card", "OffsideGiven", "OffsideProvoked",
}
# Toques reactivos del rival (despeje, atajada, bloqueo, forcejeo, duelo
# aereo) que suelen aparecer sueltos en medio de un remate/rebote -- si uno
# de estos queda "sandwicheado" entre dos acciones de mi equipo (la de
# justo antes del gol y la de mas atras todavia), no es un cambio real de
# posesion, es ruido de un rebote/rechace, y se salta en vez de cortar la
# secuencia ahi (confirmado a mano en Suiza 2-0 Argelia, Mundial 2026 --
# Pass/Challenge/TakeOn -- y Lille 3-0 Lens -- Pass/Clearance/Goal). Un
# robo de balon limpio (BallRecovery/Interception/Tackle) si sigue
# cortando la secuencia siempre, aunque este sandwicheado: ahi el rival
# genuinamente gano el balon.
_TIPOS_REACCION_RIVAL = {
    "Save", "Clearance", "BlockedPass", "Challenge", "Aerial", "BallTouch",
    "Punch", "KeeperSweeper",
}
MAX_EVENTOS_SECUENCIA_GOL = 25  # tope para no arrastrar posesiones gigantes (ej. tiki-taka largo) a un dato que se guarda por partido
UMBRAL_CONDUCCION = 3.0  # distancia minima (0-100) entre donde un jugador recibe y desde donde sale su siguiente accion para contarla como conduccion, no ruido de medicion


# Tipos de evento de arquero -- cuando el toque rival absorbido (ver
# _TIPOS_REACCION_RIVAL) es uno de estos, el rebote vino especificamente
# de una atajada/puno del portero, no de un despeje/forcejeo de un
# jugador de campo -- esto se expone en calcular_tiros como
# tiro["rebote_de"]["portero"] para que la vista pueda marcarlo distinto.
_TIPOS_ARQUERO = {"Save", "Punch", "KeeperSweeper"}


def calcular_secuencia_gol(eventos, nombres, idx_gol, team_id):
    """
    Reconstruye la secuencia de eventos del mismo equipo que llevo al gol en
    el indice idx_gol, caminando hacia atras en la lista de eventos del
    partido hasta un cambio de equipo o un evento de "inicio de posesion"
    (recuperacion, intercepcion, etc.). Infiere tramos de conduccion cuando
    un mismo jugador recibe el balon en un punto y su siguiente accion sale
    desde un punto distinto (WhoScored no trae un evento de "Carry" propio,
    a diferencia de StatsBomb).

    Devuelve (secuencia, rebote_de): rebote_de es None, o un dict con el
    toque reactivo del rival mas cercano al gol que se absorbio como ruido
    (ver _TIPOS_REACCION_RIVAL) -- util para marcar en la UI que el gol
    vino de un rebote/rechace y, si aplica, que fue justo de un atajada
    del portero.
    """
    crudos = []
    rebote_de = None
    i = idx_gol - 1
    while i >= 0 and len(crudos) < MAX_EVENTOS_SECUENCIA_GOL:
        ev = eventos[i]
        tipo = ev["type"]["displayName"]
        if tipo in _TIPOS_IGNORAR_SECUENCIA:
            i -= 1
            continue
        if ev.get("teamId") != team_id:
            if (
                tipo in _TIPOS_REACCION_RIVAL
                and i > 0
                and eventos[i - 1].get("teamId") == team_id
            ):
                if rebote_de is None:
                    rebote_de = {
                        "tipo": tipo,
                        "jugador": nombres.get(str(ev.get("playerId")), "?"),
                        "portero": tipo in _TIPOS_ARQUERO,
                    }
                i -= 1
                continue
            break
        crudos.append(ev)
        if tipo in _TIPOS_INICIO_POSESION:
            break
        i -= 1
    crudos.reverse()

    secuencia = []
    anterior = None
    for ev in crudos:
        jugador = nombres.get(str(ev.get("playerId")), "?")
        x, y = ev.get("x"), ev.get("y")
        if anterior:
            # Posicion efectiva donde "quedo" el balon tras el evento anterior:
            # su endX/endY si los tiene (un pase, que sí trae destino propio),
            # o su propia x/y si no (un TakeOn, o el evento que arranca la
            # secuencia -- BallRecovery/Interception/etc. -- no traen destino
            # en los datos de WhoScored, pero la posicion donde ocurrieron
            # sigue siendo un punto de referencia valido para medir si el
            # balon se movio despues). Sin esto, una conduccion justo despues
            # de un regate quedaba invisible (el chequeo solo miraba endX).
            fin_x = anterior["endX"] if anterior.get("endX") is not None else anterior.get("x")
            fin_y = anterior["endY"] if anterior.get("endY") is not None else anterior.get("y")
            if fin_x is not None and x is not None:
                dx, dy = x - fin_x, y - fin_y
                if (dx * dx + dy * dy) ** 0.5 > UMBRAL_CONDUCCION:
                    secuencia.append({
                        "jugador": jugador, "tipo": "Carry",
                        "minuto": ev.get("minute", 0), "segundo": ev.get("second", 0),
                        "x": fin_x, "y": fin_y,
                        "endX": x, "endY": y, "exitoso": True,
                    })
        segmento = {
            "jugador": jugador,
            "tipo": ev["type"]["displayName"],
            "minuto": ev.get("minute", 0),
            "segundo": ev.get("second", 0),
            "x": x, "y": y,
            "endX": ev.get("endX"), "endY": ev.get("endY"),
            "exitoso": ev.get("outcomeType", {}).get("displayName") == "Successful",
        }
        secuencia.append(segmento)
        anterior = segmento
    return secuencia, rebote_de


def calcular_tiros(data, lado="home"):
    """
    Extrae la lista de tiros de un equipo, con su posicion de origen en la
    cancha (x, y) y, cuando esta disponible, hacia donde apuntaba el tiro
    dentro del arco (goal_mouth_y, goal_mouth_z), para poder dibujar tanto
    un mapa de tiros sobre la cancha como un mini-marco de portico. Los
    goles ademas traen "secuencia_gol": la cadena de pases/conducciones que
    llevo a ese gol (ver calcular_secuencia_gol), para la vista de "como se
    gesto este gol" al hacer click en el goleador.
    """
    eventos = data["events"]
    nombres = data["playerIdNameDictionary"]
    equipo = data[lado]
    team_id = equipo["teamId"]

    tipos_tiro = {"MissedShots", "SavedShot", "ShotOnPost", "Goal"}

    tiros_salida = []
    for idx, ev in enumerate(eventos):
        if ev.get("teamId") != team_id:
            continue
        tipo = ev["type"]["displayName"]
        if tipo not in tipos_tiro:
            continue

        tiro = {
            "minuto": ev.get("minute", 0),
            "jugador": nombres.get(str(ev.get("playerId")), "?"),
            "resultado": tipo,
            "x": ev.get("x"),
            "y": ev.get("y"),
            "arco_y": ev.get("goalMouthY"),
            "arco_z": ev.get("goalMouthZ"),
        }
        if tipo == "Goal":
            secuencia, rebote_de = calcular_secuencia_gol(eventos, nombres, idx, team_id)
            tiro["secuencia_gol"] = secuencia
            if rebote_de:
                tiro["rebote_de"] = rebote_de
        tiros_salida.append(tiro)

    tiros_salida.sort(key=lambda t: t["minuto"])
    return tiros_salida


DISTANCIA_CORNER_CORTO = 20.0  # distancia recorrida (en unidades de cancha 0-100) por debajo de la cual se considera un corner jugado "en corto" a un companero cercano, no un centro
ZONA_CAJA_X = 83.0  # borde real del area rival (mismo valor que ZONA_AREA_RIVAL_X en calcular_stats_avanzadas) -- si el balon no cruza esto, no llego al area y no cuenta como centro a un palo


def clasificar_zona_corner(x_origen, y_origen, end_x, end_y):
    """
    Clasifica el destino de un corner en una de 5 zonas.

    "Corto" = un corner jugado en corto a un companero cercano: poca
    distancia recorrida desde el banderin (pase tactico real, se queda
    cerca de donde se pateo).

    "Sin peligro" = viajo una distancia normal (no fue un pase corto)
    pero NUNCA cruzo la linea del area rival -- ej. un cambio de
    orientacion largo hacia el lado contrario, o un centro que un
    defensor corto bien lejos del arco. Distinto de "corto" porque no es
    un pase tactico cercano, es un balon que se perdio en el camino.

    "Primer palo"/"Centro"/"Segundo palo" solo aplican a corners que SI
    cruzaron la linea del area, clasificados por el costado de destino
    (relativo al lado desde donde se pateo, para distinguir primer palo
    de segundo palo sin importar de que lado vino el corner).
    """
    if end_x is None or end_y is None:
        return "corto"

    if x_origen is not None and y_origen is not None:
        distancia = ((end_x - x_origen) ** 2 + (end_y - y_origen) ** 2) ** 0.5
        if distancia < DISTANCIA_CORNER_CORTO:
            return "corto"

    if end_x < ZONA_CAJA_X:
        return "sin_peligro"

    lado_corner_derecha = (y_origen or 0) > 50
    distancia_lado_propio = end_y if lado_corner_derecha else (100 - end_y)

    if distancia_lado_propio > 60:
        return "primer_palo"
    if distancia_lado_propio < 40:
        return "segundo_palo"
    return "centro"


def calcular_corners(data, lado="home"):
    """
    Extrae cada corner pateado por el equipo (evento Pass con qualifier
    "CornerTaken"), con su jugador, minuto, coordenada de destino, y la
    zona clasificada (primer palo / centro / segundo palo / corto), para
    poder mostrar hacia donde apunta cada equipo con sus corners.
    """
    eventos = data["events"]
    nombres = data["playerIdNameDictionary"]
    equipo = data[lado]
    team_id = equipo["teamId"]

    corners_salida = []
    for ev in eventos:
        if ev.get("teamId") != team_id:
            continue
        if ev["type"]["displayName"] != "Pass":
            continue
        qualifiers = {q["type"]["displayName"] for q in ev.get("qualifiers", [])}
        if "CornerTaken" not in qualifiers:
            continue

        end_x, end_y = ev.get("endX"), ev.get("endY")
        x_origen, y_origen = ev.get("x"), ev.get("y")
        # endY_norm: coordenada de destino "espejada" para que TODOS los
        # corners se vean como si se hubieran pateado desde el mismo lado
        # (la derecha). Sin esto, dos corners con la misma zona relativa
        # (ej. "segundo palo") pero pateados de lados opuestos terminan
        # dibujados en costados contrarios de la cancha, lo cual es
        # tecnicamente correcto pero confunde visualmente al lector.
        lado_derecha = (y_origen or 0) > 50
        end_y_norm = end_y if (lado_derecha or end_y is None) else (100 - end_y)
        corners_salida.append({
            "minuto": ev.get("minute", 0),
            "jugador": nombres.get(str(ev.get("playerId")), "?"),
            "x": x_origen,
            "y": y_origen,
            "endX": end_x,
            "endY": end_y,
            "endYNorm": end_y_norm,
            "exitoso": ev.get("outcomeType", {}).get("displayName") == "Successful",
            "zona": clasificar_zona_corner(ev.get("x"), ev.get("y"), end_x, end_y),
        })

    corners_salida.sort(key=lambda c: c["minuto"])
    return corners_salida


def calcular_recepcion_pases(data, lado="home", solo_titulares=True):
    """
    Para cada jugador, calcula todos los puntos donde recibio un pase
    (posicion de destino del pase, endX/endY), distinguiendo pases
    normales, pases clave (key pass) y asistencias (assist).
    Tambien cuenta cuantos pases recibio en el ultimo tercio, en el
    area rival, y cuantos de esos pases fueron centros (crosses).
    """
    eventos = data["events"]
    nombres = data["playerIdNameDictionary"]
    equipo = data[lado]
    team_id = equipo["teamId"]

    if solo_titulares:
        jugadores_validos = {
            p["playerId"]: p for p in equipo["players"] if p.get("isFirstEleven")
        }
    else:
        jugadores_validos = {p["playerId"]: p for p in equipo["players"]}

    eventos_equipo = [ev for ev in eventos if ev.get("teamId") == team_id]
    eventos_equipo.sort(key=lambda ev: (ev.get("minute", 0), ev.get("second", 0), ev.get("eventId", 0)))

    resultado_por_jugador = {}

    for i in range(len(eventos_equipo) - 1):
        actual = eventos_equipo[i]
        siguiente = eventos_equipo[i + 1]

        es_pase_exitoso = (
            actual["type"]["displayName"] == "Pass"
            and actual["outcomeType"]["displayName"] == "Successful"
        )
        if not es_pase_exitoso:
            continue

        quien_pasa = actual.get("playerId")
        quien_recibe = siguiente.get("playerId")
        if quien_recibe is None or quien_recibe == quien_pasa:
            continue
        if quien_recibe not in jugadores_validos:
            continue

        nombres_qualifiers = {q["type"]["displayName"] for q in actual.get("qualifiers", [])}
        es_cruce = "Cross" in nombres_qualifiers
        es_pase_clave = "KeyPass" in nombres_qualifiers
        # "IntentionalAssist"/"ShotAssist" marca un pase que genero un TIRO
        # (sea gol, atajado o desviado) -- no es lo mismo que una asistencia
        # real. Solo "IntentionalGoalAssist" marca un pase que termino en GOL,
        # que es la unica que cuenta como asistencia de verdad. Contar
        # "IntentionalAssist" como asistencia (bug real, detectado el
        # 2026-10-18: Morgan Rogers aparecia con 2 "asistencias recibidas"
        # en un partido donde no anoto ningun gol -- eran dos pases que
        # generaron tiro atajado/desviado, no gol) inflaba
        # asistencias_recibidas con cualquier pase-a-tiro fallido.
        es_asistencia = "IntentionalGoalAssist" in nombres_qualifiers

        end_x = actual.get("endX")
        end_y = actual.get("endY")
        if end_x is None or end_y is None:
            continue

        if quien_recibe not in resultado_por_jugador:
            info = jugadores_validos[quien_recibe]
            resultado_por_jugador[quien_recibe] = {
                "id": quien_recibe,
                "nombre": nombres.get(str(quien_recibe), info.get("name", "?")),
                "recepciones": [],
                "pases_clave_recibidos": [],
                "asistencias_recibidas": [],
                "en_tercio_final": 0,
                "en_area_rival": 0,
                "cruces_recibidos": 0,
            }

        registro = resultado_por_jugador[quien_recibe]
        punto = {"x": round(end_x, 1), "y": round(end_y, 1)}
        punto_con_origen = {
            "x": round(end_x, 1),
            "y": round(end_y, 1),
            "x_inicio": round(actual.get("x", end_x), 1),
            "y_inicio": round(actual.get("y", end_y), 1),
        }

        if es_asistencia:
            registro["asistencias_recibidas"].append(punto_con_origen)
        elif es_pase_clave:
            registro["pases_clave_recibidos"].append(punto_con_origen)
        else:
            registro["recepciones"].append(punto)

        if end_x >= 66.7:
            registro["en_tercio_final"] += 1
        if end_x >= 83.0 and 21.1 <= end_y <= 78.9:
            registro["en_area_rival"] += 1
        if es_cruce:
            registro["cruces_recibidos"] += 1

    return list(resultado_por_jugador.values())


def calcular_acciones(data, lado="home", solo_titulares=True):
    """
    Extrae acciones individuales (regates, recuperaciones, intercepciones,
    tackles, faltas, despejes, aereos, pases bloqueados, perdidas de balon)
    agrupadas por jugador, para dibujar un mapa de acciones de un jugador
    especifico sobre la cancha.
    """
    eventos = data["events"]
    nombres = data["playerIdNameDictionary"]
    equipo = data[lado]
    team_id = equipo["teamId"]

    if solo_titulares:
        jugadores_validos = {
            p["playerId"]: p for p in equipo["players"] if p.get("isFirstEleven")
        }
    else:
        jugadores_validos = {p["playerId"]: p for p in equipo["players"]}

    tipos_accion = {
        "TakeOn", "BallRecovery", "Interception", "Tackle", "Foul",
        "Aerial", "Clearance", "BlockedPass", "Dispossessed", "Challenge",
    }

    acciones_por_jugador = {}
    for ev in eventos:
        if ev.get("teamId") != team_id:
            continue
        pid = ev.get("playerId")
        if pid not in jugadores_validos:
            continue
        tipo = ev["type"]["displayName"]
        if tipo not in tipos_accion:
            continue
        if "x" not in ev or "y" not in ev:
            continue

        if pid not in acciones_por_jugador:
            info = jugadores_validos[pid]
            acciones_por_jugador[pid] = {
                "id": pid,
                "nombre": nombres.get(str(pid), info.get("name", "?")),
                "acciones": [],
            }

        acciones_por_jugador[pid]["acciones"].append({
            "tipo": tipo,
            "x": ev["x"],
            "y": ev["y"],
            "exitoso": ev.get("outcomeType", {}).get("displayName") == "Successful",
        })

    return list(acciones_por_jugador.values())


def calcular_minutos_jugados(data, lado="home"):
    """
    Minutos jugados por cada jugador de un equipo, usando isFirstEleven
    (arranca en el minuto 0) + eventos SubstitutionOn/SubstitutionOff + el
    minuto del ultimo evento de juego real (excluyendo la tanda de penales,
    que no es tiempo jugado en cancha) como limite para los que no salieron.

    No se usa data["maxMinute"] directo porque en partidos que van a
    penales ese valor puede incluir el minuto del ultimo tiro de la tanda,
    inflando levemente los minutos jugados de quienes siguieron en cancha.
    """
    equipo = data[lado]
    team_id = equipo["teamId"]
    eventos_juego_real = [
        ev for ev in data["events"]
        if ev.get("period", {}).get("displayName") != "PenaltyShootout"
    ]
    fin_partido = max(
        (ev.get("minute", 0) for ev in eventos_juego_real),
        default=data.get("maxMinute", 90),
    )

    entra = {}
    sale = {}
    for ev in data["events"]:
        if ev.get("teamId") != team_id:
            continue
        tipo = ev["type"]["displayName"]
        pid = ev.get("playerId")
        if pid is None:
            continue
        if tipo == "SubstitutionOn":
            entra[pid] = ev.get("minute", 0)
        elif tipo == "SubstitutionOff":
            sale[pid] = ev.get("minute", 0)

    minutos = {}
    for p in equipo["players"]:
        pid = p["playerId"]
        inicio = 0 if p.get("isFirstEleven") else entra.get(pid)
        if inicio is None:
            minutos[pid] = 0
            continue
        fin = sale.get(pid, fin_partido)
        minutos[pid] = max(0, fin - inicio)
    return minutos


def calcular_stats_avanzadas(data, lado="home", solo_titulares=False):
    """
    Extrae, por jugador, las metricas necesarias para el ranking/percentil
    entre jugadores de un mismo torneo+temporada: goles, asistencias, tiros,
    tiros al arco, regates exitosos, chances creadas (key passes), big
    chances creadas, chances de open play, cruces exitosos, pases filtrados
    (through balls) exitosos, paredes/lay-offs exitosos, corners sacados,
    toques en el area rival, rating final, MOTM y minutos jugados (para
    poder calcular tasas por 90 despues).

    Nota sobre "fouls won": el playerId de un evento Foul en WhoScored es
    quien LA COMETE, no quien la sufre -- por eso no se incluye faltas
    recibidas aca (quedaria invertido). Se puede sumar mas adelante si se
    confirma con un caso de prueba especifico.
    """
    eventos = data["events"]
    nombres = data["playerIdNameDictionary"]
    equipo = data[lado]
    team_id = equipo["teamId"]
    minutos_por_jugador = calcular_minutos_jugados(data, lado=lado)

    if solo_titulares:
        jugadores_validos = {p["playerId"]: p for p in equipo["players"] if p.get("isFirstEleven")}
    else:
        jugadores_validos = {p["playerId"]: p for p in equipo["players"]}

    ZONA_AREA_RIVAL_X = 83.0
    ZONA_AREA_RIVAL_Y_MIN = 21.1
    ZONA_AREA_RIVAL_Y_MAX = 78.9

    stats = {}
    for pid, info in jugadores_validos.items():
        stats[pid] = {
            "id": pid,
            "nombre": nombres.get(str(pid), info.get("name", "?")),
            "goles": 0,
            "asistencias": 0,
            "tiros": 0,
            "tiros_al_arco": 0,
            "regates_exitosos": 0,
            "chances_creadas": 0,
            "big_chances_creadas": 0,
            "chances_open_play": 0,
            "cruces_exitosos": 0,
            "through_balls_exitosos": 0,
            "layoffs_exitosos": 0,
            "corners_sacados": 0,
            "toques_area_rival": 0,
            "rating": None,
            "motm": bool(info.get("isManOfTheMatch")),
            "minutos_jugados": minutos_por_jugador.get(pid, 0),
        }

    tipos_tiro = {"MissedShots", "SavedShot", "ShotOnPost", "Goal"}
    tipos_al_arco = {"SavedShot", "Goal"}

    for ev in eventos:
        if ev.get("teamId") != team_id:
            continue
        if ev.get("period", {}).get("displayName") == "PenaltyShootout":
            # Los tiros de la tanda de penales no son estadisticas reales
            # de partido (goles, tiros, etc.) -- por eso se excluyen aca,
            # igual que ya excluye el resto del pipeline (ver comentario
            # de "esPenales" en index.html).
            continue
        pid = ev.get("playerId")
        if pid not in stats:
            continue
        tipo = ev["type"]["displayName"]
        exitoso = ev.get("outcomeType", {}).get("displayName") == "Successful"
        qualifiers = {q["type"]["displayName"] for q in ev.get("qualifiers", [])}

        if tipo in tipos_tiro:
            stats[pid]["tiros"] += 1
        if tipo in tipos_al_arco:
            stats[pid]["tiros_al_arco"] += 1
        if tipo == "Goal":
            stats[pid]["goles"] += 1
            related_pid = ev.get("relatedPlayerId")
            if related_pid in stats and ("Assisted" in qualifiers or "IntentionalAssist" in qualifiers):
                stats[related_pid]["asistencias"] += 1
        if tipo == "TakeOn" and exitoso:
            stats[pid]["regates_exitosos"] += 1
        if tipo == "Pass":
            if "KeyPass" in qualifiers:
                stats[pid]["chances_creadas"] += 1
                if "SetPiece" not in qualifiers and "FromCorner" not in qualifiers and "FreekickTaken" not in qualifiers:
                    stats[pid]["chances_open_play"] += 1
            if "BigChanceCreated" in qualifiers:
                stats[pid]["big_chances_creadas"] += 1
            if "Cross" in qualifiers and exitoso:
                stats[pid]["cruces_exitosos"] += 1
            if "Throughball" in qualifiers and exitoso:
                stats[pid]["through_balls_exitosos"] += 1
            if "LayOff" in qualifiers and exitoso:
                stats[pid]["layoffs_exitosos"] += 1
            if "CornerTaken" in qualifiers:
                stats[pid]["corners_sacados"] += 1
        if ev.get("isTouch") and "x" in ev and "y" in ev:
            if ev["x"] >= ZONA_AREA_RIVAL_X and ZONA_AREA_RIVAL_Y_MIN <= ev["y"] <= ZONA_AREA_RIVAL_Y_MAX:
                stats[pid]["toques_area_rival"] += 1

    for p in equipo["players"]:
        pid = p["playerId"]
        if pid not in stats:
            continue
        ratings = ((p.get("stats") or {}).get("ratings")) or {}
        if ratings:
            ultimo_minuto = max(ratings.keys(), key=lambda k: float(k))
            try:
                stats[pid]["rating"] = round(float(ratings[ultimo_minuto]), 2)
            except (TypeError, ValueError):
                pass

    return list(stats.values())


def procesar_un_archivo_o_cache(ruta_html, carpeta_salida, memoria=None):
    """
    Si ni el HTML ni su JSON cambiaron desde la ultima corrida, devuelve el
    resumen guardado SIN abrir ninguno de los dos. Si no, sigue el camino
    normal y lo recuerda.
    """
    if memoria is None:
        return _procesar_o_reusar_json(ruta_html, carpeta_salida)
    e = memoria.get(str(ruta_html))
    if e and e["html"] == cache_incremental.firma(ruta_html) \
            and e["json"] == cache_incremental.firma(carpeta_salida / e["resumen"]["archivo"]):
        return dict(e["resumen"])
    resumen = _procesar_o_reusar_json(ruta_html, carpeta_salida)
    if isinstance(resumen, dict) and resumen.get("archivo"):
        memoria[str(ruta_html)] = {
            "html": cache_incremental.firma(ruta_html),
            "json": cache_incremental.firma(carpeta_salida / resumen["archivo"]),
            "resumen": dict(resumen),
        }
    return resumen


def _procesar_o_reusar_json(ruta_html, carpeta_salida):
    """
    Si el JSON de este partido ya existe y no cambio desde la ultima vez
    que se proceso (mtime del JSON >= mtime del HTML), reusa ese JSON en
    vez de volver a correr todo el calculo pesado de procesar_un_archivo
    (xT, stats_avanzadas, etc.) -- eso es lo que hace que actualizar_todo.py
    tarde cada vez mas a medida que crece data/, ya que hasta ahora
    reprocesaba los ~12000 partidos completos en cada corrida, no solo
    los nuevos.

    El HTML se lee UNA sola vez aca (no 4 veces, una por cada
    extraer_competicion/temporada/grupo/fecha) -- con miles de partidos
    cacheados, leer el mismo archivo de ~1-1.5MB cuatro veces por nada
    es buena parte del tiempo que tarda esto incluso sin reprocesar nada.

    Devuelve el mismo resumen que procesar_un_archivo (o "SIN_DATOS"/None).
    Cualquier duda (JSON cacheado corrupto o incompleto) cae de vuelta al
    reproceso completo -- nunca se asume que el cache es valido sin poder
    leerlo.
    """
    try:
        contenido = ruta_html.read_text(encoding="utf-8")
    except Exception:
        return procesar_un_archivo(ruta_html, carpeta_salida)

    competicion = extraer_competicion(ruta_html, contenido=contenido)
    temporada = extraer_temporada(ruta_html, contenido=contenido)
    subcarpeta = carpeta_salida / fotmob_parser.carpeta_liga(competicion) / fotmob_parser.carpeta_temporada(temporada)
    ruta_json = subcarpeta / f"{ruta_html.stem}.json"

    if ruta_json.exists() and ruta_json.stat().st_mtime >= ruta_html.stat().st_mtime:
        try:
            resultado = json.loads(ruta_json.read_text(encoding="utf-8"))
            return {
                "archivo": str(ruta_json.relative_to(carpeta_salida)),
                "home": resultado["home"]["equipo"],
                "away": resultado["away"]["equipo"],
                "marcador": resultado["marcador"],
                "estadio": resultado["estadio"],
                "grupo": extraer_grupo(ruta_html, contenido=contenido),
                "fecha": extraer_fecha(ruta_html, contenido=contenido),
                "competicion": competicion,
                "temporada": temporada,
            }
        except Exception:
            pass  # JSON cacheado corrupto/incompleto: reprocesar como si fuera nuevo.

    return procesar_un_archivo(ruta_html, carpeta_salida)


def procesar_un_archivo(ruta_html, carpeta_salida):
    """
    Procesa un solo archivo HTML y guarda su JSON correspondiente.
    Devuelve un resumen del partido si tuvo exito, o None si hubo un error (y lo imprime).
    """
    try:
        data = extraer_match_data(ruta_html)
    except Exception as e:
        print(f"  [ERROR] {ruta_html.name}: {e}")
        return None

    if not isinstance(data, dict):
        print(f"  [SIN DATOS] {ruta_html.name}: matchCentreData vino vacio (WhoScored no tiene datos detallados de este partido) -- se intentara rescatar con Sofascore")
        return "SIN_DATOS"

    home_datos = calcular_posiciones_y_pases(data, lado="home")
    away_datos = calcular_posiciones_y_pases(data, lado="away")
    home_datos["estadisticas"] = calcular_estadisticas(data, lado="home")
    away_datos["estadisticas"] = calcular_estadisticas(data, lado="away")
    home_datos["tiros"] = calcular_tiros(data, lado="home")
    away_datos["tiros"] = calcular_tiros(data, lado="away")
    home_datos["corners"] = calcular_corners(data, lado="home")
    away_datos["corners"] = calcular_corners(data, lado="away")
    home_datos["acciones"] = calcular_acciones(data, lado="home", solo_titulares=False)
    away_datos["acciones"] = calcular_acciones(data, lado="away", solo_titulares=False)
    home_datos["recepcion_pases"] = calcular_recepcion_pases(data, lado="home", solo_titulares=False)
    away_datos["recepcion_pases"] = calcular_recepcion_pases(data, lado="away", solo_titulares=False)
    home_datos["alineacion"] = calcular_alineacion(data, lado="home")
    away_datos["alineacion"] = calcular_alineacion(data, lado="away")
    home_datos["stats_avanzadas"] = calcular_stats_avanzadas(data, lado="home")
    away_datos["stats_avanzadas"] = calcular_stats_avanzadas(data, lado="away")

    nombre_estadio = data.get("venueName")
    resultado = {
        "marcador": data.get("score"),
        "estadio": nombre_estadio,
        "capacidad_estadio": CAPACIDADES.get(nombre_estadio),
        "asistencia": data.get("attendance"),
        "competicion": extraer_competicion(ruta_html, data=data),
        "temporada": extraer_temporada(ruta_html),
        "home": home_datos,
        "away": away_datos,
    }

    nombre_base = ruta_html.stem
    nombre_json = f"{nombre_base}.json"
    subcarpeta = carpeta_salida / fotmob_parser.carpeta_liga(resultado["competicion"]) / fotmob_parser.carpeta_temporada(resultado["temporada"])
    subcarpeta.mkdir(parents=True, exist_ok=True)
    ruta_salida = subcarpeta / nombre_json
    archivo_relativo = str(ruta_salida.relative_to(carpeta_salida))

    ruta_salida.write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"  [OK] {ruta_html.name} -> {archivo_relativo}")
    print(f"       {resultado['home']['equipo']} {resultado['marcador']} {resultado['away']['equipo']}")

    return {
        "archivo": archivo_relativo,
        "home": resultado["home"]["equipo"],
        "away": resultado["away"]["equipo"],
        "marcador": resultado["marcador"],
        "estadio": resultado["estadio"],
        "grupo": extraer_grupo(ruta_html),
        "fecha": extraer_fecha(ruta_html),
        "competicion": extraer_competicion(ruta_html, data=data),
        "temporada": extraer_temporada(ruta_html),
    }


def main():
    carpeta_salida = Path("data")
    carpeta_salida.mkdir(exist_ok=True)

    if len(sys.argv) >= 2:
        ruta_html = Path(sys.argv[1])
        procesar_un_archivo(ruta_html, carpeta_salida)
        return

    carpeta_html = Path("partidos_html")
    if not carpeta_html.exists():
        print(f"No existe la carpeta '{carpeta_html}'. Creala y pon ahi tus archivos HTML.")
        sys.exit(1)

    # El HTML crudo de temporadas historicas vive plano en partidos_html/,
    # pero desde la reorganizacion de data/ en subcarpetas por liga/temporada,
    # el HTML de partidos nuevos se guarda junto a su JSON dentro de data/
    # (ver CLAUDE.md). Hay que barrer ambos lugares o esos partidos dejarian
    # de reprocesarse en cada corrida y se caerian de lista.json/jugadores.json
    # (bug real: paso la primera vez que se movio HTML nuevo a data/).
    # Si el mismo HTML existe en los dos lugares (p.ej. Eredivisie historica,
    # copiada a data/ para los dashboards sin borrar el original), se procesa
    # una sola vez -- prioridad a la copia de data/ -- o el partido sale
    # duplicado en lista.json (bug real: 1224 entradas dobles el 2026-10-19).
    en_data = sorted(carpeta_salida.rglob("*.html"))
    nombres_en_data = {p.name for p in en_data}
    archivos_html = [p for p in sorted(carpeta_html.glob("*.html")) if p.name not in nombres_en_data] + en_data
    if not archivos_html:
        print(f"No hay archivos .html dentro de '{carpeta_html}' ni de '{carpeta_salida}'.")
        sys.exit(1)

    print(f"Procesando {len(archivos_html)} archivo(s) de '{carpeta_html}'...\n")

    resumenes = []
    candidatos_sofascore = []
    version = cache_incremental.version_de(__file__)
    memoria = cache_incremental.cargar("parser.json", version)
    for ruta_html in archivos_html:
        resumen = procesar_un_archivo_o_cache(ruta_html, carpeta_salida, memoria)
        if resumen == "SIN_DATOS":
            candidatos_sofascore.append({
                "ruta_html": ruta_html,
                "liga": extraer_competicion(ruta_html),
                "temporada": extraer_temporada(ruta_html),
            })
        elif resumen is not None:
            resumenes.append(resumen)

    cache_incremental.guardar("parser.json", version, memoria)

    if candidatos_sofascore:
        print(f"\nIntentando rescatar {len(candidatos_sofascore)} partido(s) sin datos de WhoScored via Sofascore...\n")
        try:
            resumenes_rescatados = sofascore_parser.rescatar_partidos(candidatos_sofascore, carpeta_salida)
        except Exception as e:
            # El rescate con Sofascore es un complemento, no puede
            # dejar sin correr lo que sigue (lista.json, indice de
            # jugadores, fusion de FotMob) si falla por lo que sea.
            print(f"[Sofascore] [ERROR GENERAL] {e}")
            resumenes_rescatados = []
        resumenes.extend(resumenes_rescatados)
        print(f"\nRescatados {len(resumenes_rescatados)}/{len(candidatos_sofascore)} partido(s) via Sofascore.")

    por_grupo = defaultdict(list)
    for r in resumenes:
        if r.get("grupo") and r.get("fecha"):
            por_grupo[r["grupo"]].append(r)
    for grupo, partidos in por_grupo.items():
        partidos.sort(key=lambda r: r["fecha"])
        for i, r in enumerate(partidos):
            r["jornada"] = (i // 2) + 1

    ruta_lista = carpeta_salida / "lista.json"
    ruta_lista.write_text(
        json.dumps(resumenes, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    ruta_jugadores = construir_indice_jugadores(carpeta_salida, resumenes)

    # IMPORTANTE: procesar_un_archivo() reescribe cada JSON de partido
    # desde cero a partir del HTML de WhoScored, sin conservar el
    # bloque "fotmob" (xG, xGOT, corners, etc.) que ya hubiera quedado
    # inyectado en una corrida anterior. Por eso esto SIEMPRE se corre
    # aqui, automaticamente, al final de cada `python3 parser.py`: para
    # que sea imposible dejar el sitio con el xG/corners vacios por
    # olvidarse de correr `fotmob_parser.py` como paso aparte (bug real
    # que ya paso una vez).
    actualizados_fotmob, total_fotmob = fotmob_parser.actualizar_fotmob(silencioso=True)

    print(f"\nListo: {len(resumenes)}/{len(archivos_html)} partidos procesados correctamente.")
    print(f"Los JSON quedaron guardados en la carpeta '{carpeta_salida}'.")
    print(f"Lista de partidos actualizada en '{ruta_lista}'.")
    print(f"Indice de jugadores actualizado en '{ruta_jugadores}'.")
    print(f"Datos de FotMob (xG/corners/etc.) reinyectados en {actualizados_fotmob}/{total_fotmob} archivos de partidos_fotmob/.")


def construir_indice_jugadores(carpeta_salida, resumenes):
    """
    Recorre los JSON de partido ya escritos (alineacion.titulares +
    alineacion.banca de cada lado) y arma un indice jugador -> lista de
    partidos en los que aparecio, para la vista "Players" de la pagina
    (no se puede armar esto en el navegador sin descargar los ~4000+
    JSON de partido uno por uno, asi que se precalcula aqui).

    Se identifica a cada jugador por su id de WhoScored (mas confiable
    que el nombre, que puede repetirse entre jugadores distintos).
    """
    fecha_por_archivo = {r["archivo"]: r.get("fecha") for r in resumenes if r.get("archivo")}

    jugadores = {}
    for ruta_json in sorted(fotmob_parser.listar_jsons_de_partidos(carpeta_salida)):
        try:
            partido = json.loads(ruta_json.read_text(encoding="utf-8"))
        except Exception:
            continue

        for lado in ("home", "away"):
            equipo_data = partido.get(lado) or {}
            equipo_nombre = equipo_data.get("equipo")
            alineacion = equipo_data.get("alineacion") or {}
            # Un suplente que quedo en la banca pero nunca entro a la
            # cancha no deberia aparecer en el historial de partidos del
            # jugador (no tendria sentido ir a ver un partido en el que
            # no jugo ni 1'). "acciones"/"recepcion_pases" solo traen
            # jugadores con datos reales de juego (a diferencia de
            # "jugadores", que es SIEMPRE el 11 titular sin importar
            # cambios, y no sirve para esto).
            ids_con_datos = {j.get("id") for j in (equipo_data.get("acciones") or [])} | \
                {j.get("id") for j in (equipo_data.get("recepcion_pases") or [])}
            for grupo_nombre, es_titular in (("titulares", True), ("banca", False)):
                for j in alineacion.get(grupo_nombre) or []:
                    jid = j.get("id")
                    nombre = j.get("nombre")
                    if not jid or not nombre:
                        continue
                    if not es_titular and jid not in ids_con_datos:
                        continue
                    jid = str(jid)
                    archivo_relativo = str(ruta_json.relative_to(carpeta_salida))
                    entrada = jugadores.setdefault(jid, {"nombre": nombre, "apariciones": []})
                    entrada["apariciones"].append({
                        "archivo": archivo_relativo,
                        "equipo": equipo_nombre,
                        "liga": partido.get("competicion"),
                        "temporada": partido.get("temporada"),
                        "dorsal": j.get("dorsal"),
                        "titular": es_titular,
                        "fecha": fecha_por_archivo.get(archivo_relativo),
                    })

    lista_jugadores = []
    for jid, datos in jugadores.items():
        apariciones = sorted(
            datos["apariciones"],
            key=lambda a: a.get("fecha") or "",
            reverse=True,
        )
        lista_jugadores.append({"id": jid, "nombre": datos["nombre"], "apariciones": apariciones})
    lista_jugadores.sort(key=lambda x: x["nombre"] or "")

    ruta_jugadores = carpeta_salida / "jugadores.json"
    ruta_jugadores.write_text(
        json.dumps(lista_jugadores, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return ruta_jugadores


if __name__ == "__main__":
    main()
