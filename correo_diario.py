"""Mensajero · El Correo Diario y La Sirena: un solo fichero al día con las series públicas que las
reglas leen, ya medidas, y un aviso por correo cuando algo se sale de lo corriente.

Qué trae (el porqué de cada pieza, en el README, sección 5):
- EL CORRO GENERAL: las posiciones de los fondos en diez mercados, del informe semanal de la CFTC, el
  regulador de derivados de EE. UU. (S&P 500, VIX, bonos a dos y a diez años, euro, yen y franco
  suizo, del informe de futuros financieros; oro, plata y cobre, del desagregado). El crudo lo lleva
  corro_brent.py. Una posición extrema, sola, es una lectura: solo cuenta acompañada del precio.
- EL APETITO Y EL VIENTO DE CARA: la prima excedente del bono (EBP), con la probabilidad de recesión
  que la Junta de la Reserva Federal deduce de ella, y su índice FCI-G de condiciones financieras.
- EL EMBALSE: el balance semanal de la Reserva Federal (H.4.1), la cuenta y las subastas del Tesoro y
  los tipos a un día y el repo inverso de la Fed de Nueva York.
- EL ESTRÉS: el índice de tensión financiera de la OFR, con sus familias y regiones.
- EL CATALEJO: cuánto se movió cada serie en la semana medido en lo que suele moverse (su historia de
  tres años), las diez mayores sorpresas, los máximos y mínimos de un año y las parejas separadas.
- LA TABLA DE PULSO: los días que lleva cada fuente sin dato nuevo.
- LA SIRENA (sirena.py): si algo de lo anterior salta, abre un aviso en este repositorio y GitHub lo
  envía por correo a su dueño. Como mucho uno por ejecución, y solo con lo nuevo.

Lo que NO hace: no decide nada. Todo son lecturas estadísticas sobre datos públicos; ningún umbral
de ninguna cartera vive aquí. Tampoco trae precios de bolsa ni de futuros, ni nada de FRED, de ICE,
de CME o de Cboe, cuyas condiciones no dejan archivar o automatizar; eso se lee en sesión.

Ética, la misma del resto del Mensajero: se identifica con su nombre; espera entre peticiones; pide
solo lo que le falta y pregunta antes si el fichero cambió; y si un sitio rechaza la descarga (401,
403, 407, 429, 451) o responde con algo que no es el fichero, no insiste ni vuelve a ese sitio en
la misma ejecución. Reintenta una vez solo ante fallos de red o del servidor (5xx). Lo llama
descargar_acm.py al final, con el reloj de toda la ejecución. Usa solo la biblioteca estándar.

Archivos que produce (en data/): correo_diario.json, EL fichero del día (pulso, series medidas,
catalejo, manos y subastas); la historia, una fila por serie y fecha, en correo_cot.csv,
correo_junta.csv, correo_h41.csv, correo_tesoro.csv, correo_nyfed.csv y correo_ofr.csv, y las
subastas en correo_subastas.csv; y correo_estado.json, correo_diagnostico.json y correo_fuentes.json
(resultado de la ejecución, muestras de cada fuente y huella de cada fichero).

Fuentes: CFTC, Junta de la Reserva Federal, Tesoro de EE. UU. (Fiscal Data), Fed de Nueva York
(Markets Data API) y Office of Financial Research. Sus derechos y las condiciones de uso leídas
antes de entrar (24-dic-2026), en el README, sección 5.

Versión 1.0.1 (24-dic-2026). La 1.0, del mismo día, leyó bien todas las fuentes en su primera
ejecución salvo el H.4.1: contó como cifras las llamadas de nota de algunas filas y tomó por fecha
del informe la de un aviso. La 1.0.1 lee ese cuadro celda a celda, comprueba que sus cifras cuadran
y rehace su historia; además da pulso a las subastas y deja fuera de las sorpresas los contratos
abiertos, que caen en cada vencimiento trimestral.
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

AGENTE = "mensajero-fed/1.2 (+https://github.com/Dunedario/mensajero-fed)"
VERSION = "correo_diario v1.0.1 (24-dic-2026)"
LECTOR_H41 = "2"          # si cambia la manera de leer el H.4.1, su historia se rehace desde cero
DATA = Path(__file__).resolve().parent / "data"

DIRECCIONES = {
    "cftc_tff": "https://publicreporting.cftc.gov/resource/gpe5-46if.json",   # futuros financieros, solo futuros
    "cftc_des": "https://publicreporting.cftc.gov/resource/72hh-3qpy.json",   # desagregado, solo futuros
    "ebp": "https://www.federalreserve.gov/econres/notes/feds-notes/ebp_csv.csv",
    "fci_3a": "https://www.federalreserve.gov/econres/notes/feds-notes/fci_g_public_monthly_3yr.csv",
    "fci_1a": "https://www.federalreserve.gov/econres/notes/feds-notes/fci_g_public_monthly_1yr.csv",
    "h41": "https://www.federalreserve.gov/releases/h41/current/h41.htm",
    "h41_fecha": "https://www.federalreserve.gov/releases/h41/{fecha}/",
    "tesoro": "https://api.fiscaldata.treasury.gov/services/api/fiscal_service",
    "nyfed": "https://markets.newyorkfed.org/api",
    "ofr": "https://www.financialresearch.gov/financial-stress-index/data/fsi.csv",
}
PAUSA = 1.5               # segundos entre peticiones
PRESUPUESTO = 4 * 60      # segundos como máximo para todo el módulo
MARGEN_MINIMO = 25        # con menos segundos por delante, no empieza
ESPERA_RED = 30           # segundos de espera de cada conexión, como mucho
RECHAZOS = {401, 403, 407, 429, 451}
FALTAS = {"", ".", "NA", "N/A", "NAN", "ND", "#N/A", "NULL", "NONE", "-"}
DIAS_HISTORIA = 1530      # unos cuatro años: tres de vara y uno de margen
DIAS_VARA = 1096          # los tres años con que se mide «lo que suele moverse»
SEMANAS_H41_ATRAS = 12    # informes semanales que se recuperan la primera vez
H41_POR_EJECUCION = 6     # y los que se recuperan en cada ejecución siguiente, hasta completar la vara
SEMANAS_H41_VARA = 160    # tres años de informes
MESES = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9,
         "oct": 10, "nov": 11, "dec": 12}

GRUPOS = ("cot", "junta", "h41", "tesoro", "nyfed", "ofr")
CADENCIA = {"cot": "S", "junta": "M", "h41": "S", "tesoro": "D", "nyfed": "D", "ofr": "D"}
# días desde el último dato a partir de los cuales una serie va RETRASADA o está MUDA, según su cadencia
PULSO = {"D": (6, 14), "S": (16, 30), "M": (95, 130)}
FUENTE = {"cot": "CFTC, informe de posiciones de los operadores",
          "junta": "Junta de la Reserva Federal (EBP y FCI-G)",
          "h41": "Junta de la Reserva Federal, informe H.4.1",
          "tesoro": "Tesoro de EE. UU., Fiscal Data",
          "nyfed": "Fed de Nueva York, Markets Data API",
          "ofr": "Office of Financial Research, OFR Financial Stress Index"}
UNIDAD = {"cot": "contratos", "junta": "puntos porcentuales", "h41": "millones de dólares",
          "tesoro": "millones de dólares", "nyfed": "porcentaje (los volúmenes y el repo inverso, miles de millones de dólares)",
          "ofr": "índice (0 = tensión media)"}

MERCADOS_TFF = {"13874A": "SP500", "1170E1": "VIX", "042601": "UST2A", "043602": "UST10A",
                "099741": "EURO", "097741": "YEN", "092741": "FRANCO"}
MERCADOS_DES = {"088691": "ORO", "084691": "PLATA", "085692": "COBRE"}
NOMBRES = {"SP500": "futuro del S&P 500 (E-mini)", "VIX": "futuro del VIX, el índice del miedo",
           "UST2A": "bono del Tesoro a dos años", "UST10A": "bono del Tesoro a diez años",
           "EURO": "euro", "YEN": "yen", "FRANCO": "franco suizo", "ORO": "oro", "PLATA": "plata",
           "COBRE": "cobre"}
SELECCION_TFF = ["report_date_as_yyyy_mm_dd", "cftc_contract_market_code", "open_interest_all",
                 "dealer_positions_long_all", "dealer_positions_short_all", "asset_mgr_positions_long",
                 "asset_mgr_positions_short", "lev_money_positions_long", "lev_money_positions_short"]
SELECCION_DES = ["report_date_as_yyyy_mm_dd", "cftc_contract_market_code", "open_interest_all",
                 "prod_merc_positions_long", "prod_merc_positions_short", "swap_positions_long_all",
                 "swap__positions_short_all", "m_money_positions_long_all", "m_money_positions_short_all"]
PATRONES_COT = {campo: re.compile(patron) for campo, patron in {
    "abiertos": r"^open_interest(_all)?$",
    "fondos_largo": r"^(lev_money|m_money)_positions_long(_all)?$",
    "fondos_corto": r"^(lev_money|m_money)_positions_short(_all)?$",
    "gestores_largo": r"^asset_mgr_positions_long(_all)?$",
    "gestores_corto": r"^asset_mgr_positions_short(_all)?$",
    "intermediarios_largo": r"^dealer_positions_long(_all)?$",
    "intermediarios_corto": r"^dealer_positions_short(_all)?$",
    "productores_largo": r"^prod_merc_positions_long(_all)?$",
    "productores_corto": r"^prod_merc_positions_short(_all)?$",
    "permutas_largo": r"^swap_+positions_long(_all)?$",
    "permutas_corto": r"^swap_+positions_short(_all)?$",
}.items()}

# Filas del cuadro 1 del H.4.1: etiqueta en inglés tal como la imprime la Junta y nombre de la serie
FILAS_H41 = (
    ("reservas", r"Reserve balances with Federal Reserve Banks"),
    ("cuenta_del_tesoro", r"U\.S\. Treasury,? General Account"),
    ("repo_inverso", r"Reverse repurchase agreements"),
    ("repo_inverso_extranjero", r"Foreign official and international accounts"),
    ("valores_en_cartera", r"Securities held outright"),
    ("repo", r"Repurchase agreements"),
    ("credito_primario", r"Primary credit"),
    ("permutas_de_liquidez", r"Central bank liquidity swaps"),
    ("billetes", r"Currency in circulation"),
    ("total_que_aporta", r"Total factors supplying reserve funds"),
)
TIPOS_NYFED = {"SOFR": "sofr", "EFFR": "effr"}
COLUMNAS_OFR = (("fsi", r"^ofr_fsi$|^fsi$"), ("credito", r"^credit$"), ("valoracion_de_bolsa", r"^equity"),
                ("activos_refugio", r"^safe"), ("financiacion", r"^funding$"), ("volatilidad", r"^volatility$"),
                ("eeuu", r"^united_states$"), ("otras_avanzadas", r"^other_advanced"), ("emergentes", r"^emerging"))
CAMPOS_SUBASTA = ["fecha", "tipo", "plazo", "cusip", "cobertura", "rendimiento_alto", "parte_intermediarios",
                  "parte_indirectos", "importe_millones"]
CAMPOS_TESORO_SUBASTAS = ["record_date", "cusip", "security_type", "security_term", "original_security_term",
                          "inflation_index_security", "floating_rate", "auction_date",
                          "bid_to_cover_ratio", "high_yield", "offering_amt", "total_accepted", "comp_accepted",
                          "primary_dealer_accepted", "indirect_bidder_accepted", "direct_bidder_accepted"]
PRINCIPALES_H41 = ("reservas", "cuenta_del_tesoro", "repo_inverso", "valores_en_cartera", "billetes", "repo",
                   "permutas_de_liquidez", "credito_primario")
DESCRIPCION = {
    "abiertos": "contratos abiertos en el {m}", "fondos_neto": "posición neta de los fondos en el {m}",
    "fondos_largo": "contratos comprados por los fondos en el {m}", "fondos_corto": "contratos vendidos por los fondos en el {m}",
    "fondos_neto_pct_abiertos": "posición neta de los fondos en el {m}, en % de los contratos abiertos",
    "gestores_neto": "posición neta de los gestores de activos en el {m}",
    "intermediarios_neto": "posición neta de los intermediarios en el {m}",
    "comerciales_neto": "posición neta de productores y bancos de permutas en el {m}",
    "junta.ebp": "prima excedente del bono (EBP), el miedo de quien presta",
    "junta.probabilidad_de_recesion": "probabilidad de recesión a doce meses que la Junta deduce de la EBP",
    "junta.diferencial_gz": "diferencial de crédito de Gilchrist y Zakrajšek",
    "junta.fci_g_3a": "índice FCI-G a tres años: puntos de crecimiento que restan (+) o suman (−) las condiciones financieras",
    "junta.fci_g_1a": "índice FCI-G a un año",
    "h41.reservas": "reservas de los bancos en la Fed", "h41.cuenta_del_tesoro": "cuenta del Tesoro en la Fed (H.4.1)",
    "h41.repo_inverso": "repo inverso de la Fed, total", "h41.repo_inverso_extranjero": "repo inverso con bancos centrales extranjeros",
    "h41.valores_en_cartera": "cartera de valores de la Fed", "h41.repo": "repos de la Fed (préstamo de liquidez)",
    "h41.credito_primario": "crédito primario (la ventanilla de descuento)",
    "h41.permutas_de_liquidez": "permutas de dólares con otros bancos centrales",
    "h41.billetes": "billetes en circulación", "h41.total_que_aporta": "total de factores que aportan reservas",
    "tesoro.cuenta_general": "saldo diario de la cuenta del Tesoro",
    "nyfed.sofr": "SOFR, el tipo a un día con garantía", "nyfed.effr": "tipo efectivo de los fondos federales",
    "nyfed.sofr_volumen": "volumen del SOFR", "nyfed.effr_volumen": "volumen de los fondos federales",
    "nyfed.sofr_menos_effr_pb": "SOFR menos fondos federales, en puntos básicos (tensión en el mercado de repos)",
    "nyfed.repo_inverso": "repo inverso a un día de la Fed de Nueva York",
    "ofr.fsi": "índice de tensión financiera de la OFR", "ofr.credito": "tensión de la OFR: crédito",
    "ofr.valoracion_de_bolsa": "tensión de la OFR: valoración de la bolsa", "ofr.activos_refugio": "tensión de la OFR: activos refugio",
    "ofr.financiacion": "tensión de la OFR: financiación", "ofr.volatilidad": "tensión de la OFR: volatilidad",
    "ofr.eeuu": "tensión de la OFR: Estados Unidos", "ofr.otras_avanzadas": "tensión de la OFR: otras economías avanzadas",
    "ofr.emergentes": "tensión de la OFR: emergentes",
}
ETIQUETA_EXTREMO = (5.0, 95.0)   # percentiles de tres años que rotulan una posición como extrema
NOTA = ("Lecturas estadísticas sobre datos públicos: no son señales ni órdenes. Una posición extrema, sola, "
        "es una lectura; solo cuenta acompañada del precio, que no vive en este repositorio.")


class Rechazo(Exception):
    pass


class NoEsElFichero(Exception):
    pass


def ahora():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def guardar_json(nombre, contenido):
    DATA.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(contenido, ensure_ascii=False, indent=1, default=str)
    (DATA / nombre).write_text(texto + "\n", encoding="utf-8")


def cargar_json(nombre, defecto):
    try:
        contenido = json.loads((DATA / nombre).read_text(encoding="utf-8"))
        return contenido if isinstance(contenido, type(defecto)) else defecto
    except (OSError, ValueError):
        return defecto


def redondo(valor, cifras=3):
    return None if valor is None else round(float(valor), cifras)


def decimal(valor):
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return float(valor) if math.isfinite(valor) else None
    texto = str(valor).strip().replace("\u00a0", "").replace(",", "").replace("%", "").replace("$", "")
    if texto.upper() in FALTAS:
        return None
    try:
        numero = float(texto)
    except ValueError:
        return None
    return numero if math.isfinite(numero) else None


def fecha_iso(texto):
    """Lee una fecha escrita de las maneras en que la escriben estas fuentes y la devuelve AAAA-MM-DD."""
    t = str(texto or "").strip().strip('"')
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        a, mes, dia = (int(x) for x in m.groups())
    else:
        m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", t)
        if m:
            mes, dia, a = (int(x) for x in m.groups())
        else:
            m = re.match(r"^(\d{4})[-/](\d{1,2})$", t)
            if m:
                a, mes, dia = int(m.group(1)), int(m.group(2)), 1
            else:
                m = re.match(r"^(\d{4})(\d{2})(\d{2})$", t)
                if m:
                    a, mes, dia = (int(x) for x in m.groups())
                else:
                    m = re.match(r"^([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})", t)
                    if m and m.group(1).lower() in MESES:
                        mes, dia, a = MESES[m.group(1).lower()], int(m.group(2)), int(m.group(3))
                    else:
                        m = re.match(r"^([A-Za-z]{3})[a-z]*[-\s](\d{4})$", t)
                        if m and m.group(1).lower() in MESES:
                            mes, dia, a = MESES[m.group(1).lower()], 1, int(m.group(2))
                        else:
                            return None
    try:
        return date(a, mes, dia).isoformat()
    except ValueError:
        return None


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


def nombre_de(serie):
    """El nombre de una serie en palabras corrientes."""
    partes = serie.split(".")
    if partes[0] == "cot" and len(partes) == 3 and partes[2] in DESCRIPCION:
        return DESCRIPCION[partes[2]].format(m=NOMBRES.get(partes[1], partes[1]))
    if partes[0] == "h41" and len(partes) == 3:
        return DESCRIPCION.get("h41." + partes[1], serie) + (", nivel del miércoles" if partes[2] == "miercoles" else ", media de la semana")
    return DESCRIPCION.get(serie, serie)


def llano(nombre):
    return re.sub(r"[^a-z0-9]+", "_", str(nombre).strip().lower()).strip("_")


# ---------------------------------------------------------------------------------------------
# Descarga educada
# ---------------------------------------------------------------------------------------------
class Cartero:
    """Lleva el reloj, la lista de sitios que han rechazado y el registro de peticiones."""

    def __init__(self, limite, fuentes):
        self.limite, self.fuentes = limite, fuentes
        self.vetados, self.registro, self.ultimo = {}, [], {}

    def pedir(self, url, condicional=False):
        """Devuelve (contenido, info). contenido es None si el fichero no cambió (304), si no existe
        (4xx que no es rechazo), si la red falla dos veces, si no queda tiempo o si el sitio ya
        rechazó en esta ejecución. Ante un rechazo lanza Rechazo y veta el sitio."""
        sitio = urlparse(url).netloc
        if sitio in self.vetados:
            self.registro.append({"url": url, "http": "no pedido", "motivo": self.vetados[sitio]})
            return None, {"http": "no pedido"}
        espera = PAUSA - (time.monotonic() - self.ultimo.get(sitio, -1e9))
        if espera > 0:
            time.sleep(espera)
        cabeceras = {"User-Agent": AGENTE, "Accept": "*/*"}
        previo = self.fuentes.get(url, {})
        if condicional and previo.get("version") == VERSION:
            if previo.get("etag"):
                cabeceras["If-None-Match"] = previo["etag"]
            if previo.get("last_modified"):
                cabeceras["If-Modified-Since"] = previo["last_modified"]
        avisos = []
        for intento in range(2):
            if time.monotonic() > self.limite:
                avisos.append("sin tiempo")
                break
            self.ultimo[sitio] = time.monotonic()
            try:   # ninguna conexión espera más de lo que le queda al módulo
                espera_red = max(5, min(ESPERA_RED, self.limite - time.monotonic()))
                with urlopen(Request(url, headers=cabeceras), timeout=espera_red) as respuesta:
                    contenido = respuesta.read()
                    info = {"url": url, "http": respuesta.status, "bytes": len(contenido),
                            "tipo": respuesta.headers.get("Content-Type", ""),
                            "etag": respuesta.headers.get("ETag"),
                            "last_modified": respuesta.headers.get("Last-Modified"),
                            "sha256": hashlib.sha256(contenido).hexdigest()}
                self.registro.append(info)
                if condicional and previo.get("sha256") == info["sha256"] and previo.get("version") == VERSION:
                    info["sin_cambios"] = True
                return contenido, info
            except HTTPError as e:
                if e.code == 304:
                    self.registro.append({"url": url, "http": 304})
                    return None, {"http": 304}
                if e.code in RECHAZOS:
                    self.registro.append({"url": url, "http": e.code})
                    self.vetados[sitio] = f"rechazó con HTTP {e.code}"
                    raise Rechazo(f"HTTP {e.code} en {sitio}")
                if e.code < 500:
                    self.registro.append({"url": url, "http": e.code})
                    return None, {"http": e.code}
                avisos.append(f"HTTP {e.code}")
            except (URLError, OSError) as e:
                avisos.append(f"{type(e).__name__}: {getattr(e, 'reason', e)}")
            if intento == 0:
                time.sleep(PAUSA * 3)
        self.registro.append({"url": url, "http": "; ".join(avisos) or "fallo"})
        if avisos and avisos[-1] != "sin tiempo":   # un sitio que no responde no se vuelve a llamar en esta ejecución
            self.vetados[sitio] = "no respondió: " + avisos[-1][:80]
        return None, {"http": None, "avisos": avisos}

    def recordar(self, url, info):
        """Guarda la huella de un fichero ya leído con éxito, para preguntar la próxima vez si cambió."""
        self.fuentes[url] = {k: info.get(k) for k in ("etag", "last_modified", "sha256")} | {
            "version": VERSION, "visto_utc": ahora()}


# ---------------------------------------------------------------------------------------------
# La historia: una fila por serie y fecha
# ---------------------------------------------------------------------------------------------
def cargar_grupo(grupo):
    """{serie: {fecha: valor}} leído de data/correo_<grupo>.csv."""
    series = {}
    try:
        with open(DATA / f"correo_{grupo}.csv", newline="", encoding="utf-8") as f:
            for fila in csv.DictReader(f):
                valor, fecha = decimal(fila.get("valor")), fecha_iso(fila.get("fecha"))
                if valor is not None and fecha and fila.get("serie"):
                    series.setdefault(fila["serie"], {})[fecha] = valor
    except OSError:
        pass
    return series


def guardar_grupo(grupo, series, hoy):
    corte = (hoy - timedelta(days=DIAS_HISTORIA)).isoformat() if CADENCIA[grupo] == "D" else "0000"
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / f"correo_{grupo}.csv", "w", newline="", encoding="utf-8") as f:
        escritor = csv.writer(f, lineterminator="\n")
        escritor.writerow(["serie", "fecha", "valor"])
        for serie in sorted(series):
            for fecha in sorted(series[serie]):
                if fecha >= corte:
                    escritor.writerow([serie, fecha, texto_de(series[serie][fecha])])


def texto_de(valor):
    if abs(valor - round(valor)) < 1e-9:
        return str(int(round(valor)))
    return f"{valor:.6f}".rstrip("0").rstrip(".")


def asentar(series, serie, fecha, valor):
    """Anota un dato y dice si es nuevo o corrige al que había."""
    if fecha is None or valor is None:
        return 0
    anterior = series.setdefault(serie, {}).get(fecha)
    series[serie][fecha] = valor
    return int(anterior is None or abs(anterior - valor) > 1e-9)


def ultima_fecha(series, prefijo=""):
    fechas = [max(puntos) for serie, puntos in series.items() if puntos and serie.startswith(prefijo)]
    return max(fechas) if fechas else None


def leer_tabla_csv(texto):
    """Devuelve (cabecera, filas) de un CSV con o sin líneas de presentación delante: la cabecera es
    la fila que precede a la primera cuya primera celda es una fecha."""
    filas = [fila for fila in csv.reader(io.StringIO(texto)) if any(celda.strip() for celda in fila)]
    for i in range(1, len(filas)):
        if fecha_iso(filas[i][0]) and not fecha_iso(filas[i - 1][0]) and len(filas[i - 1]) >= 2:
            return [llano(c) for c in filas[i - 1]], filas[i:]
    raise NoEsElFichero("no se encuentra una cabecera seguida de filas con fecha")


# ---------------------------------------------------------------------------------------------
# Las fuentes
# ---------------------------------------------------------------------------------------------
def traer_cot(cartero, series, diagnostico, hoy, clave, mercados, seleccion):
    propias = [max(puntos) for serie, puntos in series.items()
               if puntos and serie.split(".")[1] in mercados.values()]
    desde = (hoy - timedelta(days=DIAS_HISTORIA)).isoformat()
    if propias:   # tres semanas de solape, por si la CFTC corrige un informe
        desde = (date.fromisoformat(min(propias)) - timedelta(days=21)).isoformat()
    codigos = ",".join(f"'{codigo}'" for codigo in mercados)
    base = {"$where": f"cftc_contract_market_code in({codigos}) AND report_date_as_yyyy_mm_dd > '{desde}T00:00:00.000'",
            "$order": "report_date_as_yyyy_mm_dd", "$limit": "8000"}
    for numero, parametros in enumerate([dict(base, **{"$select": ",".join(seleccion)}), base]):
        contenido, info = cartero.pedir(DIRECCIONES[clave] + "?" + urlencode(parametros))
        if contenido is None:
            if info.get("http") == 400 and numero == 0:   # si un nombre de campo cambió, sin selección
                continue
            return {"resultado": "SIN DATOS", "http": info.get("http")}
        try:
            registros = json.loads(decodificar(contenido))
        except ValueError:
            raise NoEsElFichero("la API de la CFTC no respondió con JSON")
        if not isinstance(registros, list):
            raise NoEsElFichero("la API de la CFTC no respondió con una lista")
        nuevos, leidos, claves_vistas = 0, 0, []
        for registro in registros:
            if not isinstance(registro, dict):
                continue
            claves = {str(k).lower(): v for k, v in registro.items()}
            claves_vistas = claves_vistas or sorted(claves)
            mercado = mercados.get(str(claves.get("cftc_contract_market_code", "")).strip().upper())
            fecha = fecha_iso(claves.get("report_date_as_yyyy_mm_dd"))
            if not mercado or not fecha:
                continue
            v = {}
            for campo, patron in PATRONES_COT.items():
                for nombre in claves:
                    if patron.match(nombre):
                        v[campo] = decimal(claves[nombre])
                        break
            if v.get("abiertos") is None or v.get("fondos_largo") is None or v.get("fondos_corto") is None:
                continue
            leidos += 1
            raiz = f"cot.{mercado}."
            nuevos += asentar(series, raiz + "abiertos", fecha, v["abiertos"])
            asentar(series, raiz + "fondos_largo", fecha, v["fondos_largo"])
            asentar(series, raiz + "fondos_corto", fecha, v["fondos_corto"])
            if v.get("gestores_largo") is not None and v.get("gestores_corto") is not None:
                asentar(series, raiz + "gestores_neto", fecha, v["gestores_largo"] - v["gestores_corto"])
            if v.get("intermediarios_largo") is not None and v.get("intermediarios_corto") is not None:
                asentar(series, raiz + "intermediarios_neto", fecha,
                        v["intermediarios_largo"] - v["intermediarios_corto"])
            comerciales = [v.get(c) for c in ("productores_largo", "productores_corto", "permutas_largo", "permutas_corto")]
            if all(x is not None for x in comerciales):
                asentar(series, raiz + "comerciales_neto", fecha,
                        comerciales[0] - comerciales[1] + comerciales[2] - comerciales[3])
        diagnostico[clave] = {"registros": len(registros), "leidos": leidos, "desde": desde,
                              "con_seleccion": numero == 0, "claves": claves_vistas[:40]}
        if registros and not leidos:
            raise NoEsElFichero("la CFTC respondió, pero ningún registro trae los campos esperados")
        return {"resultado": "OK", "registros": len(registros), "informes_nuevos": nuevos}
    return {"resultado": "SIN DATOS", "http": 400}


def traer_csv_fechado(cartero, series, diagnostico, clave, columnas, prefijo):
    """Un CSV con la fecha en la primera columna. columnas: pares (nombre de la serie, patrón de la
    cabecera); si ningún patrón casa y solo se pide una serie, se toma la segunda columna."""
    contenido, info = cartero.pedir(DIRECCIONES[clave], condicional=True)
    if contenido is None:
        return {"resultado": "SIN CAMBIOS" if info.get("http") == 304 else "SIN DATOS", "http": info.get("http")}
    texto = decodificar(contenido)
    if parece_html(texto):
        raise NoEsElFichero("llegó una página web y no el fichero")
    cabecera, filas = leer_tabla_csv(texto)
    indices = {}
    for nombre, patron in columnas:
        for i, celda in enumerate(cabecera[1:], start=1):
            if re.search(patron, celda) and i not in indices.values():
                indices[nombre] = i
                break
    if not indices and len(columnas) == 1 and len(cabecera) >= 2:
        indices[columnas[0][0]] = 1
    diagnostico[clave] = {"cabecera": cabecera[:14], "filas": len(filas), "columnas_leidas": indices,
                          "ultima_fila": filas[-1][:6] if filas else None}
    if not indices:
        raise NoEsElFichero("ninguna columna casa con las esperadas: " + ", ".join(cabecera[:10]))
    nuevos = 0
    for fila in filas:
        fecha = fecha_iso(fila[0])
        for nombre, i in indices.items():
            if fecha and i < len(fila):
                nuevos += asentar(series, prefijo + nombre, fecha, decimal(fila[i]))
    cartero.recordar(DIRECCIONES[clave], info)
    return {"resultado": "OK", "filas": len(filas), "datos_nuevos": nuevos,
            "sin_cambios_en_el_fichero": bool(info.get("sin_cambios"))}


def texto_de_celda(celda):
    sin_notas = re.sub(r"(?is)<(script|style|sup)\b.*?</\1>", " ", celda)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", sin_notas)).replace("\u00a0", " ")).strip()


def numeros_de(celdas):
    """Las cifras de una fila, con su signo, venga este pegado a la cifra o en la celda de al lado."""
    numeros, signo = [], 1
    for celda in celdas:
        t = celda.replace(" ", "")
        if t in ("+", "-", "\u2212", "\u2013"):
            signo = 1 if t == "+" else -1
            continue
        m = re.fullmatch(r"([+\-\u2212\u2013]?)(\d{1,3}(?:,\d{3})+|\d+)", t)
        if m:
            propio = -1 if m.group(1) and m.group(1) != "+" else 1
            numeros.append(signo * propio * float(m.group(2).replace(",", "")))
        signo = 1
    return numeros


def leer_h41(texto, hoy):
    """Del cuadro 1 del H.4.1 saca, de cada fila, la media de la semana (la primera cifra) y el nivel
    del miércoles (la última). Lee la tabla celda a celda: la etiqueta va en la primera, con su
    llamada de nota, y las cifras en las demás. Devuelve (miércoles, datos, muestra)."""
    filas = []
    for m in re.finditer(r"(?is)<tr\b[^>]*>(.*?)</tr>", texto):
        celdas = [texto_de_celda(c) for c in re.findall(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]>", m.group(1))]
        if celdas:
            filas.append((celdas, m.group(0)))
    miercoles, datos, muestra = None, {}, {}
    for celdas, _ in filas:           # la fecha, de la cabecera del cuadro: «Wednesday Dec 16, 2026»
        for celda in celdas:
            m = re.search(r"Wednesday,? ?([A-Z][a-z]{2}[a-z]*\.? \d{1,2}, \d{4})", celda)
            if m and miercoles is None:
                miercoles = fecha_iso(m.group(1))
        if miercoles:
            break
    for nombre, etiqueta in FILAS_H41:
        for celdas, cruda in filas:
            rotulo = re.sub(r"[\s(]*\d{1,2}\)?$", "", celdas[0]).strip()      # fuera la llamada de nota
            if re.fullmatch(etiqueta, rotulo):
                numeros = numeros_de(celdas[1:])
                if len(numeros) >= 2:
                    datos[nombre] = (numeros[0], numeros[-1])
                    if nombre in ("reservas", "valores_en_cartera"):
                        muestra[nombre] = re.sub(r"\s+", " ", cruda)[:500]
                    break
    muestra["cabecera"] = [" | ".join(c)[:200] for c, _ in filas[:6]]
    if not miercoles or date.fromisoformat(miercoles).weekday() != 2 or date.fromisoformat(miercoles) > hoy:
        raise NoEsElFichero(f"no se encuentra la fecha del miércoles del informe (leído: {miercoles})")
    reservas = datos.get("reservas", (0, 0))[1]
    if not 2e5 <= reservas <= 2e7 or datos.get("total_que_aporta", (0, 1e9))[1] < reservas \
            or not 1e6 <= datos.get("valores_en_cartera", (0, 2e6))[1] <= 2e7:
        raise NoEsElFichero(f"las cifras del cuadro no cuadran (reservas: {reservas})")
    return miercoles, datos, muestra


def traer_h41(cartero, series, diagnostico, hoy):
    """El informe corriente y, poco a poco, los de las semanas que faltan hasta tener tres años: salen
    los jueves (el viernes, si el jueves es fiesta). La semana sin informe se anota y no se repite."""
    conocidos = set(series.get("h41.reservas.miercoles", {}))
    sin_informe = set(cartero.fuentes.get("h41_sin_informe", {}).get("jueves", []))
    jueves = hoy - timedelta(days=(hoy.weekday() - 3) % 7)
    pendientes = [j for j in (jueves - timedelta(weeks=n) for n in range(1, SEMANAS_H41_VARA + 1))
                  if (j - timedelta(days=1)).isoformat() not in conocidos and j.isoformat() not in sin_informe]
    cola = [(DIRECCIONES["h41"], None)] + [(DIRECCIONES["h41_fecha"].format(fecha=j.strftime("%Y%m%d")), j)
                                           for j in pendientes[:H41_POR_EJECUCION if conocidos else SEMANAS_H41_ATRAS]]
    leidos, nuevos, fallos = 0, 0, []
    for direccion, dia in cola:
        contenido, info = cartero.pedir(direccion)
        if contenido is None and info.get("http") == 404:
            if dia is None:        # la dirección de siempre no responde: se prueba su carpeta
                contenido, info = cartero.pedir(direccion.rsplit("/", 1)[0] + "/")
            else:                  # jueves festivo: el informe sale el viernes
                contenido, info = cartero.pedir(DIRECCIONES["h41_fecha"].format(fecha=(dia + timedelta(days=1)).strftime("%Y%m%d")))
                if contenido is None and info.get("http") == 404:
                    sin_informe.add(dia.isoformat())
        if contenido is None:
            fallos.append(info.get("http"))
            continue
        try:
            miercoles, datos, muestra = leer_h41(decodificar(contenido), hoy)
            if dia is not None and not 0 < (dia - date.fromisoformat(miercoles)).days <= 9:
                raise NoEsElFichero(f"el informe del {dia} trae la semana del {miercoles}")
        except NoEsElFichero as e:
            fallos.append(str(e))
            if dia is None:
                diagnostico["h41_muestra"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", decodificar(contenido)))[:600]
            else:
                sin_informe.add(dia.isoformat())
            continue
        leidos += 1
        for nombre, (media, nivel) in datos.items():
            asentar(series, f"h41.{nombre}.media", miercoles, media)
            nuevos += asentar(series, f"h41.{nombre}.miercoles", miercoles, nivel)
        if dia is None:
            diagnostico["h41"] = {"miercoles": miercoles, "filas": datos, "muestra": muestra}
    cartero.fuentes["h41_sin_informe"] = {"jueves": sorted(sin_informe)}
    if not leidos:
        raise NoEsElFichero("ningún informe H.4.1 pudo leerse: " + "; ".join(str(f) for f in fallos[:4]))
    return {"resultado": "OK" if diagnostico.get("h41") else "PARCIAL", "informes_leidos": leidos, "datos_nuevos": nuevos,
            "semanas_por_recuperar": max(0, len(pendientes) - len(cola) + 1), "fallos": fallos[:6]}


def traer_tesoro(cartero, series, subastas, diagnostico, hoy):
    base = DIRECCIONES["tesoro"]
    desde = ultima_fecha(series, "tesoro.cuenta_general")
    desde = ((date.fromisoformat(desde) - timedelta(days=10)) if desde else (hoy - timedelta(days=DIAS_HISTORIA))).isoformat()
    parametros = {"fields": "record_date,account_type,close_today_bal,open_today_bal",
                  "filter": f"record_date:gte:{desde}", "sort": "record_date", "format": "json", "page[size]": "10000"}
    contenido, info = cartero.pedir(f"{base}/v1/accounting/dts/operating_cash_balance?" + urlencode(parametros))
    if contenido is None and info.get("http") == 400:   # si no admite una página tan larga, las últimas mil filas
        parametros.update({"sort": "-record_date", "page[size]": "1000"})
        contenido, info = cartero.pedir(f"{base}/v1/accounting/dts/operating_cash_balance?" + urlencode(parametros))
    resultado = {"cuenta": {"resultado": "SIN DATOS", "http": info.get("http")}}
    if contenido is not None:
        filas = json.loads(decodificar(contenido)).get("data", [])
        por_fecha, tipos = {}, set()
        for fila in filas:
            fecha, tipo = fecha_iso(fila.get("record_date")), str(fila.get("account_type", ""))
            tipos.add(tipo)
            cierre, apertura = decimal(fila.get("close_today_bal")), decimal(fila.get("open_today_bal"))
            if not fecha:
                continue
            if "closing balance" in tipo.lower():        # desde abril de 2022, el cierre va en su propia fila
                por_fecha[fecha] = (2, apertura if apertura is not None else cierre)
            elif cierre is not None and ("treasury general account" in tipo.lower() or "federal reserve account" in tipo.lower()):
                por_fecha.setdefault(fecha, (1, cierre))
        nuevos = sum(asentar(series, "tesoro.cuenta_general", fecha, valor) for fecha, (_, valor) in por_fecha.items())
        diagnostico["tesoro_cuenta"] = {"filas": len(filas), "fechas": len(por_fecha), "tipos": sorted(tipos)[:8],
                                        "muestra": filas[-1] if filas else None}
        if filas and not por_fecha:
            raise NoEsElFichero("el Tesoro respondió, pero no se reconoce la fila del saldo de cierre")
        resultado["cuenta"] = {"resultado": "OK", "filas": len(filas), "datos_nuevos": nuevos}
    desde_subastas = (hoy - timedelta(days=DIAS_HISTORIA)).isoformat()
    if subastas:
        desde_subastas = (date.fromisoformat(max(s["fecha"] for s in subastas.values())) - timedelta(days=30)).isoformat()
    base_s = {"filter": f"auction_date:gte:{desde_subastas},security_type:in:(Note,Bond)", "sort": "auction_date",
              "format": "json", "page[size]": "2000"}
    resultado["subastas"] = {"resultado": "SIN DATOS"}
    for numero, parametros in enumerate([dict(base_s, fields=",".join(CAMPOS_TESORO_SUBASTAS)), base_s]):
        contenido, info = cartero.pedir(f"{base}/v1/accounting/od/auctions_query?" + urlencode(parametros))
        if contenido is None:
            resultado["subastas"]["http"] = info.get("http")
            if info.get("http") == 400 and numero == 0:
                continue
            break
        filas = json.loads(decodificar(contenido)).get("data", [])
        nuevas = 0
        for fila in filas:
            f = {llano(k): v for k, v in fila.items()}
            fecha, cusip = fecha_iso(f.get("auction_date")), str(f.get("cusip", "")).strip()
            cobertura = decimal(f.get("bid_to_cover_ratio"))
            if not fecha or not cusip or cobertura is None:     # las anunciadas y aún sin celebrar no traen cobertura
                continue
            if str(f.get("inflation_index_security", "No")).lower().startswith("y") or str(f.get("floating_rate", "No")).lower().startswith("y"):
                continue
            competitivo = decimal(f.get("comp_accepted")) or decimal(f.get("total_accepted"))
            partes = {}
            for campo in ("primary_dealer_accepted", "indirect_bidder_accepted"):
                valor = decimal(f.get(campo))
                partes[campo] = round(100 * valor / competitivo, 2) if valor is not None and competitivo else None
            importe = decimal(f.get("offering_amt")) or decimal(f.get("total_accepted"))
            plazo = str(f.get("original_security_term") or "").strip()
            if not plazo or plazo.lower() in ("null", "none"):
                plazo = str(f.get("security_term", "")).strip()
            nuevas += (fecha, cusip) not in subastas
            subastas[(fecha, cusip)] = {
                "fecha": fecha, "tipo": str(f.get("security_type", "")), "plazo": plazo,
                "cusip": cusip, "cobertura": cobertura, "rendimiento_alto": decimal(f.get("high_yield")),
                "parte_intermediarios": partes["primary_dealer_accepted"],
                "parte_indirectos": partes["indirect_bidder_accepted"],
                "importe_millones": round(importe / 1e6, 1) if importe else None}
        diagnostico["tesoro_subastas"] = {"filas": len(filas), "con_campos": numero == 0,
                                          "claves": sorted(filas[-1])[:40] if filas else None}
        resultado["subastas"] = {"resultado": "OK", "filas": len(filas), "subastas_nuevas": nuevas}
        break
    bien = [r.get("resultado") == "OK" for r in resultado.values()]
    resultado["resultado"] = "OK" if all(bien) else "PARCIAL" if any(bien) else "SIN DATOS"
    return resultado


def diccionarios(nodo):
    """Recorre un JSON y devuelve todos sus diccionarios, estén donde estén."""
    if isinstance(nodo, dict):
        yield nodo
        for valor in nodo.values():
            yield from diccionarios(valor)
    elif isinstance(nodo, list):
        for valor in nodo:
            yield from diccionarios(valor)


def traer_nyfed(cartero, series, diagnostico, hoy):
    base, resultado = DIRECCIONES["nyfed"], {}
    desde = ultima_fecha(series, "nyfed.sofr")
    desde = ((date.fromisoformat(desde) - timedelta(days=10)) if desde else (hoy - timedelta(days=DIAS_HISTORIA))).isoformat()
    rango = {"startDate": desde, "endDate": hoy.isoformat()}
    corto = {"startDate": max(desde, (hoy - timedelta(days=370)).isoformat()), "endDate": hoy.isoformat()}
    contenido, info = None, {}
    for parametros in (rango, dict(rango, type="rate"), corto, dict(corto, type="rate")):   # si no admite el tramo largo, un año
        contenido, info = cartero.pedir(f"{base}/rates/all/search.json?" + urlencode(parametros))
        if contenido is not None or info.get("http") != 400:
            break
    resultado["tipos"] = {"resultado": "SIN DATOS", "http": info.get("http")}
    if contenido is not None:
        nuevos, vistos = 0, set()
        for d in diccionarios(json.loads(decodificar(contenido))):
            fecha, tipo = fecha_iso(d.get("effectiveDate")), str(d.get("type", "")).upper()
            vistos.add(tipo)
            if fecha and tipo in TIPOS_NYFED:
                nuevos += asentar(series, "nyfed." + TIPOS_NYFED[tipo], fecha, decimal(d.get("percentRate")))
                asentar(series, "nyfed." + TIPOS_NYFED[tipo] + "_volumen", fecha, decimal(d.get("volumeInBillions")))
        diagnostico["nyfed_tipos"] = {"tipos_vistos": sorted(vistos)[:12], "datos_nuevos": nuevos}
        if not nuevos and not ultima_fecha(series, "nyfed.sofr"):
            raise NoEsElFichero("la Fed de Nueva York respondió, pero no se reconocen los tipos SOFR y EFFR")
        resultado["tipos"] = {"resultado": "OK", "datos_nuevos": nuevos}
    desde = ultima_fecha(series, "nyfed.repo_inverso")
    desde = ((date.fromisoformat(desde) - timedelta(days=10)) if desde else (hoy - timedelta(days=DIAS_HISTORIA))).isoformat()
    parametros = {"startDate": desde, "endDate": hoy.isoformat(), "operationTypes": "Reverse Repo"}
    contenido, info = cartero.pedir(f"{base}/rp/results/search.json?" + urlencode(parametros))
    if contenido is None and info.get("http") == 400:
        parametros["startDate"] = max(desde, (hoy - timedelta(days=370)).isoformat())
        contenido, info = cartero.pedir(f"{base}/rp/results/search.json?" + urlencode(parametros))
    resultado["repo_inverso"] = {"resultado": "SIN DATOS", "http": info.get("http")}
    if contenido is not None:
        por_fecha, vistas = {}, 0
        for d in diccionarios(json.loads(decodificar(contenido))):
            fecha, aceptado = fecha_iso(d.get("operationDate")), decimal(d.get("totalAmtAccepted"))
            if not fecha or aceptado is None or "reverse" not in str(d.get("operationType", "")).lower():
                continue
            vistas += 1
            if str(d.get("term", "Overnight")).lower().startswith("over"):
                por_fecha[fecha] = por_fecha.get(fecha, 0.0) + aceptado / 1e9
        nuevos = sum(asentar(series, "nyfed.repo_inverso", fecha, round(valor, 3)) for fecha, valor in por_fecha.items())
        diagnostico["nyfed_repo_inverso"] = {"operaciones": vistas, "fechas": len(por_fecha)}
        resultado["repo_inverso"] = {"resultado": "OK" if por_fecha else "SIN DATOS", "datos_nuevos": nuevos}
    bien = [r.get("resultado") == "OK" for r in resultado.values()]
    resultado["resultado"] = "OK" if all(bien) else "PARCIAL" if any(bien) else "SIN DATOS"
    return resultado


# ---------------------------------------------------------------------------------------------
# La medida: cuánto se movió cada serie, en lo que suele moverse
# ---------------------------------------------------------------------------------------------
def percentil(valores, actual):
    return round(100 * sum(1 for v in valores if v <= actual) / len(valores), 1) if valores else None


def medir(puntos, cadencia, hoy):
    """puntos: {fecha: valor}. Devuelve la ficha de la serie: último dato, cambios, la sorpresa de la
    semana (z) y dónde está el nivel en sus tres años."""
    fechas = sorted(f for f in puntos if f <= hoy.isoformat())     # un dato fechado en el futuro no es un dato
    valores = [puntos[f] for f in fechas]
    ultima = date.fromisoformat(fechas[-1])
    dias = (hoy - ultima).days
    retraso, muda = PULSO[cadencia]
    ficha = {"fecha": fechas[-1], "valor": redondo(valores[-1], 4), "cadencia": cadencia,
             "dias_desde_el_ultimo_dato": dias,
             "pulso": "MUDA" if dias > muda else "RETRASADA" if dias > retraso else "CON PULSO"}
    paso = 5 if cadencia == "D" else 1            # una semana de sesiones, un informe o un mes
    saltos = {"D": (("cambio_1s", 5), ("cambio_4s", 21), ("cambio_13s", 63)),
              "S": (("cambio_1s", 1), ("cambio_4s", 4), ("cambio_13s", 13)),
              "M": (("cambio_1m", 1), ("cambio_3m", 3), ("cambio_12m", 12))}[cadencia]
    for nombre, n in saltos:
        ficha[nombre] = redondo(valores[-1] - valores[-1 - n], 4) if len(valores) > n else None
    corte = (ultima - timedelta(days=DIAS_VARA)).isoformat()
    desde = next((i for i, f in enumerate(fechas) if f >= corte), 0)
    cambios = [valores[i] - valores[i - paso] for i in range(max(desde, paso), len(valores) - 1)]
    ficha["z_semana"] = None
    if len(valores) > paso and len(cambios) >= 20:
        desviacion = statistics.pstdev(cambios)
        if desviacion > 0:
            ficha["z_semana"] = redondo((valores[-1] - valores[-1 - paso] - statistics.fmean(cambios)) / desviacion, 2)
    ventana = valores[desde:]
    ficha["percentil_3a"] = percentil(ventana, valores[-1]) if len(ventana) >= 20 else None
    corte_anual = (ultima - timedelta(days=365)).isoformat()
    anual = [v for f, v in zip(fechas, valores) if f >= corte_anual]
    minimo = {"D": 120, "S": 26, "M": 9}[cadencia]
    ficha["maximo_de_un_ano"] = len(anual) >= minimo and valores[-1] >= max(anual) and valores[-1] > min(anual)
    ficha["minimo_de_un_ano"] = len(anual) >= minimo and valores[-1] <= min(anual) and valores[-1] < max(anual)
    return ficha


def derivadas(historia):
    """Series que se calculan de otras y no se guardan: netos de los fondos y diferencias."""
    extra = {}
    for serie, puntos in historia.get("cot", {}).items():
        if serie.endswith(".fondos_largo"):
            raiz = serie[:-len("fondos_largo")]
            cortos, abiertos = historia["cot"].get(raiz + "fondos_corto", {}), historia["cot"].get(raiz + "abiertos", {})
            neto = {f: v - cortos[f] for f, v in puntos.items() if f in cortos}
            extra[raiz + "fondos_neto"] = neto
            extra[raiz + "fondos_neto_pct_abiertos"] = {f: 100 * v / abiertos[f] for f, v in neto.items() if abiertos.get(f)}
    sofr, effr = historia.get("nyfed", {}).get("nyfed.sofr", {}), historia.get("nyfed", {}).get("nyfed.effr", {})
    if sofr and effr:
        extra["nyfed.sofr_menos_effr_pb"] = {f: round(100 * (v - effr[f]), 2) for f, v in sofr.items() if f in effr}
    return extra


def es_principal(serie):
    """Las series que entran en El Catalejo: una por magnitud, para no contar tres veces lo mismo."""
    partes = serie.split(".")
    if partes[0] == "cot":
        return partes[2] == "fondos_neto"     # los contratos abiertos caen en cada vencimiento: no son sorpresa
    if partes[0] == "h41":
        return partes[1] in PRINCIPALES_H41 and partes[2] == "miercoles"
    return not serie.endswith("_volumen")


def semanal(puntos, viernes):
    """El último valor conocido en cada viernes de la lista (None si aún no había datos)."""
    fechas, salida, i, ultimo = sorted(puntos), [], 0, None
    for dia in viernes:
        while i < len(fechas) and fechas[i] <= dia:
            ultimo, i = puntos[fechas[i]], i + 1
        salida.append(ultimo)
    return salida


def correlacion(a, b):
    pares = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(pares) < 60:
        return None
    xs, ys = [p[0] for p in pares], [p[1] for p in pares]
    sx, sy = statistics.pstdev(xs), statistics.pstdev(ys)
    if not sx or not sy:
        return None
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    return sum((x - mx) * (y - my) for x, y in pares) / (len(pares) * sx * sy)


def catalejo(todas, fichas, hoy):
    medibles = [(s, f) for s, f in fichas.items() if es_principal(s) and f.get("z_semana") is not None and f["pulso"] != "MUDA"]
    sorpresas = sorted(medibles, key=lambda par: -abs(par[1]["z_semana"]))[:10]
    lista = lambda pares: [{"serie": s, "nombre": f["nombre"], "fecha": f["fecha"], "valor": f["valor"], "z_semana": f["z_semana"]} for s, f in pares]
    maximos = [s for s, f in fichas.items() if es_principal(s) and f.get("maximo_de_un_ano") and f["pulso"] == "CON PULSO"]
    minimos = [s for s, f in fichas.items() if es_principal(s) and f.get("minimo_de_un_ano") and f["pulso"] == "CON PULSO"]
    ultimo_viernes = hoy - timedelta(days=(hoy.weekday() - 4) % 7)
    viernes = [(ultimo_viernes - timedelta(weeks=n)).isoformat() for n in range(156, -1, -1)]
    candidatas = [s for s, f in medibles if f["cadencia"] != "M" and abs(f["z_semana"]) >= 1][:40]
    cambios = {}
    for serie in candidatas:
        niveles = semanal(todas[serie], viernes)
        cambios[serie] = [None if a is None or b is None else b - a for a, b in zip(niveles, niveles[1:])]
    parejas = []
    for i, a in enumerate(candidatas):
        for b in candidatas[i + 1:]:
            pa, pb = a.split("."), b.split(".")
            if pa[0] == pb[0] and (pa[0] != "cot" or pa[1] == pb[1]):   # dos caras de lo mismo no son una pareja
                continue
            r = correlacion(cambios[a][:-1], cambios[b][:-1])
            if r is not None and abs(r) >= 0.6 and fichas[a]["z_semana"] * fichas[b]["z_semana"] * r < 0:
                parejas.append({"series": [a, b], "correlacion_3a": round(r, 2),
                                "z_semana": [fichas[a]["z_semana"], fichas[b]["z_semana"]]})
    parejas.sort(key=lambda p: -min(abs(z) for z in p["z_semana"]))
    return {"como_leerlo": "z_semana = cambio de la semana (del último informe o mes, en las series lentas) dividido por lo que la serie suele moverse, medido en sus tres últimos años; por encima de 2 es raro y de 4, muy raro",
            "mayores_sorpresas": lista(sorpresas), "maximos_de_un_ano": sorted(maximos),
            "minimos_de_un_ano": sorted(minimos), "parejas_separadas": parejas[:10]}


def leer_manos(todas, fichas):
    manos = {}
    for mercado in list(MERCADOS_TFF.values()) + list(MERCADOS_DES.values()):
        raiz = f"cot.{mercado}."
        neto, peso = fichas.get(raiz + "fondos_neto"), fichas.get(raiz + "fondos_neto_pct_abiertos")
        if not neto or not peso:
            continue
        p = peso.get("percentil_3a")
        etiqueta = "SIN VARA" if p is None else "EXTREMO COMPRADOR" if p >= ETIQUETA_EXTREMO[1] else \
            "EXTREMO VENDEDOR" if p <= ETIQUETA_EXTREMO[0] else "NORMAL"
        segundo = next((g for g in ("gestores_neto", "comerciales_neto") if raiz + g in fichas), None)
        manos[mercado] = {
            "mercado": NOMBRES[mercado], "fecha": neto["fecha"], "pulso": neto["pulso"],
            "fondos": "fondos apalancados" if mercado in MERCADOS_TFF.values() else "fondos (managed money)",
            "fondos_neto": neto["valor"], "cambio_1s": neto.get("cambio_1s"), "cambio_4s": neto.get("cambio_4s"),
            "z_semana": neto.get("z_semana"), "neto_pct_de_los_contratos_abiertos": redondo(peso["valor"], 2),
            "percentil_3a": p, "lectura": etiqueta,
            "contratos_abiertos": (fichas.get(raiz + "abiertos") or {}).get("valor")}
        if segundo:
            manos[mercado][segundo] = fichas[raiz + segundo]["valor"]
    return manos


def leer_subastas(subastas):
    """Las últimas subastas de bonos y obligaciones, cada una medida contra las anteriores de su plazo."""
    por_plazo = {}
    for s in sorted(subastas.values(), key=lambda s: s["fecha"]):
        por_plazo.setdefault(s["plazo"], []).append(s)
    lecturas = []
    for plazo, lista in por_plazo.items():
        for i, s in enumerate(lista):
            previas = lista[max(0, i - 36):i]
            lectura = dict(s, z_cobertura=None, z_intermediarios=None, lectura="SIN VARA")
            if len(previas) >= 12:
                for clave, salida in (("cobertura", "z_cobertura"), ("parte_intermediarios", "z_intermediarios")):
                    serie = [x[clave] for x in previas if x.get(clave) is not None]
                    if len(serie) >= 12 and s.get(clave) is not None and statistics.pstdev(serie) > 0:
                        lectura[salida] = round((s[clave] - statistics.fmean(serie)) / statistics.pstdev(serie), 2)
                zc, zi = lectura["z_cobertura"], lectura["z_intermediarios"]
                if zc is not None:
                    floja = zc <= -1.5 and (zi is None or zi >= 1.5)
                    fuerte = zc >= 1.5 and (zi is None or zi <= -1.5)
                    lectura["lectura"] = "FLOJA" if floja else "FUERTE" if fuerte else "NORMAL"
            lecturas.append(lectura)
    lecturas.sort(key=lambda s: s["fecha"])
    return lecturas[-10:]


def tabla_de_pulso(fichas, hoy):
    tabla = []
    for grupo in GRUPOS:
        del_grupo = {s: f for s, f in fichas.items() if s.split(".")[0] == grupo and es_principal(s)}
        if not del_grupo:
            tabla.append({"grupo": grupo, "fuente": FUENTE[grupo], "pulso": "SIN DATOS", "series": 0})
            continue
        dias = [f["dias_desde_el_ultimo_dato"] for f in del_grupo.values()]
        peor = "MUDA" if all(f["pulso"] == "MUDA" for f in del_grupo.values()) else \
            "RETRASADA" if min(dias) > PULSO[CADENCIA[grupo]][0] else "CON PULSO"
        tabla.append({"grupo": grupo, "fuente": FUENTE[grupo], "cadencia": CADENCIA[grupo], "pulso": peor,
                      "series": len(del_grupo), "ultimo_dato": max(f["fecha"] for f in del_grupo.values()),
                      "dias_desde_el_ultimo_dato": min(dias),
                      "series_calladas": sorted(s for s, f in del_grupo.items() if f["pulso"] != "CON PULSO")[:12]})
    return tabla


# ---------------------------------------------------------------------------------------------
# El correo del día
# ---------------------------------------------------------------------------------------------
def cargar_subastas():
    subastas = {}
    try:
        with open(DATA / "correo_subastas.csv", newline="", encoding="utf-8") as f:
            for fila in csv.DictReader(f):
                if fecha_iso(fila.get("fecha")) and fila.get("cusip"):
                    limpia = {k: fila.get(k, "") for k in ("fecha", "tipo", "plazo", "cusip")}
                    limpia.update({k: decimal(fila.get(k)) for k in CAMPOS_SUBASTA[4:]})
                    subastas[(limpia["fecha"], limpia["cusip"])] = limpia
    except OSError:
        pass
    return subastas


def guardar_subastas(subastas):
    with open(DATA / "correo_subastas.csv", "w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=CAMPOS_SUBASTA, lineterminator="\n")
        escritor.writeheader()
        for clave in sorted(subastas):
            escritor.writerow({k: ("" if subastas[clave].get(k) is None else subastas[clave][k]) for k in CAMPOS_SUBASTA})


def componer(historia, subastas, hoy, ejecucion):
    todas = {serie: puntos for grupo in GRUPOS for serie, puntos in historia.get(grupo, {}).items() if puntos}
    todas.update({serie: puntos for serie, puntos in derivadas(historia).items() if puntos})
    fichas = {}
    for serie, puntos in todas.items():
        grupo = serie.split(".")[0]
        if min(puntos) <= hoy.isoformat():
            fichas[serie] = {"nombre": nombre_de(serie)} | medir(puntos, CADENCIA[grupo], hoy)
    pulso = tabla_de_pulso(fichas, hoy)
    if subastas:
        ultima = max(s["fecha"] for s in subastas.values() if s["fecha"] <= hoy.isoformat())
        dias = (hoy - date.fromisoformat(ultima)).days
        pulso.append({"grupo": "subastas", "fuente": "Tesoro de EE. UU., Fiscal Data (subastas de bonos y obligaciones)",
                      "cadencia": "S", "pulso": "MUDA" if dias > PULSO["S"][1] else "RETRASADA" if dias > PULSO["S"][0] else "CON PULSO",
                      "series": len(subastas), "ultimo_dato": ultima, "dias_desde_el_ultimo_dato": dias, "series_calladas": []})
    vistazo = catalejo(todas, fichas, hoy)
    manos = leer_manos(todas, fichas)
    lecturas = leer_subastas(subastas)
    correo = {"actualizado_utc": ejecucion, "version": VERSION, "nota": NOTA,
              "unidades": UNIDAD, "tabla_de_pulso": pulso, "catalejo": vistazo, "manos": manos,
              "subastas": lecturas, "series": dict(sorted(fichas.items()))}
    return correo


def main(hasta=None, hoy=None):
    """hasta: instante (time.monotonic) en que debe haber terminado, para no alargar la ejecución
    entera del Mensajero; si queda poco, no empieza. hoy: solo para las pruebas."""
    DATA.mkdir(parents=True, exist_ok=True)
    hoy = hoy or datetime.now(timezone.utc).date()
    estado = {"ejecucion_utc": ahora(), "agente": AGENTE, "version": VERSION}
    limite = time.monotonic() + PRESUPUESTO
    if hasta is not None:
        limite = min(limite, hasta)
    if limite - time.monotonic() < MARGEN_MINIMO:
        estado["resultado"] = "SIN TIEMPO"
        estado["nota"] = "la ejecución del Mensajero ya había gastado su tiempo; se vuelve a intentar en la siguiente"
        guardar_json("correo_estado.json", estado)
        print(json.dumps(estado, ensure_ascii=False))
        return 0
    cartero = Cartero(limite, cargar_json("correo_fuentes.json", {}))
    historia = {grupo: cargar_grupo(grupo) for grupo in GRUPOS}
    subastas, diagnostico = cargar_subastas(), {}
    if cartero.fuentes.get("h41_lector") != LECTOR_H41:     # lo leído con otro lector no se mezcla: se rehace
        historia["h41"] = {}
        cartero.fuentes.pop("h41_sin_informe", None)
        (DATA / "correo_h41.csv").unlink(missing_ok=True)

    def intentar(nombre, funcion, *argumentos):
        try:
            estado[nombre] = funcion(*argumentos)
        except Rechazo as e:
            estado[nombre] = {"resultado": "RECHAZO", "motivo": str(e)}
        except NoEsElFichero as e:
            estado[nombre] = {"resultado": "NO ES EL FICHERO", "motivo": str(e)}
        except Exception as e:  # nada de lo que pase en una fuente toca a las demás
            estado[nombre] = {"resultado": "ERROR", "error": f"{type(e).__name__}: {e}"}
        return estado[nombre].get("resultado") in ("OK", "PARCIAL", "SIN CAMBIOS")

    buenos = [
        intentar("cftc_financieros", traer_cot, cartero, historia["cot"], diagnostico, hoy, "cftc_tff", MERCADOS_TFF, SELECCION_TFF),
        intentar("cftc_materias", traer_cot, cartero, historia["cot"], diagnostico, hoy, "cftc_des", MERCADOS_DES, SELECCION_DES),
        intentar("junta_ebp", traer_csv_fechado, cartero, historia["junta"], diagnostico, "ebp",
                 (("ebp", r"^ebp$"), ("probabilidad_de_recesion", r"prob"), ("diferencial_gz", r"gz")), "junta."),
        intentar("junta_fci_3a", traer_csv_fechado, cartero, historia["junta"], diagnostico, "fci_3a", (("fci_g_3a", r"fci"),), "junta."),
        intentar("junta_fci_1a", traer_csv_fechado, cartero, historia["junta"], diagnostico, "fci_1a", (("fci_g_1a", r"fci"),), "junta."),
        intentar("h41", traer_h41, cartero, historia["h41"], diagnostico, hoy),
        intentar("tesoro", traer_tesoro, cartero, historia["tesoro"], subastas, diagnostico, hoy),
        intentar("nyfed", traer_nyfed, cartero, historia["nyfed"], diagnostico, hoy),
        intentar("ofr", traer_csv_fechado, cartero, historia["ofr"], diagnostico, "ofr", COLUMNAS_OFR, "ofr."),
    ]
    try:
        for grupo in GRUPOS:
            if historia[grupo]:
                guardar_grupo(grupo, historia[grupo], hoy)
        if subastas:
            guardar_subastas(subastas)
        if any(historia.values()):
            correo = componer(historia, subastas, hoy, estado["ejecucion_utc"])
            estado["series"] = len(correo["series"])
            try:   # La Sirena va en su propio recinto: si falla, el correo del día sale igual
                import sirena
                correo["sirena"] = estado["sirena"] = sirena.sonar(correo, hoy, DATA, AGENTE)
            except Exception as e:
                correo["sirena"] = estado["sirena"] = {"error": f"{type(e).__name__}: {e}"}
            guardar_json("correo_diario.json", correo)
    except Exception as e:
        estado["error_al_componer"] = f"{type(e).__name__}: {e}"
    if historia["h41"]:
        cartero.fuentes["h41_lector"] = LECTOR_H41
    guardar_json("correo_fuentes.json", cartero.fuentes)
    estado["resultado"] = "OK" if all(buenos) else "PARCIAL" if any(buenos) else "SIN DATOS"
    estado["sitios_sin_servicio"] = cartero.vetados   # los que rechazaron la petición o no respondieron
    guardar_json("correo_diagnostico.json", diagnostico | {"actualizado_utc": estado["ejecucion_utc"],
                                                           "peticiones": cartero.registro})
    guardar_json("correo_estado.json", estado)
    print(json.dumps(estado, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
