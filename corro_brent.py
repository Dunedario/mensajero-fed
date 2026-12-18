"""Mensajero · El Corro del Brent: quién está dentro del mercado del crudo, de qué lado y con cuánta gente.

Qué trae y por qué:
- LAS MANOS. El informe semanal de posiciones de los operadores de la CFTC, el regulador de EE. UU.
  (COT, «Commitments of Traders»): cuántos contratos tienen comprados y vendidos los fondos
  («managed money»), los productores y comerciantes, los bancos de permutas («swap dealers») y el
  resto, en los tres mercados de crudo que publica: el WTI de Nueva York, el WTI de ICE y el Brent
  financiero de NYMEX. Se lee en sus dos bases —solo futuros, y futuros con opciones— y sumado,
  porque la posición se muda de un mercado a otro y mirar uno solo engaña.
- LA DELTA DE LAS OPCIONES. La diferencia entre las dos bases: el neto de los fondos contando las
  opciones menos su neto en solo futuros. La CFTC cuenta cada opción por su delta (lo que pesa
  como si fuera un futuro), así que esa diferencia dice cuánta apuesta llevan los fondos en
  opciones y hacia qué lado. Un fondo vendido en futuros puede estar comprado en opciones.
- EL AFORO. El interés abierto (los contratos vivos), leído con el precio de la misma semana:
  precio y aforo que suben juntos es dinero nuevo que compra; precio que sube con aforo que baja,
  vendedores que cierran; precio que baja con aforo que sube, dinero nuevo que vende; y los dos
  bajando, compradores que se van. El aforo de opciones sale también de restar las dos bases.
- LOS PRECIOS, EL PRECIO DEL MIEDO Y LOS CUATRO RELOJES. El Brent y el WTI al contado de la EIA (la
  agencia de energía de EE. UU.), leídos en el espejo público de GitHub datasets/oil-prices, que
  copia cada día los ficheros de la EIA. Con ellos se calcula la volatilidad realizada (lo que el
  precio se ha movido de verdad), la diferencia entre el Brent y el WTI, y se ponen en hora cuatro
  relojes de tendencia: el precio de hoy frente al de hace 21, 63, 126 y 252 sesiones. Los relojes
  son una ESTIMACIÓN de por dónde andan los seguidores de tendencia, no un dato.

Lo que NO trae, y por qué:
- El Brent de ICE, el mercado mayor. ICE publica su informe de posiciones, pero las condiciones de
  su web dicen que su contenido no se reproduce sin permiso expreso, y este repositorio es público.
- Los precios de las opciones (El Sesgo y La Cola Derecha). Cboe rechaza el acceso automático a su
  cadena de opciones, y las condiciones de CME prohíben el acceso con robots, el archivo y la
  publicación de sus datos.
- El OVX (la volatilidad implícita del petróleo, un índice de Cboe) ni ningún dato tomado de FRED, la
  base de datos de la Fed de San Luis. Las condiciones de uso de FRED prohíben guardar o archivar
  su contenido en otra base de datos y restringen la extracción automática. El OVX se lee en
  sesión; aquí no se guarda.
El Mensajero no se disfraza, no rodea un rechazo y solo guarda datos de dominio público. De una
fuente no se pide nada sin haber leído antes sus condiciones de uso.

Versión 1.0.2 (18-dic-2026). La 1.0.1, del mismo día, pedía además a FRED los dos precios y el OVX.
En su primera ejecución (15:12 UTC) la CFTC respondió bien en sus dos bases (612 informes) y FRED
devolvió un archivo comprimido que el programa no supo leer: no se guardó nada suyo y los precios
llegaron por el espejo. Al ir a arreglarlo se leyeron las condiciones de FRED, y la vía se retiró.
La 1.0, también del mismo día, leía el histórico de ICE; se retiró antes de subirse, al leer las
suyas.

Ética, la misma del resto del Mensajero: se identifica con su nombre; espera entre peticiones; pide
solo lo que le falta; y si un sitio rechaza la descarga (401, 403, 407, 429, 451) o responde con
algo que no es el fichero, no insiste ni vuelve a ese sitio en la misma ejecución. Reintenta dos
veces solo ante fallos de red o del servidor (5xx). Lo llama descargar_acm.py al final, con el
reloj de toda la ejecución.

Usa solo la biblioteca estándar de Python.

Archivos que produce (en data/):
- corro_cot.csv: una fila por informe y mercado (fecha, abiertos, largos, cortos y diferenciales
  de cada grupo, neto de los fondos y número de fondos a cada lado). Los mercados acabados en
  «_OPC» son la base de futuros con opciones. Es la historia; crece sola.
- corro_precios.csv: Brent y WTI al contado, por fecha.
- corro_resumen.json: la lectura (manos, delta de las opciones y su reparto por grupos, aforo,
  miedo, diferencia entre el Brent y el WTI y relojes) y la tabla de pulso.
- corro_estado.json y corro_diagnostico.json: resultado de la ejecución y muestras de cada fuente.

Fuentes y derechos: U.S. Commodity Futures Trading Commission (CFTC) y U.S. Energy Information
Administration (EIA), dominio público de Estados Unidos. Los precios de la EIA se toman del espejo
github.com/datasets/oil-prices, publicado con la licencia Open Data Commons Public Domain
Dedication and License (PDDL) 1.0.
"""
import csv
import hashlib
import html
import io
import json
import math
import re
import statistics
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

AGENTE = "mensajero-fed/1.1 (+https://github.com/Dunedario/mensajero-fed)"
VERSION = "corro_brent v1.0.2 (18-dic-2026)"
DATA = Path(__file__).resolve().parent / "data"

CFTC_APIS = [  # la API pública de la CFTC, informe desagregado: dirección, sufijo del mercado y base
    ("https://publicreporting.cftc.gov/resource/72hh-3qpy.json", "", "solo futuros"),
    ("https://publicreporting.cftc.gov/resource/kh3c-gbw2.json", "_OPC", "futuros y opciones"),
]
CFTC_PAGINA = "https://www.cftc.gov/dea/futures/petroleum_sf.htm"   # espejo: última semana, solo futuros
SERIES_PRECIOS = ("brent", "wti")
ESPEJO_EIA = {  # el Brent y el WTI al contado de la EIA (dominio público), en su espejo público de GitHub
    "brent": "https://raw.githubusercontent.com/datasets/oil-prices/main/data/brent-daily.csv",
    "wti": "https://raw.githubusercontent.com/datasets/oil-prices/main/data/wti-daily.csv",
}
MERCADOS_CFTC = {"067651": "WTI_NYMEX", "067411": "WTI_ICE", "06765T": "BRENT_NYMEX"}
NODOS = ["WTI_NYMEX", "WTI_ICE", "BRENT_NYMEX"]   # Las Manos, enteras: los tres mercados de la CFTC
PRECIO_DE = {"WTI_NYMEX": "wti", "WTI_ICE": "wti", "BRENT_NYMEX": "brent"}
VIA_PRECIOS = "EIA, por el espejo datasets/oil-prices de GitHub"
RETRASO_MAXIMO = 10       # días sin precio nuevo a partir de los cuales el espejo se da por parado
GRUPOS = (("prod", "productores_y_comerciantes"), ("permutas", "intermediarios_de_permutas"),
          ("fondos", "fondos"), ("otros", "otros_declarantes"))
SIN_OVX = ("la volatilidad implícita (el OVX, un índice de Cboe) no se guarda aquí: se lee en sesión")
NOTA_AFORO_DE_OPCIONES = ("el aforo de opciones cae cada mes al vencer las opciones y se rehace después: su cambio "
                          "semanal se compara con la misma altura del mes, no con la semana anterior sin más")
NOMBRES = {"WTI_NYMEX": "WTI de Nueva York", "WTI_ICE": "WTI de ICE", "BRENT_NYMEX": "Brent financiero de NYMEX"}
SIN_BRENT_DE_ICE = ("el Brent de ICE, el mercado mayor, no está aquí: ICE no permite reproducir su informe sin "
                    "permiso; su cifra se añade en la lectura citando a la prensa, que lo da con opciones")
INICIO_HISTORIA = "2025-01-01"
PAUSA = 2.0               # segundos entre peticiones
PRESUPUESTO = 3 * 60      # segundos como máximo para todo el módulo
MARGEN_MINIMO = 20        # con menos segundos por delante, no empieza
ESPERA_RED = 45           # segundos de espera de cada conexión
RECHAZOS = {401, 403, 407, 429, 451}
RELOJES = (21, 63, 126, 252)
UMBRAL_PLANO = 0.5        # por debajo de este % de cambio, precio o aforo se dan por planos
FILAS_PRECIOS = 1100      # sesiones que se guardan en corro_precios.csv
FALTAS = {"", ".", "NA", "N/A", "NAN", "ND", "#N/A", "NULL", "-"}

CAMPOS = ["fecha", "mercado", "fuente", "abiertos", "prod_largo", "prod_corto", "permutas_largo",
          "permutas_corto", "permutas_dif", "fondos_largo", "fondos_corto", "fondos_dif", "otros_largo",
          "otros_corto", "otros_dif", "fondos_neto", "fondos_n_largo", "fondos_n_corto"]
# Un mismo juego de patrones lee los nombres de la API de la CFTC (en minúsculas, unos con «_all» y
# otros sin él, y con guiones bajos dobles) y los de la cabecera de ICE (Open_Interest_All…). Los
# anclajes dejan fuera las columnas «_old», «_other», «change_in_», «pct_of_» y «conc_».
PATRONES = {campo: re.compile(patron) for campo, patron in {
    "abiertos": r"^open_interest(_all)?$",
    "prod_largo": r"^prod_merc_positions_long(_all)?$",
    "prod_corto": r"^prod_merc_positions_short(_all)?$",
    "permutas_largo": r"^swap_+positions_long(_all)?$",
    "permutas_corto": r"^swap_+positions_short(_all)?$",
    "permutas_dif": r"^swap_+positions_spread(_all)?$",
    "fondos_largo": r"^m_money_positions_long(_all)?$",
    "fondos_corto": r"^m_money_positions_short(_all)?$",
    "fondos_dif": r"^m_money_positions_spread(_all)?$",
    "otros_largo": r"^other_rept_positions_long(_all)?$",
    "otros_corto": r"^other_rept_positions_short(_all)?$",
    "otros_dif": r"^other_rept_positions_spread(_all)?$",
    "fondos_n_largo": r"^traders_m_money_long(_all)?$",
    "fondos_n_corto": r"^traders_m_money_short(_all)?$",
}.items()}
SELECCION = ["report_date_as_yyyy_mm_dd", "cftc_contract_market_code", "futonly_or_combined",
             "open_interest_all", "prod_merc_positions_long", "prod_merc_positions_short",
             "swap_positions_long_all", "swap__positions_short_all", "swap__positions_spread_all",
             "m_money_positions_long_all", "m_money_positions_short_all", "m_money_positions_spread",
             "other_rept_positions_long", "other_rept_positions_short", "other_rept_positions_spread",
             "traders_m_money_long_all", "traders_m_money_short_all"]
ORDEN_PAGINA = ["prod_largo", "prod_corto", "permutas_largo", "permutas_corto", "permutas_dif",
                "fondos_largo", "fondos_corto", "fondos_dif", "otros_largo", "otros_corto", "otros_dif"]
SIN_OPCIONES = ("sin precio propio: Cboe rechaza el acceso automático a su cadena de opciones y las condiciones "
                "de CME prohíben el acceso con robots y la publicación de sus datos; El Sesgo y La Cola Derecha "
                "se leen por la prensa, y aquí queda la delta de las opciones de los fondos, que es posición y no precio")
NOTA_DELTA = ("neto de los fondos con opciones menos su neto en solo futuros; positiva = en opciones llevan más "
              "compra que venta (opciones de compra compradas u opciones de venta vendidas); la CFTC cuenta "
              "cada opción por su delta")


class Rechazo(Exception):
    pass


class NoEsElFichero(Exception):
    pass


def ahora():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def guardar_json(nombre, contenido):
    DATA.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(contenido, ensure_ascii=False, indent=2, default=str)
    (DATA / nombre).write_text(texto + "\n", encoding="utf-8")


def redondo(valor, cifras=2):
    return None if valor is None else round(float(valor), cifras)


def entero(valor):
    if valor is None:
        return None
    texto = str(valor).strip().replace(",", "").replace("\u00a0", "")
    if texto.upper() in FALTAS:
        return None
    try:
        return int(round(float(texto)))
    except ValueError:
        return None


def decimal(valor):
    if valor is None:
        return None
    texto = str(valor).strip().replace("\u00a0", "")
    if texto.upper() in FALTAS:
        return None
    try:
        numero = float(texto)
    except ValueError:
        return None
    return numero if math.isfinite(numero) else None


def es_fecha(texto):
    try:
        date.fromisoformat(texto)
        return True
    except (TypeError, ValueError):
        return False


def decodificar(contenido):
    for codificacion in ("utf-8-sig", "latin-1"):
        try:
            return contenido.decode(codificacion)
        except UnicodeDecodeError:
            continue
    return contenido.decode("utf-8", errors="replace")


def parece_html(texto):
    cabeza = texto[:400].lstrip().lower()
    return cabeza.startswith("<!doctype") or cabeza.startswith("<html") or "<head" in cabeza


# ---------------------------------------------------------------------------------------------
# Descarga educada
# ---------------------------------------------------------------------------------------------
def pedir(url, fuentes, registro, limite, vetados, condicional):
    """Devuelve (contenido, info). contenido es None si el fichero no ha cambiado (304), si no
    existe o la petición está mal hecha (4xx que no es rechazo), si la red falla tres veces o si el
    sitio ya rechazó en esta ejecución. Ante un rechazo lanza Rechazo y veta el sitio."""
    sitio = urlparse(url).netloc
    if sitio in vetados:
        registro.append({"url": url, "http": "no pedido", "motivo": vetados[sitio]})
        return None, {"http": "no pedido", "motivo": vetados[sitio]}
    cabeceras = {"User-Agent": AGENTE, "Accept": "*/*"}
    previo = fuentes.get(url, {})
    if condicional and previo.get("procesado") and previo.get("version") == VERSION:
        if previo.get("etag"):
            cabeceras["If-None-Match"] = previo["etag"]
        if previo.get("last_modified"):
            cabeceras["If-Modified-Since"] = previo["last_modified"]
    avisos = []
    for intento in range(3):
        if time.monotonic() > limite:
            avisos.append("sin tiempo")
            break
        try:
            with urlopen(Request(url, headers=cabeceras), timeout=ESPERA_RED) as respuesta:
                contenido = respuesta.read()
                info = {"url": url, "http": respuesta.status, "bytes": len(contenido),
                        "tipo": respuesta.headers.get("Content-Type", ""),
                        "etag": respuesta.headers.get("ETag"),
                        "last_modified": respuesta.headers.get("Last-Modified"),
                        "sha256": hashlib.sha256(contenido).hexdigest()}
            registro.append(info)
            return contenido, info
        except HTTPError as e:
            if e.code == 304:
                registro.append({"url": url, "http": 304})
                return None, {"http": 304}
            if e.code in RECHAZOS:
                registro.append({"url": url, "http": e.code})
                vetados[sitio] = f"rechazó con HTTP {e.code}"
                raise Rechazo(f"HTTP {e.code} en {sitio}")
            if e.code < 500:
                registro.append({"url": url, "http": e.code})
                return None, {"http": e.code}
            avisos.append(f"HTTP {e.code}")
        except (URLError, OSError) as e:
            avisos.append(f"{type(e).__name__}: {getattr(e, 'reason', e)}")
        if intento < 2:
            time.sleep(PAUSA * (intento + 2))
    registro.append({"url": url, "http": "; ".join(avisos) or "fallo"})
    return None, {"http": None, "avisos": avisos}


# ---------------------------------------------------------------------------------------------
# La historia de posiciones
# ---------------------------------------------------------------------------------------------
def cargar_cot():
    tabla = {}
    ruta = DATA / "corro_cot.csv"
    if not ruta.exists():
        return tabla
    with open(ruta, newline="", encoding="utf-8") as entrada:
        for fila in csv.DictReader(entrada):
            if not es_fecha(fila.get("fecha")) or not fila.get("mercado"):
                continue
            limpia = {"fecha": fila["fecha"], "mercado": fila["mercado"], "fuente": fila.get("fuente", "")}
            for campo in CAMPOS[3:]:
                limpia[campo] = entero(fila.get(campo))
            tabla[(limpia["fecha"], limpia["mercado"])] = limpia
    return tabla


def guardar_cot(tabla):
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / "corro_cot.csv", "w", newline="", encoding="utf-8") as salida:
        escritor = csv.DictWriter(salida, fieldnames=CAMPOS)
        escritor.writeheader()
        for clave in sorted(tabla):
            escritor.writerow({c: ("" if tabla[clave].get(c) is None else tabla[clave].get(c)) for c in CAMPOS})


def campos_de(nombres):
    """De una lista de nombres de columna o de clave, cuál es cada campo: {campo: nombre original}."""
    hallados = {}
    for nombre in nombres:
        limpio = re.sub(r"\s+", "_", str(nombre).strip().lower())
        for campo, patron in PATRONES.items():
            if campo not in hallados and patron.match(limpio):
                hallados[campo] = nombre
    return hallados


def fila_cot(fecha, mercado, fuente, valores):
    """Una fila de la historia, o None si le falta lo esencial (abiertos y los dos lados de los fondos)."""
    if not es_fecha(fecha) or any(valores.get(c) is None for c in ("abiertos", "fondos_largo", "fondos_corto")):
        return None
    fila = {"fecha": fecha, "mercado": mercado, "fuente": fuente}
    for campo in CAMPOS[3:]:
        fila[campo] = valores.get(campo)
    fila["fondos_neto"] = valores["fondos_largo"] - valores["fondos_corto"]
    return fila


def asentar(tabla, fila):
    """Añade o pone al día una fila; devuelve 1 si es un informe que no estaba."""
    if fila is None:
        return 0
    clave = (fila["fecha"], fila["mercado"])
    nueva = clave not in tabla
    tabla[clave] = fila
    return int(nueva)


# ---------------------------------------------------------------------------------------------
# CFTC: la API pública y, de espejo, su página de texto
# ---------------------------------------------------------------------------------------------
def base_de(mercado):
    return mercado[:-4] if mercado.endswith("_OPC") else mercado


def nombre_de(mercado):
    base = base_de(mercado)
    return NOMBRES.get(base, base) + (" (futuros y opciones)" if mercado.endswith("_OPC") else " (solo futuros)")


def traer_cftc(tabla, registro, limite, vetados, diagnostico, direccion, sufijo, base_del_informe):
    propias = [f for (f, m), fila in tabla.items() if fila.get("fuente") == "CFTC" and m.endswith("_OPC") == bool(sufijo)]
    desde = INICIO_HISTORIA
    if propias:  # tres semanas de solape, por si la CFTC corrige un informe
        desde = (date.fromisoformat(max(propias)) - timedelta(days=21)).isoformat()
    codigos = ",".join(f"'{codigo}'" for codigo in MERCADOS_CFTC)
    base = {"$where": f"cftc_contract_market_code in({codigos}) AND report_date_as_yyyy_mm_dd > '{desde}T00:00:00.000'",
            "$order": "report_date_as_yyyy_mm_dd", "$limit": "5000"}
    intentos = [dict(base, **{"$select": ",".join(SELECCION)}), base]  # si un nombre cambió, sin selección
    for numero, parametros in enumerate(intentos):
        contenido, info = pedir(direccion + "?" + urlencode(parametros), {}, registro, limite, vetados, False)
        if contenido is None:
            if info.get("http") == 400 and numero == 0:
                time.sleep(PAUSA)
                continue
            return {"resultado": "SIN DATOS", "http": info.get("http")}
        try:
            registros = json.loads(decodificar(contenido))
        except ValueError:
            raise NoEsElFichero("la API de la CFTC no respondió con JSON")
        if not isinstance(registros, list):
            raise NoEsElFichero("la API de la CFTC no respondió con una lista")
        nuevas, leidas, de_otra_base, claves_vistas = 0, 0, 0, []
        for registro_cftc in registros:
            if not isinstance(registro_cftc, dict):
                continue
            claves = {str(k).lower(): v for k, v in registro_cftc.items()}
            claves_vistas = claves_vistas or sorted(claves)
            mercado = MERCADOS_CFTC.get(str(claves.get("cftc_contract_market_code", "")).strip().upper())
            fecha = str(claves.get("report_date_as_yyyy_mm_dd", ""))[:10]
            if not mercado:
                continue
            tipo = str(claves.get("futonly_or_combined", "")).strip().lower()
            if tipo and tipo.startswith("comb") != bool(sufijo):  # un registro de la otra base no se mezcla
                de_otra_base += 1
                continue
            valores = {campo: entero(claves[nombre]) for campo, nombre in campos_de(list(claves)).items()}
            fila = fila_cot(fecha, mercado + sufijo, "CFTC", valores)
            leidas += fila is not None
            nuevas += asentar(tabla, fila)
        diagnostico["cftc_api" + sufijo.lower()] = {
            "registros": len(registros), "filas_leidas": leidas, "de_otra_base": de_otra_base, "desde": desde,
            "con_seleccion": numero == 0, "claves": claves_vistas[:60]}
        if registros and not leidas:
            raise NoEsElFichero("la API de la CFTC respondió, pero ningún registro trae los campos esperados")
        return {"resultado": "OK", "via": f"API de la CFTC ({base_del_informe})", "registros": len(registros),
                "informes_nuevos": nuevas}
    return {"resultado": "SIN DATOS", "http": 400}


def leer_pagina_cftc(texto):
    """El informe desagregado en texto: una fila «Positions» de once números por mercado."""
    plano = html.unescape(re.sub(r"<[^>]+>", " ", texto))
    cabecera = re.search(r"Positions as of\s+([A-Z][a-z]+ \d{1,2}, \d{4})", plano)
    if not cabecera:
        raise NoEsElFichero("la página de la CFTC no trae la fecha de las posiciones")
    fecha = datetime.strptime(cabecera.group(1), "%B %d, %Y").date().isoformat()
    filas = []
    for codigo, mercado in MERCADOS_CFTC.items():
        inicio = plano.find("#" + codigo)
        if inicio < 0:
            continue
        trozo = plano[inicio:inicio + 2500]
        abiertos = re.search(r"Open Interest is\s+([\d,]+)", trozo)
        posiciones = trozo.find("Positions")
        numeros = None
        if posiciones >= 0:
            for linea in trozo[posiciones:].splitlines()[1:8]:
                hallados = re.findall(r"-?\d[\d,]*", linea)
                if len(hallados) >= 11:
                    numeros = [entero(x) for x in hallados[:11]]
                    break
        if abiertos and numeros:
            valores = dict(zip(ORDEN_PAGINA, numeros))
            valores["abiertos"] = entero(abiertos.group(1))
            filas.append(fila_cot(fecha, mercado, "CFTC", valores))
    return fecha, [f for f in filas if f]


def traer_pagina_cftc(tabla, registro, limite, vetados, diagnostico):
    contenido, info = pedir(CFTC_PAGINA, {}, registro, limite, vetados, False)
    if contenido is None:
        return {"resultado": "SIN DATOS", "http": info.get("http")}
    fecha, filas = leer_pagina_cftc(decodificar(contenido))
    nuevas = sum(asentar(tabla, fila) for fila in filas)
    diagnostico["cftc_pagina"] = {"fecha": fecha, "mercados": [f["mercado"] for f in filas]}
    if not filas:
        raise NoEsElFichero("la página de la CFTC no trae ninguno de los tres mercados")
    return {"resultado": "OK", "via": "página de la CFTC (espejo: la última semana, solo futuros)", "fecha": fecha,
            "informes_nuevos": nuevas}


# ---------------------------------------------------------------------------------------------
# Precios: el Brent y el WTI al contado de la EIA, en su espejo público de GitHub
# ---------------------------------------------------------------------------------------------
def cargar_precios():
    precios = {}
    ruta = DATA / "corro_precios.csv"
    if not ruta.exists():
        return precios
    with open(ruta, newline="", encoding="utf-8") as entrada:
        for fila in csv.DictReader(entrada):
            if es_fecha(fila.get("fecha")):
                precios[fila["fecha"]] = {clave: decimal(fila.get(clave)) for clave in SERIES_PRECIOS}
    return precios


def guardar_precios(precios):
    DATA.mkdir(parents=True, exist_ok=True)
    fechas = sorted(f for f, v in precios.items() if any(x is not None for x in v.values()))[-FILAS_PRECIOS:]
    with open(DATA / "corro_precios.csv", "w", newline="", encoding="utf-8") as salida:
        escritor = csv.writer(salida)
        escritor.writerow(["fecha"] + list(SERIES_PRECIOS))
        for fecha in fechas:
            escritor.writerow([fecha] + ["" if precios[fecha].get(c) is None else precios[fecha][c]
                                         for c in SERIES_PRECIOS])


def leer_serie_csv(texto, columnas):
    """columnas: {clave: trozo que debe llevar el nombre de la columna}. Devuelve {clave: {fecha: valor}}."""
    lector = csv.reader(io.StringIO(texto))
    cabecera = [c.strip().upper() for c in next(lector, [])]
    indices = {clave: next((i for i, c in enumerate(cabecera) if i and trozo.upper() in c), None)
               for clave, trozo in columnas.items()}
    series = {clave: {} for clave in columnas}
    for campos in lector:
        if not campos or not es_fecha(campos[0].strip()[:10]):
            continue
        for clave, i in indices.items():
            valor = decimal(campos[i]) if i is not None and i < len(campos) else None
            if valor is not None:
                series[clave][campos[0].strip()[:10]] = valor
    return series, cabecera


def traer_precios(precios, registro, limite, vetados, diagnostico, hoy):
    desde = (hoy - timedelta(days=3 * 366)).isoformat()
    if precios:  # quince días de solape, por si la EIA corrige
        desde = (date.fromisoformat(max(precios)) - timedelta(days=15)).isoformat()
    obtenidas, vias, avisos, muestras = {clave: {} for clave in SERIES_PRECIOS}, {}, [], {}
    for numero, (clave, url) in enumerate(ESPEJO_EIA.items()):
        try:
            if numero:
                time.sleep(PAUSA)
            contenido, info = pedir(url, {}, registro, limite, vetados, False)
            if contenido is None:
                avisos.append(f"{clave}: HTTP {info.get('http')}")
                continue
            texto = decodificar(contenido)
            if parece_html(texto):
                raise NoEsElFichero("el espejo respondió con una página web")
            series, cabecera = leer_serie_csv(texto, {clave: "PRICE"})
            completa = series[clave]
            muestras[clave] = {"cabecera": cabecera, "valores": len(completa),
                               "ultima_fecha": max(completa) if completa else None}
            serie = {f: v for f, v in completa.items() if f >= desde}
            if not serie:
                avisos.append(f"{clave}: el fichero del espejo no trae precios desde {desde}")
                continue
            obtenidas[clave], vias[clave] = serie, VIA_PRECIOS
            retraso = (hoy - date.fromisoformat(max(serie))).days
            if retraso > RETRASO_MAXIMO:
                avisos.append(f"{clave}: el espejo lleva {retraso} días sin precio nuevo (último, {max(serie)})")
        except Exception as e:  # un precio no debe impedir el otro
            avisos.append(f"{clave}: {type(e).__name__}: {e}")
    diagnostico["precios"] = muestras
    for clave, serie in obtenidas.items():
        for fecha, valor in serie.items():
            precios.setdefault(fecha, {c: None for c in SERIES_PRECIOS})[clave] = valor
    ultimas = {clave: (max(serie) if serie else None) for clave, serie in obtenidas.items()}
    resultado = "OK" if all(obtenidas.values()) else "PARCIAL" if any(obtenidas.values()) else "SIN DATOS"
    return {"resultado": resultado, "vias": vias, "ultimas_fechas": ultimas, "avisos": avisos}


# ---------------------------------------------------------------------------------------------
# La lectura
# ---------------------------------------------------------------------------------------------
def serie_de(tabla, mercado):
    return [tabla[clave] for clave in sorted(tabla) if clave[1] == mercado]


def columna(precios, clave):
    return [(f, precios[f][clave]) for f in sorted(precios) if precios[f].get(clave) is not None]


def precio_en(serie, fecha, tolerancia=6):
    """El último precio conocido en esa fecha o hasta «tolerancia» días antes."""
    candidato = None
    for f, valor in serie:
        if f > fecha:
            break
        candidato = (f, valor)
    if candidato and (date.fromisoformat(fecha) - date.fromisoformat(candidato[0])).days <= tolerancia:
        return candidato
    return None


def percentil(valores, actual):
    return None if len(valores) < 26 else round(100 * sum(1 for v in valores if v <= actual) / len(valores))


def variacion(nuevo, viejo):
    return None if nuevo is None or not viejo else 100.0 * (nuevo / viejo - 1)


def lectura_del_aforo(var_precio, var_aforo):
    if var_aforo is None:
        return "SIN INFORME ANTERIOR"
    if var_precio is None:
        return "SIN PRECIO"
    if abs(var_aforo) < UMBRAL_PLANO:
        return "AFORO PLANO"
    if abs(var_precio) < UMBRAL_PLANO:
        return "PRECIO PLANO"
    if var_precio > 0:
        return "DINERO NUEVO QUE COMPRA" if var_aforo > 0 else "CIERRE DE VENDEDORES"
    return "DINERO NUEVO QUE VENDE" if var_aforo > 0 else "SALIDA DE COMPRADORES"


def leer_manos(tabla, precios):
    manos, aforo = {}, {}
    for mercado in sorted({m for _, m in tabla}):
        serie = serie_de(tabla, mercado)
        ultima = serie[-1]
        previa = serie[-2] if len(serie) > 1 else None
        hace4 = serie[-5] if len(serie) > 4 else None
        netos = [f["fondos_neto"] for f in serie[-52:]]
        manos[mercado] = {
            "nombre": nombre_de(mercado), "fuente": ultima["fuente"], "fecha": ultima["fecha"],
            "informes": len(serie), "fondos_largo": ultima["fondos_largo"], "fondos_corto": ultima["fondos_corto"],
            "fondos_neto": ultima["fondos_neto"], "fondos_dif": ultima.get("fondos_dif"),
            "fondos_n_largo": ultima.get("fondos_n_largo"), "fondos_n_corto": ultima.get("fondos_n_corto"),
            "abiertos": ultima["abiertos"],
            "neto_pct_abiertos": redondo(100.0 * ultima["fondos_neto"] / ultima["abiertos"]) if ultima["abiertos"] else None,
            "cambio_1_informe": ultima["fondos_neto"] - previa["fondos_neto"] if previa else None,
            "cambio_4_informes": ultima["fondos_neto"] - hace4["fondos_neto"] if hace4 else None,
            "percentil_52_informes": percentil(netos, ultima["fondos_neto"]),
        }
        clave_precio = PRECIO_DE.get(base_de(mercado))
        if not clave_precio or mercado.endswith("_OPC"):  # la regla del aforo es de futuros; el de opciones va aparte
            continue
        var_aforo = variacion(ultima["abiertos"], previa["abiertos"]) if previa else None
        var_precio, p1, p0 = None, None, None
        if previa:
            serie_precio = columna(precios, clave_precio)
            p1, p0 = precio_en(serie_precio, ultima["fecha"]), precio_en(serie_precio, previa["fecha"])
            if p1 and p0:
                var_precio = variacion(p1[1], p0[1])
        aforo[mercado] = {
            "nombre": nombre_de(mercado), "fecha": ultima["fecha"],
            "fecha_anterior": previa["fecha"] if previa else None, "abiertos": ultima["abiertos"],
            "cambio_abiertos": ultima["abiertos"] - previa["abiertos"] if previa else None,
            "cambio_abiertos_pct": redondo(var_aforo), "precio": clave_precio,
            "precio_fecha": p1[0] if p1 else None, "cambio_precio_pct": redondo(var_precio),
            "lectura": lectura_del_aforo(var_precio, var_aforo),
        }
    return manos, aforo


def sumar_manos(tabla):
    """Las Manos, enteras: el neto de los fondos en los tres mercados de crudo de la CFTC, sumado en
    sus dos bases, y la diferencia entre ambas, que es la delta neta de las opciones de los fondos."""
    lectura = {"nota": SIN_BRENT_DE_ICE}
    for clave, sufijo in (("solo_futuros", ""), ("con_opciones", "_OPC")):
        series = {nodo: serie_de(tabla, nodo + sufijo) for nodo in NODOS}
        series = {nodo: serie for nodo, serie in series.items() if serie}
        if not series:
            lectura[clave] = None
            continue
        referencia = max(serie[-1]["fecha"] for serie in series.values())
        partes = {nodo: serie[-1]["fondos_neto"] for nodo, serie in series.items() if serie[-1]["fecha"] == referencia}
        faltan = [nodo for nodo in NODOS if nodo not in partes]
        wti = sum(v for nodo, v in partes.items() if nodo.startswith("WTI"))
        brent = sum(v for nodo, v in partes.items() if nodo.startswith("BRENT"))
        lectura[clave] = {"fecha": referencia, "partes": partes, "faltan": faltan, "completo": not faltan,
                          "neto_wti": wti, "neto_brent_nymex": brent, "neto_agregado": wti + brent}
    deltas = {}
    for nodo in NODOS:
        futuros = {f["fecha"]: f for f in serie_de(tabla, nodo)}
        con_opciones = {f["fecha"]: f for f in serie_de(tabla, nodo + "_OPC")}
        comunes = sorted(set(futuros) & set(con_opciones))
        if not comunes:
            continue
        serie = [(d, con_opciones[d]["fondos_neto"] - futuros[d]["fondos_neto"],
                  con_opciones[d]["abiertos"] - futuros[d]["abiertos"]) for d in comunes]
        fecha, delta, aforo = serie[-1]
        grupos = {}
        for clave, nombre in GRUPOS:  # quién lleva la delta de las opciones, grupo a grupo
            lados = [fila.get(clave + lado) for fila in (con_opciones[fecha], futuros[fecha]) for lado in ("_largo", "_corto")]
            if all(v is not None for v in lados):
                grupos[nombre] = (lados[0] - lados[1]) - (lados[2] - lados[3])
        deltas[nodo] = {
            "nombre": NOMBRES.get(nodo, nodo), "fecha": fecha, "delta_de_opciones": delta,
            "cambio_1_informe": delta - serie[-2][1] if len(serie) > 1 else None,
            "cambio_4_informes": delta - serie[-5][1] if len(serie) > 4 else None,
            "percentil_52_informes": percentil([v for _, v, _ in serie[-52:]], delta),
            "delta_por_grupo": grupos or None,
            "aforo_de_opciones": aforo, "cambio_aforo_de_opciones": aforo - serie[-2][2] if len(serie) > 1 else None,
            "aforo_de_opciones_percentil_52_informes": percentil([a for _, _, a in serie[-52:]], aforo),
        }
    lectura["delta_de_opciones"] = deltas or None
    lectura["delta_de_opciones_nota"] = NOTA_DELTA
    lectura["aforo_de_opciones_nota"] = NOTA_AFORO_DE_OPCIONES
    return lectura


def realizada(serie, sesiones):
    """Volatilidad realizada, anualizada y en %, con los cambios diarios de las últimas «sesiones»."""
    if len(serie) <= sesiones or any(v <= 0 for _, v in serie[-sesiones - 1:]):
        return None
    cambios = [math.log(serie[i][1] / serie[i - 1][1]) for i in range(len(serie) - sesiones, len(serie))]
    return redondo(statistics.pstdev(cambios) * math.sqrt(252) * 100, 1)


def leer_miedo(precios):
    """El Precio del Miedo, la mitad que se puede guardar: lo que el precio se ha movido de verdad."""
    brent, wti = columna(precios, "brent"), columna(precios, "wti")
    lectura = {}
    if len(brent) > 21:
        lectura.update(realizada_21_sesiones=realizada(brent, 21), realizada_63_sesiones=realizada(brent, 63),
                       realizada_fecha=brent[-1][0], realizada_sobre="Brent al contado de la EIA")
    if len(wti) > 21:
        lectura.update(wti_realizada_21_sesiones=realizada(wti, 21), wti_realizada_63_sesiones=realizada(wti, 63),
                       wti_realizada_fecha=wti[-1][0])
    if lectura:
        lectura["implicita"] = SIN_OVX
    return lectura or None


def leer_brecha(precios):
    """El Brent al contado menos el WTI al contado, por fecha común: lo que vale de más el mismo
    barril al otro lado del Atlántico."""
    comunes = [(f, redondo(v["brent"] - v["wti"])) for f, v in sorted(precios.items())
               if v.get("brent") is not None and v.get("wti") is not None]
    if len(comunes) < 2:
        return None
    valores = [v for _, v in comunes]
    fecha, ultima = comunes[-1]
    return {"fecha": fecha, "brent": precios[fecha]["brent"], "wti": precios[fecha]["wti"], "brecha": ultima,
            "hace_5_sesiones": valores[-6] if len(valores) > 5 else None,
            "hace_21_sesiones": valores[-22] if len(valores) > 21 else None,
            "maximo_63_sesiones": max(valores[-63:]), "minimo_63_sesiones": min(valores[-63:]),
            "percentil_252_sesiones": percentil(valores[-252:], ultima),
            "nota": "Brent al contado menos WTI al contado (EIA), en dólares por barril, restados por fecha común"}


def leer_relojes(precios):
    brent = columna(precios, "brent")
    if len(brent) < RELOJES[0] + 2:
        return None
    valores = [v for _, v in brent]
    relojes, signos = {}, []
    for k in RELOJES:
        if len(valores) <= k:
            relojes[str(k)] = None
            continue
        referencia = valores[-1 - k]
        signo = 1 if valores[-1] > referencia else -1
        signos.append(signo)
        relojes[str(k)] = {
            "lado": "largo" if signo > 0 else "corto", "precio_de_referencia": referencia,
            "fecha_de_referencia": brent[-1 - k][0], "distancia_pct": redondo(variacion(valores[-1], referencia)),
            "umbral_de_las_5_sesiones_siguientes": valores[len(valores) - k:len(valores) - k + 5],
        }
    return {"sobre": "Brent al contado de la EIA (el futuro puede diferir)", "fecha": brent[-1][0],
            "precio": valores[-1], "relojes": relojes,
            "compuesto": redondo(sum(signos) / len(signos)) if signos else None,
            "naturaleza": "ESTIMACIÓN: réplica sencilla de los seguidores de tendencia, no un dato de mercado"}


def tabla_de_pulso(suma, aforo, miedo, relojes):
    filas = []
    if miedo and miedo.get("realizada_21_sesiones") is not None:
        larga = miedo.get("realizada_63_sesiones")
        filas.append({"pieza": "El Precio del Miedo", "fecha": miedo["realizada_fecha"],
                      "dato": f"volatilidad realizada del Brent al contado: {miedo['realizada_21_sesiones']} % en 21 sesiones"
                              + ("" if larga is None else f" y {larga} % en 63") + "; " + SIN_OVX,
                      "via": "cálculo propio con el precio de la EIA"})
    else:
        filas.append({"pieza": "El Precio del Miedo", "dato": None, "fecha": None, "via": "SIN PULSO"})
    for pieza in ("El Sesgo", "La Cola Derecha"):
        filas.append({"pieza": pieza, "dato": None, "fecha": None, "via": "SIN PULSO PROPIO: " + SIN_OPCIONES})
    delta = ((suma or {}).get("delta_de_opciones") or {}).get("WTI_NYMEX")
    if delta:
        cambio = "" if delta["cambio_1_informe"] is None else f" ({delta['cambio_1_informe']:+d} en la semana)"
        filas.append({"pieza": "La Delta de las Opciones", "fecha": delta["fecha"],
                      "dato": f"WTI de Nueva York: {delta['delta_de_opciones']:+d} contratos{cambio}",
                      "via": "CFTC, resta de sus dos informes"})
    else:
        filas.append({"pieza": "La Delta de las Opciones", "dato": None, "fecha": None, "via": "SIN PULSO"})
    bases = [(nombre, (suma or {}).get(clave)) for nombre, clave in (("solo futuros", "solo_futuros"),
                                                                     ("con opciones", "con_opciones"))]
    if any(b for _, b in bases):
        dato = "; ".join(f"{nombre} {b['neto_agregado']:+d}" + ("" if b["completo"] else " (incompleto)")
                         for nombre, b in bases if b)
        filas.append({"pieza": "Las Manos, enteras", "fecha": max(b["fecha"] for _, b in bases if b),
                      "dato": f"neto de los fondos en el crudo de la CFTC: {dato}; " + SIN_BRENT_DE_ICE,
                      "via": "CFTC"})
    else:
        filas.append({"pieza": "Las Manos, enteras", "dato": None, "fecha": None, "via": "SIN PULSO"})
    if relojes:
        lados = ", ".join(f"{k}: {v['lado']}" for k, v in relojes["relojes"].items() if v)
        filas.append({"pieza": "Los Autómatas (Los Cuatro Relojes)", "dato": lados, "fecha": relojes["fecha"],
                      "via": "ESTIMACIÓN propia sobre el Brent al contado de la EIA"})
    else:
        filas.append({"pieza": "Los Autómatas (Los Cuatro Relojes)", "dato": None, "fecha": None, "via": "SIN PULSO"})
    ancla = aforo.get("WTI_NYMEX")
    if ancla and ancla["cambio_abiertos"] is not None:
        filas.append({"pieza": "El Aforo (semanal)", "fecha": ancla["fecha"],
                      "dato": f"{ancla['nombre']}: {ancla['abiertos']} contratos, {ancla['cambio_abiertos']:+d} "
                              f"en la semana → {ancla['lectura']}",
                      "via": "CFTC, con el precio de la EIA"})
    else:
        filas.append({"pieza": "El Aforo (semanal)", "dato": None, "fecha": None, "via": "SIN PULSO"})
    return filas


def resumir(tabla, precios, ejecucion):
    manos, aforo = leer_manos(tabla, precios)
    suma = sumar_manos(tabla) if tabla else None
    miedo, relojes = leer_miedo(precios), leer_relojes(precios)
    return {"actualizado_utc": ejecucion, "version": VERSION, "unidades": "contratos de 1.000 barriles; precios en dólares",
            "manos": manos, "manos_enteras": suma, "aforo": aforo, "miedo": miedo,
            "brecha_brent_wti": leer_brecha(precios), "relojes": relojes,
            "opciones": {"estado": "SIN PRECIO", "motivo": SIN_OPCIONES},
            "derechos": "CFTC y EIA: dominio público de EE. UU.; precios de la EIA por el espejo datasets/oil-prices (PDDL 1.0)",
            "tabla_de_pulso": tabla_de_pulso(suma, aforo, miedo, relojes)}


# ---------------------------------------------------------------------------------------------
def main(hasta=None, hoy=None):
    """hasta: instante (time.monotonic) en que debe haber terminado, para no alargar la ejecución
    entera del Mensajero; si queda poco, no empieza. hoy: solo para las pruebas."""
    DATA.mkdir(parents=True, exist_ok=True)
    hoy = hoy or datetime.now(timezone.utc).date()
    estado = {"ejecucion_utc": ahora(), "agente": AGENTE, "version": VERSION, "peticiones": []}
    limite = time.monotonic() + PRESUPUESTO
    if hasta is not None:
        limite = min(limite, hasta)
    if limite - time.monotonic() < MARGEN_MINIMO:
        estado["resultado"] = "SIN TIEMPO"
        estado["nota"] = "la ejecución del Mensajero ya había gastado su tiempo; se vuelve a intentar en la siguiente"
        guardar_json("corro_estado.json", estado)
        print(json.dumps({k: v for k, v in estado.items() if k != "peticiones"}, ensure_ascii=False))
        return 0
    tabla, precios = cargar_cot(), cargar_precios()
    diagnostico, vetados = {}, {}
    registro = estado["peticiones"]

    def intentar(nombre, funcion, *argumentos):
        try:
            estado[nombre] = funcion(*argumentos)
        except Rechazo as e:
            estado[nombre] = {"resultado": "RECHAZO", "motivo": str(e)}
        except NoEsElFichero as e:
            estado[nombre] = {"resultado": "NO ES EL FICHERO", "motivo": str(e)}
        except Exception as e:  # nada de lo que pase en una fuente toca a las demás
            estado[nombre] = {"resultado": "ERROR", "error": f"{type(e).__name__}: {e}"}
        return estado[nombre].get("resultado") == "OK"

    buenos = []
    for numero, (direccion, sufijo, base) in enumerate(CFTC_APIS):
        if numero:
            time.sleep(PAUSA)
        nombre = "cftc" + sufijo.lower()
        bien = intentar(nombre, traer_cftc, tabla, registro, limite, vetados, diagnostico, direccion, sufijo, base)
        if not bien and not sufijo:  # el espejo: otra dirección de la propia CFTC, la última semana de futuros
            time.sleep(PAUSA)
            estado["cftc_api"] = estado["cftc"]
            bien = intentar("cftc", traer_pagina_cftc, tabla, registro, limite, vetados, diagnostico)
        buenos.append(bien)
    time.sleep(PAUSA)
    intentar("precios", traer_precios, precios, registro, limite, vetados, diagnostico, hoy)
    buenos.append(estado["precios"].get("resultado") in ("OK", "PARCIAL"))
    try:
        if tabla:
            guardar_cot(tabla)
        if precios:
            guardar_precios(precios)
        if tabla or precios:
            guardar_json("corro_resumen.json", resumir(tabla, precios, estado["ejecucion_utc"]))
    except Exception as e:
        estado["error_al_guardar"] = f"{type(e).__name__}: {e}"
    estado["opciones"] = {"resultado": "SIN PRECIO", "motivo": SIN_OPCIONES}
    estado["resultado"] = "OK" if all(buenos) else "PARCIAL" if any(buenos) else "SIN DATOS"
    estado["informes_guardados"] = len(tabla)
    guardar_json("corro_diagnostico.json", diagnostico | {"actualizado_utc": estado["ejecucion_utc"]})
    guardar_json("corro_estado.json", estado)
    print(json.dumps({k: v for k, v in estado.items() if k != "peticiones"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
