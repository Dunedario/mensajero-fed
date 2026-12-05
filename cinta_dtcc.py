"""Mensajero · la cinta de la DTCC: operaciones públicas de CDS de seis grandes emisores.

Desde el 14 de febrero de 2022, el Reglamento SBSR de la SEC obliga a difundir en público cada
operación de permuta sobre valores y, con ella, cada CDS (seguro contra el impago) de un solo
nombre, con su hora, su precio y su tamaño (topado). La DTCC publica cada día un informe acumulado
con todo lo difundido ese día (hora UTC). Este programa lee esos informes de la clase CREDITS, se
queda con las operaciones sobre Oracle, Microsoft, Alphabet, Amazon, Meta y Nvidia y guarda su
historia en data/.

Cómo reconoce a cada emisor: la cinta no siempre trae el nombre; a menudo identifica el contrato
por el ISIN de su obligación de referencia o por el código RED de la entidad. Por eso busca, en toda
la fila, el nombre del emisor, su LEI, el ISIN o el CUSIP de sus bonos (los seis primeros caracteres
del CUSIP son el emisor) y su código RED, tal como aparecen en la propia cinta.

Cómo lee el precio (v2, 5-dic-2026): la cinta casi nunca trae el campo de precio. Unas pocas filas
traen el diferencial cotizado (en tanto por uno); las demás traen el pago en efectivo del día de
liquidación, que es el pago inicial más la devolución del cupón corrido desde la última fecha de
cupón. Con ese pago, el nominal (el topado, «5,000,000+», se toma como 5 millones), el cupón de
100 pb y el modelo, cada operación da dos diferenciales posibles —según pague el comprador o el
vendedor, que la cinta no dice— y se elige el más cercano a las cotizaciones del mismo emisor en
la semana. Validado el 5-dic-2026 con 93 operaciones que traían las dos cosas: error mediano de
0,2 pb.

Se identifica siempre con su propio nombre. Si la DTCC rechaza la descarga (401, 403, 429...) o
responde con algo que no es el informe, no insiste: deja constancia en data/dtcc_estado.json y
termina. Un 404 es un día sin informe (festivo o aún no publicado), no un rechazo. Solo usa la
biblioteca estándar de Python.

Archivos que produce (en data/):
- dtcc_cds_operaciones.csv: las filas de la cinta de los seis emisores, tal cual, con el emisor,
  la pista que lo reconoció y la fecha del informe. Es la fuente; lo demás se rehace con ella.
- dtcc_cds_normalizado.csv: una fila por operación con los campos que importan ya leídos y el
  diferencial en puntos básicos cuando puede deducirse.
- dtcc_cds_resumen.csv: por emisor y día, operaciones, nominal y mediana del diferencial a 5 años.
- dtcc_resumen.json: la última lectura de cada emisor.
- dtcc_fechas.json: los informes ya leídos, para no volver a pedirlos.
- dtcc_estado.json y dtcc_diagnostico.json: resultado de la ejecución, columnas y muestras.
"""
import csv
import io
import json
import math
import re
import statistics
import sys
import time
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

AGENTE = "mensajero-fed/1.1 (+https://github.com/Dunedario/mensajero-fed)"
PLANTILLAS = [
    "https://pddata.dtcc.com/ppd/api/report/cumulative/sec/SEC_CUMULATIVE_CREDITS_{f:%Y_%m_%d}.zip",
    "https://pddata.dtcc.com/ppd/api/report/cumulative/sec/SEC_CUMULATIVE_CREDIT_{f:%Y_%m_%d}.zip",
]
CONTROL = "https://pddata.dtcc.com/ppd/api/report/cumulative/cftc/CFTC_CUMULATIVE_CREDITS_{f:%Y_%m_%d}.zip"
DATA = Path(__file__).resolve().parent / "data"
DIAS_ATRAS = 21          # ventana de lectura, en días naturales
PAUSA = 2.0              # segundos entre peticiones
PRESUPUESTO = 8 * 60     # segundos como máximo para toda la lectura
FECHAS_DE_PRUEBA = 3     # días que se prueban antes de dar por buena o mala la dirección
RECHAZOS = {401, 403, 407, 429, 451}
TIPO_LIBRE = 0.045       # tipo sin riesgo del modelo (continuo)
RECUPERACION = 0.40      # recuperación del modelo estándar
CUPON_SUPUESTO = 0.01    # cupón estándar de los CDS de grado de inversión en Norteamérica
CINCO_ANOS = (4.8, 5.4)  # plazo que se tiene por «cinco años» (el contrato en curso)
NOMINAL_TOPADO = 5e6     # la cinta topa el nominal en «5,000,000+»; validado: esas operaciones son de 5 M
VENTANA_ANCLA = 7        # días a cada lado para buscar cotizaciones del mismo emisor
LECTURA = 2              # versión del reconocimiento: un informe leído con otra anterior se vuelve a leer
META = ["emisor", "pista", "fecha_informe"]
CLAVES_IDENT = ("UNDERL", "REFERENCE", "ENTITY", "UPI", "PRODUCT", "FISN", "TAXONOMY", "INSTRUMENT",
                "ASSET")

EMISORES = {
    "Oracle": {"nombre": [r"\bORACLE\b"], "lei": ["1Z4GXXU7ZHVWFCD8TV52"], "cusip": ["68389X"],
               "red": ["6EC42L"]},
    "Microsoft": {"nombre": [r"\bMICROSOFT\b"], "lei": ["INR2EJN1ERAN0W5ZP974"], "cusip": ["594918"],
                  "red": ["5EDDA9"]},
    "Alphabet": {"nombre": [r"\bALPHABET\b", r"\bGOOGLE\b"], "lei": ["5493006MHB84DD0ZWV18"],
                 "cusip": ["02079K"], "red": ["0C27GT"]},
    "Amazon": {"nombre": [r"\bAMAZON\b"], "lei": ["ZXTILKJKG63JELOEG630"], "cusip": ["023135"],
               "red": ["0C5448"]},
    "Meta": {"nombre": [r"\bMETA PLATFORMS\b", r"\bFACEBOOK\b"], "lei": ["BQ4BKCS1HXDV9HN80Z93"],
             "cusip": ["30303M"], "red": ["UZEAAG"]},
    "Nvidia": {"nombre": [r"\bNVIDIA\b"], "lei": ["549300S4KLFTLO7GSQ80"], "cusip": ["67066G"],
               "red": ["6D76CM"]},
}


def _compilar():
    """Una sola expresión con todas las pistas; cada alternativa lleva su grupo con nombre."""
    partes, grupos = [], {}
    for emisor, pistas in EMISORES.items():
        lista = [("nombre", p) for p in pistas["nombre"]]
        lista += [("LEI", r"\b" + lei + r"\b") for lei in pistas["lei"]]
        for c in pistas["cusip"]:
            lista.append(("ISIN", r"\bUS" + c + r"[0-9A-Z]{2}[0-9]{2}\b"))
            lista.append(("CUSIP", r"\b" + c + r"[0-9A-Z]{2}[0-9]\b"))
        lista += [("RED", r"\b" + red + r"(?:[0-9A-Z]{3})?\b") for red in pistas.get("red", [])]
        for tipo, patron in lista:
            g = f"g{len(grupos)}"
            grupos[g] = (emisor, tipo)
            partes.append(f"(?P<{g}>{patron})")
    return re.compile("|".join(partes)), grupos


PISTAS, GRUPOS = _compilar()
ISIN = re.compile(r"\b[A-Z]{2}[0-9A-Z]{9}[0-9]\b")


class Rechazo(Exception):
    """La fuente ha dicho que no: el programa no vuelve a llamar."""


def ahora():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def guardar_json(nombre, contenido):
    DATA.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(contenido, ensure_ascii=False, indent=2, default=str)
    (DATA / nombre).write_text(texto + "\n", encoding="utf-8")


def cargar_json(nombre, defecto):
    ruta = DATA / nombre
    if ruta.exists():
        try:
            return json.loads(ruta.read_text(encoding="utf-8"))
        except ValueError:
            return defecto
    return defecto


def pedir(url, registro, limite):
    """Una descarga educada. Devuelve el contenido, o None si no hay informe (404) o no queda tiempo.
    Ante un rechazo lanza Rechazo. Reintenta dos veces solo ante fallos de red o del servidor (5xx)."""
    avisos = []
    for intento in range(3):
        if time.monotonic() > limite:
            avisos.append("sin tiempo")
            break
        try:
            peticion = Request(url, headers={"User-Agent": AGENTE, "Accept": "application/zip, */*"})
            with urlopen(peticion, timeout=60) as respuesta:
                contenido = respuesta.read()
                registro.append({"url": url, "http": respuesta.status, "bytes": len(contenido),
                                 "tipo": respuesta.headers.get("Content-Type", "")})
                return contenido
        except HTTPError as e:
            if e.code in RECHAZOS:
                registro.append({"url": url, "http": e.code})
                raise Rechazo(f"HTTP {e.code} en {url}")
            if e.code < 500:
                registro.append({"url": url, "http": e.code})
                return None
            avisos.append(f"HTTP {e.code}")
        except (URLError, OSError) as e:
            avisos.append(f"{type(e).__name__}: {getattr(e, 'reason', e)}")
        time.sleep(PAUSA * (intento + 2))
    registro.append({"url": url, "http": "; ".join(avisos) or "fallo"})
    return None


def leer_informe(contenido, fecha, diag):
    """Lee el CSV del zip fila a fila y devuelve las filas de los seis emisores."""
    halladas = []
    with zipfile.ZipFile(io.BytesIO(contenido)) as z:
        csvs = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if not csvs:
            raise ValueError("el zip no trae CSV: " + ", ".join(z.namelist()[:5]))
        nombre = csvs[0]
        with z.open(nombre) as bruto:
            texto = io.TextIOWrapper(bruto, encoding="utf-8-sig", errors="replace", newline="")
            lector = csv.reader(texto)
            cabecera = [c.strip() for c in next(lector, [])]
            ident = [i for i, c in enumerate(cabecera) if any(k in c.upper() for k in CLAVES_IDENT)]
            contadores = diag.setdefault("_contadores", {})
            muestras = diag.setdefault("muestras_del_informe", [])
            filas = 0
            for fila in lector:
                filas += 1
                if len(fila) < len(cabecera):
                    fila += [""] * (len(cabecera) - len(fila))
                linea = "|".join(fila).upper()
                if len(muestras) < 3:
                    muestras.append({k: v for k, v in zip(cabecera, fila) if v})
                for i in ident:
                    valor = fila[i].strip()
                    if valor:
                        contadores.setdefault(cabecera[i], Counter())[valor[:80]] += 1
                if ISIN.search(linea):
                    diag["filas_con_algun_isin"] = diag.get("filas_con_algun_isin", 0) + 1
                m = PISTAS.search(linea)
                if m:
                    emisor, pista = GRUPOS[m.lastgroup]
                    registro = {"emisor": emisor, "pista": pista, "fecha_informe": fecha.isoformat()}
                    registro.update(zip(cabecera, fila))
                    halladas.append(registro)
    diag["ultimo_fichero"] = nombre
    diag["cabecera"] = cabecera
    diag["filas_leidas"] = diag.get("filas_leidas", 0) + filas
    return nombre, filas, halladas


# ---------------------------------------------------------------- lectura de los campos

def num(texto):
    if texto is None:
        return None
    t = str(texto).strip().replace(",", "").replace("+", "").replace("%", "")
    if not t:
        return None
    try:
        valor = float(t)
    except ValueError:
        return None
    return valor if math.isfinite(valor) else None


def fecha_de(texto):
    try:
        return date.fromisoformat(str(texto or "").strip()[:10])
    except ValueError:
        return None


def columna(campos, *alternativas):
    """Primera columna cuyo nombre contiene todas las claves de una alternativa y ninguna exclusión."""
    for claves, excluir in alternativas:
        for c in campos:
            u = c.upper()
            if all(k in u for k in claves) and not any(x in u for x in excluir):
                return c
    return None


SIN_PATA2 = ("LEG 2", "LEG2", "LEG-2")
SIN_NOCIONAL = SIN_PATA2 + ("SCHEDULE", "CHANGE", "EFFECTIVE", "END", "CURRENCY")


def mapa_de(campos):
    campos = [c for c in campos if c not in META]
    return {
        "ejecucion": columna(campos, (("EXECUTION", "TIMESTAMP"), ()), (("EXECUTION",), ("VENUE", "AGENT"))),
        "accion": columna(campos, (("ACTION",), ())),
        "evento": columna(campos, (("EVENT", "TYPE"), ()), (("EVENT",), ("TIMESTAMP",))),
        "vencimiento": columna(campos, (("EXPIRATION",), ()), (("MATURITY",), ()), (("END", "DATE"), ())),
        "nocional": columna(campos, (("NOTIONAL", "AMOUNT"), SIN_NOCIONAL), (("NOTIONAL",), SIN_NOCIONAL)),
        "moneda": columna(campos, (("NOTIONAL", "CURRENCY"), SIN_PATA2)),
        "precio": columna(campos, (("PRICE",), ("NOTATION", "CURRENCY", "UNIT", "SCHEDULE", "STRIKE", "OPTION",
                                               "PREMIUM", "EMBEDDED", "EXCHANGE", "PACKAGE"))),
        "notacion_precio": columna(campos, (("PRICE", "NOTATION"), ("PACKAGE",))),
        "diferencial": columna(campos, (("SPREAD",), ("NOTATION", "CURRENCY", "PACKAGE") + SIN_PATA2)),
        "notacion_diferencial": columna(campos, (("SPREAD", "NOTATION"), ("PACKAGE",) + SIN_PATA2)),
        "cupon": columna(campos, (("FIXED RATE",), SIN_PATA2 + ("DAY COUNT", "FREQUENCY", "PERIOD",
                                                              "MULTIPLIER", "PAYMENT"))),
        "cupon_pata2": columna(campos, (("FIXED RATE",), ("LEG 1", "LEG1", "LEG-1", "DAY COUNT", "FREQUENCY",
                                                         "PERIOD", "MULTIPLIER", "PAYMENT"))),
        "pago": columna(campos, (("OTHER PAYMENT AMOUNT",), ()), (("UPFRONT",), ("CURRENCY", "DATE"))),
        "pago_tipo": columna(campos, (("OTHER PAYMENT TYPE",), ())),
        "compensada": columna(campos, (("CLEARED",), ())),
        "plataforma": columna(campos, (("PLATFORM",), ())),
        "subyacente": columna(campos, (("UNDERLIER", "ID"), ("SOURCE",) + SIN_PATA2),
                              (("UNDERL",), ("SOURCE",))),
        "id_difusion": columna(campos, (("DISSEMINATION",), ("ORIGINAL",))),
    }


def a_pb(valor, notacion):
    nota = (notacion or "").upper()
    if "BASIS" in nota or "BPS" in nota:
        return valor, "diferencial en pb"
    if "DECIMAL" in nota:
        return valor * 1e4, "diferencial decimal"
    if "PERCENT" in nota:
        return valor * 100, "diferencial en %"
    a = abs(valor)
    if a < 0.2:
        return valor * 1e4, "diferencial decimal (por magnitud)"
    if a < 30:
        return valor * 100, "diferencial en % (por magnitud)"
    return valor, "diferencial en pb (por magnitud)"


def leer_cupon(texto):
    c = num(texto)
    if c is None or c <= 0:
        return None
    if c >= 25:
        return c / 1e4
    if c >= 0.25:
        return c / 100
    return c


def diferencial_modelo(anticipo, cupon, plazo, r=TIPO_LIBRE, rec=RECUPERACION):
    """Diferencial a la par (pb) que corresponde a un pago inicial —fracción del nominal que paga el
    comprador de protección— con un cupón fijo: riesgo de impago constante, pagos trimestrales, tipo
    sin riesgo constante y recuperación fija. Versión simplificada del modelo estándar de ISDA."""
    pasos = max(1, round(plazo * 4))
    dt = plazo / pasos

    def piernas(lam):
        anualidad = proteccion = 0.0
        q0 = 1.0
        for i in range(1, pasos + 1):
            t = i * dt
            q = math.exp(-lam * t)
            d = math.exp(-r * t)
            dm = math.exp(-r * (t - dt / 2))
            anualidad += dt * d * q + 0.5 * dt * dm * (q0 - q)
            proteccion += (1 - rec) * dm * (q0 - q)
            q0 = q
        return anualidad, proteccion

    bajo, alto = 1e-8, 3.0
    a, p = piernas(bajo)
    if p - cupon * a > anticipo:
        return None
    a, p = piernas(alto)
    if p - cupon * a < anticipo:
        return None
    for _ in range(80):
        medio = (bajo + alto) / 2
        a, p = piernas(medio)
        if p - cupon * a < anticipo:
            bajo = medio
        else:
            alto = medio
    a, p = piernas((bajo + alto) / 2)
    return 1e4 * p / a


def pb_por_precio(n):
    p = num(n["precio"])
    if p is None:
        return None, ""
    nota = n["notacion_precio"].upper()
    if "BASIS" in nota or "BPS" in nota:
        return p, "precio en pb"
    plazo = n["plazo_anios"]
    if plazo == "" or plazo < 0.25:
        return None, "precio sin plazo"
    if 60 <= p <= 140:
        anticipo, como = (100 - p) / 100, "precio en puntos → modelo"
    elif 0.6 <= p <= 1.4:
        anticipo, como = 1 - p, "precio en fracción → modelo"
    else:
        return None, "precio no interpretado"
    cupon = leer_cupon(n["cupon"])
    if cupon is None:
        cupon, como = CUPON_SUPUESTO, como + " (cupón supuesto de 100 pb)"
    return diferencial_modelo(anticipo, cupon, plazo), como


def cupon_anterior(d):
    """Última fecha de cupón (20 de marzo, junio, septiembre o diciembre, movida al lunes si cae en
    fin de semana) igual o anterior a d."""
    fechas = []
    for y in (d.year - 1, d.year):
        for m in (3, 6, 9, 12):
            x = date(y, m, 20)
            while x.weekday() >= 5:
                x += timedelta(days=1)
            if x <= d:
                fechas.append(x)
    return max(fechas)


def candidatos_por_pago(n):
    """Los dos diferenciales que caben con el pago en efectivo: (si paga el comprador, si paga el vendedor)."""
    pago = num(n["pago"])
    if pago is None or "UWIN" in n["pago_tipo"].upper() or n["plazo_anios"] == "" or n["plazo_anios"] < 0.25:
        return None, None
    nocional = NOMINAL_TOPADO if n["nocional_topado"] else n["nocional"]
    dia = fecha_de(n["fecha_operacion"])
    if nocional == "" or nocional < 1e5 or dia is None:
        return None, None
    cupon = leer_cupon(n["cupon"]) or CUPON_SUPUESTO
    corrido = cupon * ((dia + timedelta(days=1)) - cupon_anterior(dia)).days / 360
    fraccion = pago / nocional
    return (diferencial_modelo(fraccion + corrido, cupon, n["plazo_anios"]),
            diferencial_modelo(corrido - fraccion, cupon, n["plazo_anios"]))


def pb_por_diferencial(n):
    valor = num(n["diferencial"])
    if valor is None or valor == 0:
        return None, ""
    return a_pb(valor, n["notacion_diferencial"])


def normalizar(fila, mapa):
    def v(campo):
        c = mapa.get(campo)
        return (fila.get(c) or "").strip() if c else ""

    ejecucion = fecha_de(v("ejecucion")) or fecha_de(fila.get("fecha_informe"))
    vencimiento = fecha_de(v("vencimiento"))
    plazo = round((vencimiento - ejecucion).days / 365.25, 3) if (ejecucion and vencimiento) else ""
    nocional = num(v("nocional"))
    n = {
        "fecha_informe": fila.get("fecha_informe", ""),
        "emisor": fila.get("emisor", ""),
        "pista": fila.get("pista", ""),
        "subyacente": v("subyacente"),
        "ejecucion": v("ejecucion"),
        "fecha_operacion": ejecucion.isoformat() if ejecucion else "",
        "accion": v("accion"),
        "evento": v("evento"),
        "vencimiento": vencimiento.isoformat() if vencimiento else v("vencimiento"),
        "plazo_anios": plazo,
        "nocional": nocional if nocional is not None else "",
        "nocional_topado": "sí" if "+" in v("nocional") else "",
        "moneda": v("moneda"),
        "precio": v("precio"),
        "notacion_precio": v("notacion_precio"),
        "diferencial": v("diferencial"),
        "notacion_diferencial": v("notacion_diferencial"),
        "cupon": v("cupon") or v("cupon_pata2"),
        "pago": v("pago"),
        "pago_tipo": v("pago_tipo"),
        "compensada": v("compensada"),
        "plataforma": v("plataforma"),
        "id_difusion": v("id_difusion"),
    }
    pb_p, como_p = pb_por_precio(n)
    pb_d, como_d = pb_por_diferencial(n)
    s1, s2 = candidatos_por_pago(n)
    n["pb_por_precio"] = round(pb_p, 2) if pb_p is not None else ""
    n["pb_por_diferencial"] = round(pb_d, 2) if pb_d is not None else ""
    n["pb_si_paga_comprador"] = round(s1, 2) if s1 is not None else ""
    n["pb_si_paga_vendedor"] = round(s2, 2) if s2 is not None else ""
    if pb_d is not None:
        n["pb"], n["metodo"] = round(pb_d, 2), "cotizado: " + como_d
    elif pb_p is not None:
        n["pb"], n["metodo"] = round(pb_p, 2), como_p
    else:
        n["pb"], n["metodo"] = "", como_p or como_d
    return n


def resolver_pagos(normalizadas):
    """Elige, para cada operación sin cotización, el diferencial del pago más cercano a las
    cotizaciones del mismo emisor en la semana (o en toda la historia, si esa semana no hay)."""
    cotizadas = defaultdict(list)
    for n in normalizadas:
        if n["metodo"].startswith("cotizado") and n["pb"] != "" and n["fecha_operacion"]:
            cotizadas[n["emisor"]].append((fecha_de(n["fecha_operacion"]), n["pb"]))
    for n in normalizadas:
        if n["pb"] != "":
            continue
        opciones = [x for x in (n["pb_si_paga_comprador"], n["pb_si_paga_vendedor"]) if x != ""]
        if not opciones:
            continue
        dia = fecha_de(n["fecha_operacion"])
        cerca = [pb for f, pb in cotizadas[n["emisor"]] if dia and abs((f - dia).days) <= VENTANA_ANCLA]
        todas = [pb for _, pb in cotizadas[n["emisor"]]]
        ancla = statistics.median(cerca) if cerca else (statistics.median(todas) if todas else None)
        if ancla is None and len(opciones) > 1:
            n["metodo"] = "pago ambiguo: sin cotizaciones del emisor"
            continue
        elegido = min(opciones, key=lambda x: abs(x - ancla)) if ancla is not None else opciones[0]
        n["pb"] = elegido
        n["metodo"] = "pago → modelo (" + ("nominal topado, 5 M" if n["nocional_topado"] else "nominal exacto") + ")"
    return normalizadas


def es_operacion(n):
    """Solo operaciones nuevas de compraventa: sin correcciones, cancelaciones ni novaciones."""
    return n["accion"].upper() in ("", "NEWT", "NEW", "N") and n["evento"].upper() in ("", "TRAD", "TRADE")


def resumir(normalizadas):
    grupos = defaultdict(list)
    for n in normalizadas:
        if es_operacion(n) and n["fecha_operacion"]:
            grupos[(n["fecha_operacion"], n["emisor"])].append(n)
    filas = []
    for (dia, emisor), lista in sorted(grupos.items()):
        cinco = [n for n in lista if n["plazo_anios"] != "" and CINCO_ANOS[0] <= n["plazo_anios"] <= CINCO_ANOS[1]
                 and n["pb"] != "" and 5 <= n["pb"] <= 5000]
        cinco.sort(key=lambda n: n["ejecucion"])
        pbs = [n["pb"] for n in cinco]
        nocional = sum(min(n["nocional"], NOMINAL_TOPADO) if n["nocional_topado"] else n["nocional"]
                       for n in lista if n["nocional"] != "")
        metodos = Counter(n["metodo"] for n in cinco)
        filas.append({
            "fecha": dia,
            "emisor": emisor,
            "operaciones": len(lista),
            "nominal_minimo_millones": round(nocional / 1e6, 1),
            "operaciones_5a": len(cinco),
            "cotizadas_5a": sum(1 for n in cinco if n["metodo"].startswith("cotizado")),
            "mediana_pb_5a": round(statistics.median(pbs), 1) if pbs else "",
            "minimo_pb_5a": round(min(pbs), 1) if pbs else "",
            "maximo_pb_5a": round(max(pbs), 1) if pbs else "",
            "ultima_pb_5a": round(pbs[-1], 1) if pbs else "",
            "metodo": metodos.most_common(1)[0][0] if metodos else "",
        })
    return filas


def escribir_csv(ruta, filas, campos):
    with ruta.open("w", encoding="utf-8", newline="") as f:
        escritor = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore", restval="")
        escritor.writeheader()
        escritor.writerows(filas)


def guardar_historia(nuevas):
    """Une las filas nuevas a la historia, sin duplicados, y la reescribe."""
    ruta = DATA / "dtcc_cds_operaciones.csv"
    previas, campos = [], list(META)
    if ruta.exists():
        with ruta.open(encoding="utf-8", newline="") as f:
            lector = csv.DictReader(f)
            campos = list(lector.fieldnames or META)
            previas = list(lector)
    vistos, todas = set(), []
    for fila in previas + nuevas:
        clave = json.dumps({k: v for k, v in fila.items() if v not in ("", None) and k != "pista"},
                           sort_keys=True, ensure_ascii=False)   # la pista puede cambiar al releer
        if clave in vistos:
            continue
        vistos.add(clave)
        todas.append(fila)
        for k in fila:
            if k not in campos:
                campos.append(k)
    escribir_csv(ruta, todas, campos)
    return todas, campos


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    limite = time.monotonic() + PRESUPUESTO
    estado = {"ejecucion_utc": ahora(), "agente": AGENTE,
              "fuente": "DTCC, informes acumulados de la SEC, clase CREDITS", "peticiones": []}
    diag = {"ejecucion_utc": estado["ejecucion_utc"]}
    fechas = cargar_json("dtcc_fechas.json", {})
    nuevas = []
    try:
        hoy = datetime.now(timezone.utc).date()
        ventana = [hoy - timedelta(days=d) for d in range(1, DIAS_ATRAS + 1)]
        pendientes = [f for f in ventana if f.weekday() < 5 and not (
            fechas.get(f.isoformat(), {}).get("http") == 200 and fechas[f.isoformat()].get("lectura", 1) >= LECTURA)]
        plantilla = next((v.get("plantilla") for v in fechas.values() if v.get("plantilla")), None)
        candidatas = [plantilla] if plantilla else list(PLANTILLAS)
        probadas = 0
        for f in pendientes:
            if time.monotonic() > limite:
                estado["aviso"] = "presupuesto de tiempo agotado; el resto, en la próxima ejecución"
                break
            if plantilla is None and probadas >= FECHAS_DE_PRUEBA:
                url = CONTROL.format(f=pendientes[0])
                control = pedir(url, estado["peticiones"], limite)
                estado["control_cftc"] = {"url": url, "respondio": control is not None}
                estado["aviso"] = "ninguna dirección de la SEC respondió en los días de prueba"
                break
            contenido, usada = None, None
            for p in candidatas:
                contenido = pedir(p.format(f=f), estado["peticiones"], limite)
                time.sleep(PAUSA)
                if contenido is not None:
                    usada = p
                    break
            probadas += 1
            if contenido is None:
                ultimo = estado["peticiones"][-1]["http"] if estado["peticiones"] else None
                previa = fechas.get(f.isoformat(), {})
                if previa.get("http") == 200:      # una relectura fallida no borra la lectura buena
                    previa["relectura_fallida"] = ultimo
                else:
                    fechas[f.isoformat()] = {"http": ultimo}
                continue
            if not zipfile.is_zipfile(io.BytesIO(contenido)):
                estado["peticiones"][-1]["inicio"] = contenido[:400].decode("utf-8", "replace")
                raise Rechazo("la respuesta no es un zip: posible página de control; no se insiste")
            plantilla, candidatas = usada, [usada]
            nombre, filas, halladas = leer_informe(contenido, f, diag)
            nuevas += halladas
            fechas[f.isoformat()] = {"http": 200, "fichero": nombre, "filas": filas,
                                     "coincidencias": dict(Counter(h["emisor"] for h in halladas)),
                                     "plantilla": usada, "lectura": LECTURA}
        leidos = [k for k, v in fechas.items() if v.get("http") == 200]
        estado["resultado"] = "OK" if leidos else "SIN INFORME"
    except Rechazo as e:
        estado.update(resultado="RECHAZO", error=str(e))
    except Exception as e:  # cualquier otro fallo queda escrito
        estado.update(resultado="ERROR", error=f"{type(e).__name__}: {e}")

    try:
        todas, campos = guardar_historia(nuevas)
        mapa = mapa_de(campos)
        normalizadas = resolver_pagos([normalizar(f, mapa) for f in todas])
        orden = ["fecha_operacion", "emisor", "pista", "subyacente", "ejecucion", "accion", "evento",
                 "vencimiento", "plazo_anios", "nocional", "nocional_topado", "moneda", "precio",
                 "notacion_precio", "diferencial", "notacion_diferencial", "cupon", "pago", "pago_tipo",
                 "compensada", "plataforma", "pb", "metodo", "pb_por_precio", "pb_por_diferencial",
                 "pb_si_paga_comprador", "pb_si_paga_vendedor", "id_difusion", "fecha_informe"]
        normalizadas.sort(key=lambda n: (n["emisor"], n["ejecucion"]))
        escribir_csv(DATA / "dtcc_cds_normalizado.csv", normalizadas, orden)
        resumen = resumir(normalizadas)
        escribir_csv(DATA / "dtcc_cds_resumen.csv", resumen, ["fecha", "emisor", "operaciones",
                     "nominal_minimo_millones", "operaciones_5a", "cotizadas_5a", "mediana_pb_5a", "minimo_pb_5a",
                     "maximo_pb_5a", "ultima_pb_5a", "metodo"])
        ultimo = {}
        for r in resumen:
            if r["mediana_pb_5a"] != "":
                ultimo.setdefault(r["emisor"], []).append(r)
        guardar_json("dtcc_resumen.json", {
            "actualizado_utc": estado["ejecucion_utc"],
            "unidades": "puntos básicos; diferencial a la par a cinco años deducido de la cinta",
            "version": "v2 (5-dic-2026): cotización o pago en efectivo con cupón corrido; validada con error mediano de 0,2 pb",
            "modelo": {"tipo_sin_riesgo": TIPO_LIBRE, "recuperacion": RECUPERACION,
                       "cupon_supuesto": CUPON_SUPUESTO, "plazo_cinco_anos": CINCO_ANOS,
                       "nominal_topado": NOMINAL_TOPADO, "ventana_ancla_dias": VENTANA_ANCLA},
            "emisores": {e: {"ultima": l[-1], "anterior": l[-2] if len(l) > 1 else None}
                         for e, l in ultimo.items()},
        })
        diag["mapa_de_columnas"] = mapa
        estado.update(operaciones_en_historia=len(todas), filas_nuevas=len(nuevas),
                      por_emisor=dict(Counter(f["emisor"] for f in nuevas)))
    except Exception as e:
        estado["error_al_guardar"] = f"{type(e).__name__}: {e}"

    diag["identificadores"] = {k: c.most_common(25) for k, c in diag.pop("_contadores", {}).items()}
    diag["coincidencias_muestra"] = [{k: v for k, v in f.items() if v} for f in nuevas[:6]]
    guardar_json("dtcc_fechas.json", dict(sorted(fechas.items())))
    guardar_json("dtcc_diagnostico.json", diag)
    guardar_json("dtcc_estado.json", estado)
    print(json.dumps({k: v for k, v in estado.items() if k != "peticiones"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
