"""
fotmob_parser.py
----------------
Lee los HTML guardados manualmente de FotMob (carpeta partidos_fotmob/)
y agrega sus estadisticas avanzadas (xG, xGOT, etc.) a los JSON de
partidos que ya generamos con parser.py (carpeta data/).

Como usarlo:
    python3 fotmob_parser.py
"""

import json
import re

import cache_incremental
from pathlib import Path


# Mapeo slug de competicion (el que devuelve parser.extraer_competicion) ->
# nombre de carpeta dentro de data/. Vive aca (no en parser.py) para que
# tanto parser.py como sofascore_parser.py lo puedan importar sin import
# circular (parser.py ya importa este modulo).
CARPETA_POR_LIGA = {
    "la_liga": "LaLiga",
    "premier_league": "Premier League",
    "bundesliga": "Bundesliga",
    "ligue_1": "Ligue 1",
    "serie_a": "Serie A",
    "eredivisie": "Eredivisie",
    "mls": "MLS",
    "champions_league": "Champions League",
    "europa_league": "Europa League",
    "world_cup": "FIFA World Cup",
    "club_world_cup": "FIFA Club World Cup",
}


def carpeta_liga(competicion):
    return CARPETA_POR_LIGA.get(competicion, "Otro")


def carpeta_temporada(temporada):
    """
    "23/24" (formato corto que usa parser.extraer_temporada) -> "2023-2024"
    (formato de carpeta ya usado en data/). Las competiciones de un solo
    año (MLS, Mundial) ya vienen en el formato final, se devuelven tal cual.
    """
    if not temporada:
        return "sin_temporada"
    m = re.match(r"^(\d{2})/(\d{2})$", temporada)
    if m:
        return f"20{m.group(1)}-20{m.group(2)}"
    return temporada


def extraer_datos_fotmob(ruta_html):
    """
    Lee un HTML guardado desde el navegador (con Cmd+S) y extrae los
    datos de FotMob a partir del bloque <script id="__NEXT_DATA__">.
    """
    contenido = Path(ruta_html).read_text(encoding="utf-8")
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', contenido, re.DOTALL)
    if not m:
        raise ValueError("No se encontro __NEXT_DATA__ en este HTML.")
    data_completo = json.loads(m.group(1))
    data = data_completo["props"]["pageProps"]
    return _procesar_datos_fotmob(data)


def extraer_datos_fotmob_json(ruta_json):
    """
    Lee un .json guardado copiando la respuesta cruda de la pestaña
    Network -> matchDetails de las Herramientas de Desarrollador de
    Chrome (clic derecho -> Copy -> Copy Response). Este formato trae
    'general' y 'content' directo en la raiz del archivo, sin el
    envoltorio props.pageProps que trae el HTML guardado con Cmd+S.
    """
    contenido = Path(ruta_json).read_text(encoding="utf-8")
    if not contenido.strip():
        raise ValueError("El archivo esta vacio (0 bytes). Vuelve a copiar y pegar el JSON.")
    if contenido.lstrip().startswith("<"):
        raise ValueError("Este archivo .json en realidad contiene HTML (se guardo la pagina completa en vez de copiar la respuesta del Network tab).")
    data = json.loads(contenido)
    return _procesar_datos_fotmob(data)


def _procesar_datos_fotmob(data):
    """
    Logica compartida: recibe un dict que ya tiene 'general' y
    'content' como claves directas (sin importar si vino de un HTML
    o de un JSON crudo de la API) y devuelve las estadisticas.
    """
    general = data["general"]
    home_nombre = general["homeTeam"]["name"]
    away_nombre = general["awayTeam"]["name"]

    if not general.get("finished"):
        raise ValueError(
            f"Partido no jugado todavia ({home_nombre} vs {away_nombre}, "
            f"{general.get('matchTimeUTC')}) - sin estadisticas que extraer."
        )

    stats = data["content"]["stats"]
    if not stats:
        raise ValueError(f"FotMob no trae estadisticas para {home_nombre} vs {away_nombre}.")
    grupos = stats["Periods"]["All"]["stats"]

    def buscar(titulo_grupo, titulo_stat):
        for g in grupos:
            if g.get("title") == titulo_grupo:
                for s in g.get("stats", []):
                    if s.get("title") == titulo_stat:
                        valores = s.get("stats")
                        if valores and valores != [None, None]:
                            return valores
        return None

    def num(valor):
        if valor is None:
            return None
        if isinstance(valor, str):
            m2 = re.match(r"[\d.]+", valor)
            return float(m2.group()) if m2 else None
        return valor

    def desglosar_con_porcentaje(valor):
        """
        Convierte un texto tipo '1 (17%)' en (exitosos, total_estimado).
        Si no hay porcentaje o es 0%, devuelve (exitosos, None).
        """
        if valor is None:
            return None, None
        if not isinstance(valor, str):
            return num(valor), None
        m2 = re.match(r"([\d.]+)\s*\((\d+)%\)", valor)
        if not m2:
            return num(valor), None
        exitosos = float(m2.group(1))
        porcentaje = float(m2.group(2))
        if porcentaje == 0:
            return exitosos, None
        total = round(exitosos / (porcentaje / 100))
        return exitosos, total

    posesion = buscar("Top stats", "Ball possession")
    xg = buscar("Expected goals (xG)", "Expected goals (xG)")
    xgot = buscar("Expected goals (xG)", "xG on target (xGOT)")

    if xg is None:
        # Algunos partidos (sobre todo historicos) no traen el bloque agregado
        # "Expected goals (xG)" en el widget de estadisticas, pero FotMob si
        # trae el xG por tiro en el shotmap -- lo sumamos por equipo como
        # respaldo en vez de dejar el partido sin xG utilizable.
        shots = ((data.get("content") or {}).get("shotmap") or {}).get("shots") or []
        home_id = general["homeTeam"]["id"]
        away_id = general["awayTeam"]["id"]
        suma = {home_id: 0.0, away_id: 0.0}
        tiene_datos = False
        for s in shots:
            eg = s.get("expectedGoals")
            tid = s.get("teamId")
            if eg is not None and tid in suma:
                suma[tid] += eg
                tiene_datos = True
        if tiene_datos:
            xg = [round(suma[home_id], 2), round(suma[away_id], 2)]
    tiros = buscar("Shots", "Total shots")
    tiros_arco = buscar("Shots", "Shots on target")
    pases = buscar("Passes", "Passes")
    pases_propia = buscar("Passes", "Own half")
    pases_opuesta = buscar("Passes", "Opposition half")
    cruces = buscar("Passes", "Accurate crosses")
    corners = buscar("Top stats", "Corners")
    faltas = buscar("Discipline", "Fouls committed")
    big_chances = buscar("Top stats", "Big chances")
    big_chances_perdidas = buscar("Top stats", "Big chances missed")
    tiros_dentro_area = buscar("Shots", "Shots inside box")
    tiros_fuera_area = buscar("Shots", "Shots outside box")

    cruces_home_ok, cruces_home_total = desglosar_con_porcentaje(cruces[0]) if cruces else (None, None)
    cruces_away_ok, cruces_away_total = desglosar_con_porcentaje(cruces[1]) if cruces else (None, None)

    def xg_por_tiro(valor_xg, valor_tiros):
        if valor_xg is None or valor_tiros is None or valor_tiros == 0:
            return None
        return round(valor_xg / valor_tiros, 2)

    xg_home = num(xg[0]) if xg else None
    xg_away = num(xg[1]) if xg else None
    tiros_home = num(tiros[0]) if tiros else None
    tiros_away = num(tiros[1]) if tiros else None

    pases_opuesta_home = num(pases_opuesta[0]) if pases_opuesta else None
    pases_opuesta_away = num(pases_opuesta[1]) if pases_opuesta else None
    if pases_opuesta_home is not None and pases_opuesta_away is not None and (pases_opuesta_home + pases_opuesta_away) > 0:
        total_tilt = pases_opuesta_home + pases_opuesta_away
        field_tilt_home = round(100 * pases_opuesta_home / total_tilt, 1)
        field_tilt_away = round(100 - field_tilt_home, 1)
    else:
        field_tilt_home = None
        field_tilt_away = None

    return {
        "home_nombre": home_nombre,
        "away_nombre": away_nombre,
        "home": {
            "posesion": num(posesion[0]) if posesion else None,
            "xg": xg_home,
            "xgot": num(xgot[0]) if xgot else None,
            "xg_por_tiro": xg_por_tiro(xg_home, tiros_home),
            "tiros": tiros_home,
            "tiros_al_arco": num(tiros_arco[0]) if tiros_arco else None,
            "pases": num(pases[0]) if pases else None,
            "pases_mitad_propia": num(pases_propia[0]) if pases_propia else None,
            "pases_mitad_opuesta": num(pases_opuesta[0]) if pases_opuesta else None,
            "cruces_exitosos": cruces_home_ok,
            "cruces_totales": cruces_home_total,
            "corners": num(corners[0]) if corners else None,
            "faltas": num(faltas[0]) if faltas else None,
            "big_chances": num(big_chances[0]) if big_chances else None,
            "big_chances_perdidas": num(big_chances_perdidas[0]) if big_chances_perdidas else None,
            "tiros_dentro_area": num(tiros_dentro_area[0]) if tiros_dentro_area else None,
            "tiros_fuera_area": num(tiros_fuera_area[0]) if tiros_fuera_area else None,
        },
        "away": {
            "posesion": num(posesion[1]) if posesion else None,
            "xg": xg_away,
            "xgot": num(xgot[1]) if xgot else None,
            "xg_por_tiro": xg_por_tiro(xg_away, tiros_away),
            "tiros": tiros_away,
            "tiros_al_arco": num(tiros_arco[1]) if tiros_arco else None,
            "pases": num(pases[1]) if pases else None,
            "pases_mitad_propia": num(pases_propia[1]) if pases_propia else None,
            "pases_mitad_opuesta": num(pases_opuesta[1]) if pases_opuesta else None,
            "cruces_exitosos": cruces_away_ok,
            "cruces_totales": cruces_away_total,
            "corners": num(corners[1]) if corners else None,
            "faltas": num(faltas[1]) if faltas else None,
            "big_chances": num(big_chances[1]) if big_chances else None,
            "big_chances_perdidas": num(big_chances_perdidas[1]) if big_chances_perdidas else None,
            "tiros_dentro_area": num(tiros_dentro_area[1]) if tiros_dentro_area else None,
            "tiros_fuera_area": num(tiros_fuera_area[1]) if tiros_fuera_area else None,
        },
        "field_tilt_home": field_tilt_home,
        "field_tilt_away": field_tilt_away,
    }


import unicodedata

def normalizar(nombre):
    base = nombre.strip().lower()
    base = "".join(c for c in unicodedata.normalize("NFD", base) if unicodedata.category(c) != "Mn")
    base = base.replace("cape verde", "cabo verde")
    base = base.replace("south korea", "republic of korea")
    base = base.replace("atletico madrid", "atletico")
    base = base.replace("deportivo alaves", "alaves")
    # FotMob usa nombres oficiales completos para la Premier League;
    # los archivos de WhoScored usan las versiones cortas.
    base = base.replace("afc bournemouth", "bournemouth")
    base = base.replace("brighton & hove albion", "brighton")
    base = base.replace("brighton and hove albion", "brighton")
    base = base.replace("leeds united", "leeds")
    base = base.replace("leicester city", "leicester")
    base = base.replace("manchester city", "man city")
    base = base.replace("manchester united", "man utd")
    base = base.replace("newcastle united", "newcastle")
    base = base.replace("tottenham hotspur", "tottenham")
    base = base.replace("west ham united", "west ham")
    # Igual, pero para la Bundesliga.
    base = base.replace("1. fc heidenheim 1846", "fc heidenheim")
    base = base.replace("1. fc koln", "fc koln")
    base = base.replace("1. fc union berlin", "union berlin")
    base = base.replace("1. fsv mainz 05", "mainz 05")
    base = base.replace("bayer 04 leverkusen", "bayer leverkusen")
    base = base.replace("borussia monchengladbach", "borussia m.gladbach")
    base = base.replace("borussia m'gladbach", "borussia m.gladbach")
    base = base.replace("fc augsburg", "augsburg")
    base = base.replace("fc bayern munchen", "bayern munich")
    base = base.replace("bayern munchen", "bayern munich")
    base = base.replace("fc st. pauli", "st. pauli")
    base = base.replace("sport-club freiburg", "freiburg")
    base = base.replace("sc freiburg", "freiburg")
    base = base.replace("sv werder bremen", "werder bremen")
    base = base.replace("tsg hoffenheim", "hoffenheim")
    base = base.replace("vfl wolfsburg", "wolfsburg")
    base = base.replace("wolverhampton wanderers", "wolves")
    base = base.replace("vfl bochum", "bochum")
    base = base.replace("sv darmstadt", "darmstadt")
    base = base.replace("hertha bsc", "hertha berlin")
    # Igual, pero para la Premier League 2023/24 (Luton, ascendido esa temporada).
    base = base.replace("luton town", "luton")
    # Igual, pero para la Serie A (Verona juega como "Hellas Verona").
    base = base.replace("hellas verona", "verona")
    # Igual, pero para la Eredivisie (Twente juega como "FC Twente").
    base = base.replace("fc twente", "twente")
    # Igual, pero para la MLS.
    base = base.replace("new york red bulls", "red bull new york")
    return base


def _temporada_de(nombre):
    """
    Extrae el token de temporada de un nombre de archivo: primero intenta
    el rango de dos años tipo '2024_2025' (sin importar si usa guion o
    guion bajo, '2024-2025' o '2024_2025'); si no hay rango, cae a un solo
    año de 4 digitos tipo 'MLS 2026' o 'FIFA World Cup 2026' (competiciones
    de una sola temporada calendario). Devuelve None si el nombre no trae
    ningun año (ej. partidos de Mundial en español, que no tienen año en
    el nombre).

    El fallback de un solo año es necesario porque sin el, dos partidos
    con el mismo marcador entre los mismos equipos en temporadas MLS
    distintas (ej. "CF Montreal 0-2 Chicago Fire FC" en MLS 2025 y en MLS
    2026) no se distinguen por temporada y el fotmob de una se puede
    inyectar por error en el partido de la otra (bug real, detectado el
    2026-09-21 al agregar la segunda temporada de MLS).
    """
    m = re.search(r"(20\d\d)[-_](20\d\d)", nombre)
    if m:
        return f"{m.group(1)}_{m.group(2)}"
    m = re.search(r"(?<!\d)(20\d\d)(?!\d)", nombre)
    return m.group(1) if m else None


_LIGAS_CONOCIDAS = ["LaLiga", "Premier League", "Bundesliga", "Ligue 1", "Serie A", "Eredivisie", "Champions League", "Europa League"]


def _liga_de(nombre):
    """Devuelve el nombre de liga conocido presente en el string, o None."""
    for liga in _LIGAS_CONOCIDAS:
        if liga in nombre:
            return liga
    return None


# Archivos de indices/metadata que viven dentro de data/ pero NO son
# partidos (ver CLAUDE.md) -- data/ ahora tiene ademas subcarpetas por
# liga/temporada (ej. data/Serie A/2022-2023/*.json), asi que la busqueda
# de candidatos tiene que ser recursiva y filtrar tanto estos nombres
# como las subcarpetas corners/ y leaders/ (agregados por otros scripts,
# no son partidos tampoco).
_ARCHIVOS_NO_PARTIDO = {"lista.json", "jugadores.json", "perfiles_jugadores.json"}
_CARPETAS_NO_PARTIDO = {"corners", "leaders"}


def listar_jsons_de_partidos(carpeta_data):
    candidatos = []
    for c in carpeta_data.rglob("*.json"):
        if c.name in _ARCHIVOS_NO_PARTIDO:
            continue
        if set(p.name for p in c.relative_to(carpeta_data).parents) & _CARPETAS_NO_PARTIDO:
            continue
        candidatos.append(c)
    return candidatos


# Nombres de equipo donde FotMob usa el nombre largo/oficial y WhoScored (y por lo
# tanto el nombre de archivo de cada partido) usa uno corto -- sin este alias, la
# busqueda de substring de la Estrategia 2 no encuentra el candidato aunque el
# partido exista, y ese partido queda sin su bloque "fotmob" en silencio (bug real,
# detectado el 2026-10-10: 15 partidos de Premier League 2026/27 con Coventry, Hull
# o Ipswich se quedaron sin FotMob inyectado por esto). Mismo problema que los alias
# de --alias-json en descargar_fotmob_generico.py, pero ahi solo ayudan al MOMENTO DE
# DESCARGAR -- este diccionario aplica en la reinyeccion (encontrar_archivo_json),
# que corre siempre, automatico, dentro de cada `python3 parser.py`.
_ALIAS_FOTMOB_A_WHOSCORED = {
    "Coventry City": "Coventry",
    "Hull City": "Hull",
    "Ipswich Town": "Ipswich",
    "Deportivo A Coruna": "Deportivo de A Coruna",
    "Deportivo A Coruña": "Deportivo de A Coruna",
    "Bayern Munchen": "Bayern Munich",
    "Bayern München": "Bayern Munich",
    "Borussia Monchengladbach": "Borussia M.Gladbach",
    "Bodø/Glimt": "Bodoe-Glimt",
    "FC København": "FC Copenhagen",
}


def _indexar_candidatos(candidatos):
    """
    Agrupa los candidatos de data/ para que encontrar_archivo_json no
    tenga que recorrer TODOS los ~12000 partidos por cada archivo de
    FotMob (bug de rendimiento real, detectado el 2026-10-17: incluso con
    `candidatos` calculado una sola vez, el recorrido lineal de la
    Estrategia 2 por cada uno de los ~12000 archivos de FotMob son del
    orden de cientos de millones de comparaciones, ~7 minutos de los
    ~9 que tardaba actualizar_fotmob incluso sin reprocesar nada nuevo).

    Devuelve (indice_por_stem, indice_por_liga_temporada):
    - indice_por_stem: stem -> Path, para la Estrategia 1 (coincidencia
      exacta de nombre), que antes recorria todos los candidatos para
      comparar `c.stem == stem_limpio` uno por uno.
    - indice_por_liga_temporada: (liga, temporada) -> lista de Paths,
      para que la Estrategia 2 solo recorra los candidatos de la MISMA
      liga+temporada que el archivo de FotMob que se esta buscando
      (que de por si ya exigia esa coincidencia, solo que la chequeaba
      recien adentro del loop en vez de usarla para filtrar antes).
    """
    indice_por_stem = {}
    indice_por_liga_temporada = {}
    for c in candidatos:
        indice_por_stem[c.stem] = c
        clave = (_liga_de(c.stem), _temporada_de(c.stem))
        # Se guarda (candidato, nombre_normalizado) para no tener que
        # llamar normalizar(c.stem) de nuevo por cada archivo de FotMob
        # que cae en este mismo grupo (liga, temporada) -- sin esto, un
        # grupo de ~500 partidos (ej. una temporada de MLS) terminaba
        # normalizando el mismo stem cientos de veces (una por cada
        # archivo de FotMob de esa liga+temporada), en vez de una sola.
        indice_por_liga_temporada.setdefault(clave, []).append((c, normalizar(c.stem)))
    return indice_por_stem, indice_por_liga_temporada


def encontrar_archivo_json(home_fotmob, away_fotmob, carpeta_data, nombre_html_stem=None, candidatos=None,
                            indice_stem=None, indice_liga_temporada=None):
    """
    `candidatos`: lista ya calculada de listar_jsons_de_partidos(carpeta_data),
    para que quien llame esta funcion en un loop (ej. actualizar_fotmob) la
    calcule UNA sola vez en vez de volver a recorrer todo data/ con rglob en
    cada llamada -- con ~9900 archivos de FotMob y ~9900 partidos en data/,
    recalcularla por cada uno es un rglob completo repetido ~9900 veces
    (bug de rendimiento real, detectado el 2026-10-11: una corrida que
    deberia tardar un par de minutos tardaba mas de una hora sin terminar).
    Si no se pasa, se calcula aca (comportamiento anterior, para quien use
    esta funcion suelta fuera de un loop).

    `indice_stem`/`indice_liga_temporada`: salida de _indexar_candidatos(candidatos),
    para evitar recorrer TODOS los candidatos en cada llamada (ver esa
    funcion). Si no se pasan, se calculan aca a partir de `candidatos`
    (mas lento si se llama en un loop sin pasarlos, pero sigue siendo
    correcto).
    """
    home_fotmob = _ALIAS_FOTMOB_A_WHOSCORED.get(home_fotmob, home_fotmob)
    away_fotmob = _ALIAS_FOTMOB_A_WHOSCORED.get(away_fotmob, away_fotmob)
    if candidatos is None:
        candidatos = listar_jsons_de_partidos(carpeta_data)
    if indice_stem is None or indice_liga_temporada is None:
        indice_stem, indice_liga_temporada = _indexar_candidatos(candidatos)

    # Estrategia 1: coincidencia EXACTA quitando el sufijo _FotMob.
    if nombre_html_stem:
        stem_limpio = nombre_html_stem
        if stem_limpio.endswith("_FotMob"):
            stem_limpio = stem_limpio[: -len("_FotMob")]
        c = indice_stem.get(stem_limpio)
        if c is not None:
            return c

    # Estrategia 2 (segura): requiere AMBOS equipos, EN ORDEN
    # (local antes que visitante, como en "Athletic Club 2-1 Elche")
    # + el marcador exacto. Solo exigir que ambos nombres esten
    # presentes (sin importar el orden) causaba que partidos de ida
    # y vuelta con el mismo marcador (ej. "Fulham 1-0 Leeds" y
    # "Leeds 1-0 Fulham") se fusionaran los dos en el mismo archivo.
    if nombre_html_stem:
        m_score = re.search(r"(\d+)\s*-\s*(\d+)", nombre_html_stem)
        if m_score:
            g1, g2 = m_score.group(1), m_score.group(2)
            # Variantes con y sin espacios alrededor del guion (los archivos
            # de Premier League usan "3 - 1" y los de LaLiga usan "3-1").
            # NO se incluye la variante invertida (g2-g1): el orden
            # home/away ya quedo fijado arriba por posicion en el nombre
            # (pos_h < pos_a), asi que el marcador tiene que venir en ESE
            # mismo orden. Permitir el invertido causaba que dos partidos
            # REALES y distintos entre los mismos equipos (ej. Champions
            # League liga unica: "Olympiacos 0-2 Bayer Leverkusen" del 18/02
            # y "Olympiacos 2-0 Bayer Leverkusen" del 20/01, dos fechas
            # distintas del mismo cruce) se cruzaran entre si (bug real,
            # detectado el 2026-10-10).
            marcador_variantes = [
                f"{g1}-{g2}", f"{g1} - {g2}",
            ]
            h = normalizar(home_fotmob)
            a = normalizar(away_fotmob)
            temporada_origen = _temporada_de(nombre_html_stem)
            liga_origen = _liga_de(nombre_html_stem)
            # Antes esto recorria TODOS los candidatos (~12000) y recien
            # adentro del loop chequeaba si la liga/temporada coincidian.
            # Si ambas se pudieron determinar del nombre de origen, alcanza
            # con mirar el subconjunto que ya comparte esa liga+temporada
            # (indexado en _indexar_candidatos) -- normalmente unos pocos
            # cientos de partidos en vez de la base entera. Si alguna de
            # las dos no se pudo determinar (ej. partidos de Mundial sin
            # liga reconocida), se cae al comportamiento anterior sobre
            # todos los candidatos, para no perder ningun match real.
            if liga_origen and temporada_origen:
                candidatos_relevantes = indice_liga_temporada.get((liga_origen, temporada_origen), [])
            else:
                candidatos_relevantes = [(c, normalizar(c.stem)) for c in candidatos]
            for c, nombre in candidatos_relevantes:
                # Los archivos con sufijo "(YYYY-MM-DD)" existen para
                # desambiguar dos partidos REALES distintos entre los mismos
                # equipos con el mismo marcador (ej. liga unica de Champions
                # League: "Galatasaray 1-0 Liverpool" paso dos veces, 30/09 y
                # 10/03). Sin este skip, cualquier fuente de FotMob de ESE
                # cruce (sin importar a cual de los dos partidos pertenece)
                # podia terminar siempre en el candidato con sufijo por orden
                # de iteracion, dejando al otro partido sin FotMob (bug real,
                # reaparecio el 2026-10-11 tras una corrida de
                # fotmob_parser.actualizar_fotmob). Esta funcion no tiene
                # forma de saber la fecha real del partido fuente, asi que
                # Estrategia 2 nunca elige el candidato con sufijo -- a ese
                # solo se llega por coincidencia EXACTA de nombre
                # (Estrategia 1, mas arriba).
                if re.search(r"\(\d{4}-\d{2}-\d{2}\)$", c.stem):
                    continue
                pos_h = nombre.find(h)
                pos_a = nombre.find(a)
                if pos_h == -1 or pos_a == -1 or pos_h >= pos_a:
                    continue
                # Sin esto, el mismo par de equipos en OTRA temporada
                # (ej. "Chelsea 1-1 Arsenal" en 2024/25 y en 2025/26)
                # podia fusionarse con el archivo de la temporada
                # equivocada con el mismo marcador (bug real detectado
                # al procesar 6 ligas con 2 temporadas cada una). Se deja
                # el chequeo igual aca por si candidatos_relevantes vino
                # sin filtrar (liga/temporada de origen desconocida).
                temporada_candidato = _temporada_de(c.stem)
                if temporada_origen and temporada_candidato and temporada_origen != temporada_candidato:
                    continue
                liga_candidato = _liga_de(c.stem)
                if liga_origen and liga_candidato and liga_origen != liga_candidato:
                    continue
                for variante in marcador_variantes:
                    # \b evita que "1-0" matchee dentro de "11-0"
                    patron = r"(?<!\d)" + re.escape(variante) + r"(?!\d)"
                    if re.search(patron, c.stem):
                        return c
    # Estrategia 3: solo equipos sin marcador. Esto SOLO es seguro
    # cuando el nombre del archivo no trae marcador (los FotMob del
    # Mundial en español, ej. "Argentina vs Brasil - marcador en
    # vivo..."). Si el archivo SI tenia marcador pero la Estrategia 2
    # no encontro nada, NO caemos aqui: eso significaria fusionar a
    # ciegas sin verificar el resultado, y en una liga con ida y
    # vuelta eso puede pegar el partido equivocado sin avisar.
    tiene_marcador = bool(nombre_html_stem and re.search(r"(\d+)\s*-\s*(\d+)", nombre_html_stem))
    if not tiene_marcador and home_fotmob and away_fotmob:
        h = normalizar(home_fotmob)
        a = normalizar(away_fotmob)
        for c in candidatos:
            nombre = normalizar(c.stem)
            if h in nombre and a in nombre:
                return c
    return None


def actualizar_fotmob(carpeta_fotmob=None, carpeta_data=None, silencioso=False):
    """
    Recorre partidos_fotmob/ e inyecta xG/xGOT/corners/etc. en los JSON
    de data/ ya generados por parser.py. Devuelve (actualizados, total).

    Se llama automaticamente al final de `parser.py` (ver su main()):
    parser.py reescribe los JSON de partido desde cero a partir del
    HTML de WhoScored en CADA corrida, sin conservar el bloque "fotmob"
    que ya hubiera quedado inyectado antes. Si esta funcion no corriera
    justo despues, cualquier corrida de `python3 parser.py` (por
    ejemplo, solo para regenerar data/jugadores.json) borraria en
    silencio el xG/corners de los 4000+ partidos ya existentes (bug
    real que paso: se corrio parser.py solo, sin fotmob_parser.py
    despues, y esos datos desaparecieron del sitio hasta notarlo).
    """
    carpeta_fotmob = carpeta_fotmob or Path("partidos_fotmob")
    carpeta_data = carpeta_data or Path("data")

    if not carpeta_fotmob.exists():
        if not silencioso:
            print(f"No existe la carpeta '{carpeta_fotmob}'.")
        return 0, 0

    archivos_html = sorted(carpeta_fotmob.glob("*.html"))
    archivos_json = sorted(carpeta_fotmob.glob("*.json"))
    archivos = archivos_html + archivos_json
    if not archivos:
        if not silencioso:
            print(f"No hay archivos .html ni .json en '{carpeta_fotmob}'.")
        return 0, 0

    # Se calcula UNA sola vez para todo el loop (ver docstring de
    # encontrar_archivo_json) -- con ~9900 archivos esto es la diferencia
    # entre segundos y mas de una hora. indice_stem/indice_liga_temporada
    # tambien se calculan una sola vez aca por el mismo motivo: evitan que
    # cada llamada a encontrar_archivo_json recorra los ~12000 candidatos
    # completos (bug de rendimiento real, detectado el 2026-10-17: esto
    # explicaba ~7 de los ~9 minutos que tardaba actualizar_fotmob incluso
    # sin inyectar nada nuevo).
    candidatos = listar_jsons_de_partidos(carpeta_data)
    indice_stem, indice_liga_temporada = _indexar_candidatos(candidatos)

    # Incremental: solo se tocan los partidos cuyo archivo de FotMob o cuyo
    # JSON cambio desde la ultima corrida (ver cache_incremental.py).
    version = cache_incremental.version_de(__file__)
    nombre_cache = "fotmob.json"
    memoria = cache_incremental.cargar(nombre_cache, version)

    def sin_cambios(archivo):
        e = memoria.get(str(archivo))
        return bool(e) and e["fuente"] == cache_incremental.firma(archivo) \
            and e["destino_firma"] == cache_incremental.firma(e["destino"])

    pendientes = {a for a in archivos if not sin_cambios(a)}
    leidos = {}

    def resolver(archivo):
        try:
            if archivo.suffix == ".json":
                datos = extraer_datos_fotmob_json(archivo)
            else:
                datos = extraer_datos_fotmob(archivo)
        except Exception as e:
            if not silencioso:
                print(f"  [ERROR] {archivo.name}: {e}")
            return
        ruta = encontrar_archivo_json(
            datos["home_nombre"], datos["away_nombre"], carpeta_data, archivo.stem,
            candidatos=candidatos,
            indice_stem=indice_stem, indice_liga_temporada=indice_liga_temporada,
        )
        if ruta is None:
            if not silencioso:
                print(f"  [SIN MATCH] {archivo.name} ({datos['home_nombre']} vs {datos['away_nombre']}) - no se encontro JSON correspondiente")
            return
        leidos[archivo] = (datos, ruta)

    for archivo in sorted(pendientes):
        resolver(archivo)
    # Si un partido tiene dos fuentes (.html y .json), se reaplican ambas en el
    # mismo orden de siempre para que gane la misma.
    tocados = {str(r) for _, r in leidos.values()}
    for archivo in archivos:
        if archivo not in pendientes and memoria[str(archivo)]["destino"] in tocados:
            resolver(archivo)

    actualizados = 0
    for archivo in archivos:
        if archivo not in leidos:
            continue
        datos_fotmob, ruta_json = leidos[archivo]
        partido_json = json.loads(ruta_json.read_text(encoding="utf-8"))
        antes = (partido_json["home"].get("fotmob"), partido_json["away"].get("fotmob"))
        partido_json["home"]["fotmob"] = dict(datos_fotmob["home"], field_tilt=datos_fotmob["field_tilt_home"])
        partido_json["away"]["fotmob"] = dict(datos_fotmob["away"], field_tilt=datos_fotmob["field_tilt_away"])
        if antes != (partido_json["home"]["fotmob"], partido_json["away"]["fotmob"]):
            ruta_json.write_text(json.dumps(partido_json, ensure_ascii=False, indent=2), encoding="utf-8")
            actualizados += 1
            if not silencioso:
                print(f"  [OK] {archivo.name} -> {ruta_json.name}")

    for archivo, (_, ruta) in leidos.items():
        memoria[str(archivo)] = {"fuente": cache_incremental.firma(archivo), "destino": str(ruta),
                                 "destino_firma": cache_incremental.firma(ruta)}
    cache_incremental.guardar(nombre_cache, version, memoria)
    if not silencioso:
        print(f"  Revisados: {len(leidos)} | sin cambios: {len(archivos) - len(pendientes)}")

    return actualizados, len(archivos)


def main():
    actualizados, total = actualizar_fotmob()
    print(f"\nListo: {actualizados}/{total} partidos actualizados con datos de FotMob.")


if __name__ == "__main__":
    main()
