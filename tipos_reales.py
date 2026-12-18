"""Mensajero · los tipos reales por dentro (DKW) y el tipo neutral (r*).

Qué trae y por qué:
- La descomposición D'Amico-Kim-Wei (DKW) que publica la Junta de la Reserva Federal. Parte los
  rendimientos del Tesoro y la inflación descontada (compensación por inflación) en sus piezas: tipo
  real a corto esperado, prima por plazo real, inflación esperada, prima de riesgo de inflación y
  prima de liquidez de los TIPS (los bonos ligados a la inflación). Datos diarios desde 1983; la Fed
  los pone al día una vez al mes, hacia el cuarto día hábil, hasta el último día hábil del mes previo.
- Las estimaciones del tipo de interés natural (r*, el tipo real que ni frena ni acelera la
  economía) de los modelos Holston-Laubach-Williams (HLW) y Laubach-Williams (LW), que publica la
  Fed de Nueva York cada trimestre.

Primera versión (18-dic-2026). Desde el taller del comité no se ven estos ficheros (la red del
espacio de trabajo no llega a la Fed), así que el programa no da nada por supuesto: guarda las
fuentes tal cual, reconoce las columnas por su nombre con cautela, comprueba si las piezas suman lo
que deben (los cuadres) y escribe un diagnóstico con cabeceras y muestras.

Versión 1.1 (18-dic-2026), ajustada al formato real que trajo la primera ejecución: lee los nombres
con puntos de DKW («exp.real.short.rate.5»), distingue el dato observado («raw») del ajustado por
el modelo («fitted»), busca el país de cada columna de r* también en la fila de debajo de su
cabecera («Natural Rate (r*)» sobre US, Canada y Euro Area) y vuelve a procesar las fuentes cuando
cambia la versión del programa, aunque la Fed no haya cambiado el fichero.

Ética, la misma del resto del Mensajero: se identifica siempre con su propio nombre; pregunta antes
si el fichero ha cambiado (If-None-Match e If-Modified-Since) para no bajarlo en balde; espera entre
peticiones; y si un sitio rechaza la descarga (401, 403, 407, 429, 451) o responde con algo que no es
el fichero, no insiste ni vuelve a ese sitio en la misma ejecución: lo deja escrito y sigue con el
otro. Un 404 en la dirección principal de DKW se prueba una sola vez con la grafía del nombre que
muestra la propia página de la Fed (DKW-updates.csv). Reintenta dos veces solo ante fallos de red o
del servidor (5xx). Lo llama descargar_acm.py al final, con el reloj de toda la ejecución: si no le
queda tiempo, no empieza y lo deja escrito.

Usa la biblioteca estándar de Python y, para los Excel de la Fed de Nueva York, openpyxl.

Archivos que produce (en data/):
- dkw_bruto.csv: el fichero de la Fed, tal cual. Es la fuente; lo demás se rehace con él.
- dkw_ultimos.csv: las últimas 600 sesiones, con la fecha en formato ISO y las columnas numéricas.
- dkw_resumen.json: última fecha; para cada columna, su lectura (plazo y componente), el último
  valor, las variaciones a 1, 3 y 12 meses y el máximo y el mínimo de 52 semanas; y los cuadres.
- dkw_diagnostico.json: líneas previas a la cabecera, columnas, muestras y escala de cada columna.
- rstar_hlw_<hoja>.csv y rstar_lw_<hoja>.csv: cada hoja de los Excel, celda a celda (la fuente).
- rstar.csv: la serie de r* de Estados Unidos de cada modelo (modelo, trimestre, fecha, valor).
- rstar_resumen.json y rstar_diagnostico.json: último trimestre de cada modelo, las columnas de r*
  que encontró, con su país y sus etiquetas, y las primeras filas de cada hoja.
- reales_fuentes.json: huella (SHA-256), ETag y Last-Modified de cada fichero leído.
- reales_estado.json: resultado de la ejecución, también cuando falla.
"""
import csv
import hashlib
import io
import json
import re
import statistics
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

AGENTE = "mensajero-fed/1.1 (+https://github.com/Dunedario/mensajero-fed)"
VERSION = "tipos_reales v1.1 (18-dic-2026)"
DATA = Path(__file__).resolve().parent / "data"
DKW_URLS = [
    "https://www.federalreserve.gov/econres/notes/feds-notes/DKW_updates.csv",
    "https://www.federalreserve.gov/econres/notes/feds-notes/DKW-updates.csv",  # solo tras un 404
]
RSTAR = {
    "HLW": "https://www.newyorkfed.org/medialibrary/media/research/economists/williams/data/"
           "Holston_Laubach_Williams_current_estimates.xlsx",
    "LW": "https://www.newyorkfed.org/medialibrary/media/research/economists/williams/data/"
          "Laubach_Williams_current_estimates.xlsx",
}
PAUSA = 2.0               # segundos entre peticiones
PRESUPUESTO = 3 * 60      # segundos como máximo para todo el módulo
MARGEN_MINIMO = 20        # con menos segundos por delante, no empieza
ESPERA_RED = 45           # segundos de espera de cada conexión
RECHAZOS = {401, 403, 407, 429, 451}
FILAS_ULTIMAS = 600       # sesiones que van a dkw_ultimos.csv
FILAS_ARRIBA = 6          # filas que se miran encima de una cabecera de r* para hallar su país

FORMATOS_FECHA = ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%Y%m%d", "%d-%b-%Y", "%d-%b-%y", "%b %d, %Y",
                  "%m/%d/%y", "%Y-%m-%d %H:%M:%S")
FALTAS = {"", ".", "NA", "N/A", "NAN", "ND", "#N/A", "NULL", "-"}

# Lectura de las columnas de DKW por su nombre. El orden importa: la primera regla que casa manda.
COMPONENTES = [
    ("prima_liquidez_tips", r"liquid|(?<![a-z])lp(?![a-z])|(?<![a-z])liq(?![a-z])"),
    ("prima_riesgo_inflacion", r"infl\w*[ _-]*risk|risk[ _-]*prem\w*[ _-]*(of[ _-]*)?infl|(?<![a-z])irp(?![a-z])"),
    ("prima_plazo_real", r"real[ _-]*term|(?<![a-z])rtp(?![a-z])|real[ _-]*tp(?![a-z])"),
    ("tipo_real_esperado", r"exp\w*[ _-]*real|real[ _-]*(exp\w*[ _-]*)?short|(?<![a-z])e?rsr(?![a-z])|"
                           r"(?<![a-z])err(?![a-z])"),
    ("inflacion_esperada", r"infl\w*[ _-]*exp|exp\w*[ _-]*infl|(?<![a-z])ei(?![a-z])|expinf"),
    ("compensacion_inflacion", r"compens|break[ _-]*even|(?<![a-z])bei?(?![a-z])|(?<![a-z])ic(?![a-z])"),
    ("rendimiento_real", r"real[ _-]*yield|tips[ _-]*yield|(?<![a-z])ry(?![a-z])"),
    ("prima_plazo_nominal", r"term[ _-]*prem|(?<![a-z])tp(?![a-z])"),
    ("rendimiento_nominal", r"nominal|(?<![a-z])nom(?![a-z])|treasury|(?<![a-z])yield"),
]
# Una columna «ajustada por liquidez» no es la prima de liquidez, aunque nombre la liquidez.
PATRON_AJUSTADA = re.compile(r"adjust|adj\b|ex[ _-]?liq|excl|remov|net of|w/o|without", re.I)
# Identidades del modelo: total = suma de piezas. La prima de liquidez (signo None) puede sumar,
# restar o no estar, según el fichero dé el rendimiento de los TIPS o el ajustado por liquidez.
IDENTIDADES = [
    ("compensacion_inflacion", [("inflacion_esperada", 1), ("prima_riesgo_inflacion", 1),
                                ("prima_liquidez_tips", None)]),
    ("rendimiento_nominal", [("tipo_real_esperado", 1), ("prima_plazo_real", 1), ("inflacion_esperada", 1),
                             ("prima_riesgo_inflacion", 1)]),
    ("rendimiento_real", [("tipo_real_esperado", 1), ("prima_plazo_real", 1), ("prima_liquidez_tips", None)]),
]

PATRON_RSTAR = re.compile(r"(?<![a-z])r\s*\*|(?<![a-z])r[\s_-]*star|natural\s+rate", re.I)
PATRON_COLUMNA_FECHA = re.compile(r"^\s*(date|quarter|period|fecha|time|obs)", re.I)
PATRON_EEUU = re.compile(r"\bu\.\s?s\b|united\s+states|\busa\b", re.I)
PATRON_US = re.compile(r"\bUS\b")
PATRON_OTRAS = [("Canadá", re.compile(r"canad", re.I)), ("Zona del euro", re.compile(r"euro", re.I)),
                ("Reino Unido", re.compile(r"\bu\.?k\b|united\s+kingdom", re.I))]
PATRON_UNA_COLA = re.compile(r"one[\s-]*sided|filtered|real[\s-]*time", re.I)
PATRON_DOS_COLAS = re.compile(r"two[\s-]*sided|smoothed", re.I)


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


def cargar_json(nombre, defecto):
    ruta = DATA / nombre
    if ruta.exists():
        try:
            return json.loads(ruta.read_text(encoding="utf-8"))
        except ValueError:
            return defecto
    return defecto


def redondo(valor, cifras=4):
    return None if valor is None else round(float(valor), cifras)


# ---------------------------------------------------------------------------------------------
# Descarga educada
# ---------------------------------------------------------------------------------------------
def pedir(url, fuentes, registro, limite, vetados, condicional):
    """Devuelve (contenido, info). contenido es None si el fichero no ha cambiado (304), si no
    existe (404 u otro 4xx que no es rechazo), si la red falla tres veces o si el sitio ya rechazó
    o no dio el fichero en esta ejecución. Ante un rechazo lanza Rechazo y veta el sitio."""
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
                vetados[sitio] = f"rechazó con HTTP {e.code} ({url})"
                raise Rechazo(f"HTTP {e.code} en {url}")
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


def anotar_fuente(fuentes, url, info, procesado):
    fuentes[url] = {"sha256": info.get("sha256"), "bytes": info.get("bytes"), "etag": info.get("etag"),
                    "last_modified": info.get("last_modified"), "descargado_utc": ahora(),
                    "procesado": procesado, "version": VERSION}


def ya_procesado(fuentes, url, info):
    """El servidor no siempre contesta 304: si la huella es la del último fichero leído con esta misma
    versión del programa, no se rehace nada."""
    previo = fuentes.get(url, {})
    return (bool(previo.get("procesado")) and previo.get("sha256") == info.get("sha256")
            and previo.get("version") == VERSION)


# ---------------------------------------------------------------------------------------------
# DKW
# ---------------------------------------------------------------------------------------------
def decodificar(contenido):
    for codificacion in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return contenido.decode(codificacion)
        except UnicodeDecodeError:
            continue
    raise NoEsElFichero("no se puede leer como texto")


def parece_html(texto):
    cabeza = texto.lstrip()[:400].lower()
    return cabeza.startswith("<!doctype") or cabeza.startswith("<html") or "<head" in cabeza or "<body" in cabeza


def leer_fecha(texto):
    if isinstance(texto, datetime):
        return texto.date()
    if isinstance(texto, date):
        return texto
    t = str(texto).strip().strip('"')
    if not t:
        return None
    for formato in FORMATOS_FECHA:
        try:
            return datetime.strptime(t, formato).date()
        except ValueError:
            pass
    return None


def leer_numero(texto):
    if isinstance(texto, (int, float)) and not isinstance(texto, bool):
        return float(texto)
    t = str(texto).strip().strip('"')
    if t.upper() in FALTAS:
        return None
    try:
        return float(t.replace(",", ""))
    except ValueError:
        return None


def delimitador(texto):
    lineas = [linea for linea in texto.splitlines() if linea.strip()][:40]
    cuentas = {d: sum(linea.count(d) for linea in lineas) for d in (",", ";", "\t")}
    return max(cuentas, key=cuentas.get) if any(cuentas.values()) else ","


def separar(texto):
    """Busca la primera fila que empieza por una fecha y lleva algún número: ahí empiezan los datos;
    la fila anterior, si no es una fecha, es la cabecera; lo de antes son líneas de presentación."""
    lector = csv.reader(io.StringIO(texto), delimiter=delimitador(texto))
    filas = [f for f in lector if any(c.strip() for c in f)]
    for i, fila in enumerate(filas):
        if fila and leer_fecha(fila[0]) and any(leer_numero(c) is not None for c in fila[1:]):
            if i > 0 and not leer_fecha(filas[i - 1][0]):
                return filas[:i - 1], filas[i - 1], filas[i:]
            return filas[:i], None, filas[i:]
    raise NoEsElFichero("ninguna fila empieza por una fecha seguida de números")


def nombres_de(cabecera, ancho):
    nombres, vistos = [], {}
    for j in range(1, ancho):
        nombre = (cabecera[j].strip() if cabecera and j < len(cabecera) else "") or f"columna_{j}"
        vistos[nombre] = vistos.get(nombre, 0) + 1
        nombres.append(nombre if vistos[nombre] == 1 else f"{nombre}_{vistos[nombre]}")
    return nombres


def horizonte_de(nombre):
    """Plazo en años que nombra la columna: «5a10» es el plazo a plazo de 5 a 10 años («5-to-10-yr»,
    «5y5y», «5F5», «forward»); si no, el primero de 10, 5 y 2; si no, el número que aparezca."""
    n = nombre.lower()
    numeros = re.findall(r"(?<!\d)(\d{1,2})(?!\d)", n)
    if ("5" in numeros and "10" in numeros) or numeros.count("5") >= 2 or re.search(r"forward|fwd", n):
        return "5a10"
    for plazo in ("10", "5", "2"):
        if plazo in numeros:
            return plazo
    return numeros[0] if numeros else None


def normalizado(nombre):
    """Minúsculas y separadores (puntos y guiones bajos) convertidos en espacios: «exp.real.short.rate.5»
    se lee «exp real short rate 5»."""
    return re.sub(r"[._]+", " ", nombre.lower())


def medida_de(nombre):
    """«observada» para el dato de mercado («raw»), «modelo» para el ajustado («fitted»); si no, None."""
    n = normalizado(nombre)
    if re.search(r"\b(raw|observed|actual|market)\b", n):
        return "observada"
    if re.search(r"\b(fitted|model|implied|estimated)\b", n):
        return "modelo"
    return None


def componente_de(nombre):
    n = normalizado(nombre)
    ajustada = bool(PATRON_AJUSTADA.search(n))
    for componente, patron in COMPONENTES:
        if componente == "prima_liquidez_tips" and ajustada:
            continue
        if re.search(patron, n):
            return componente
    return None


def valor_en(serie, objetivo):
    """Último valor con fecha igual o anterior a objetivo (serie: lista ordenada de (fecha, valor))."""
    elegido = None
    for f, v in serie:
        if f > objetivo:
            break
        if v is not None:
            elegido = (f, v)
    return elegido


def cuadres(lecturas, filas, escala):
    """Comprueba las identidades del modelo con las últimas 250 filas, plazo a plazo y para cada total.
    El total del modelo («fitted», o sin indicación) debe cuadrar exactamente: mediana del residuo hasta
    0,01 y máximo hasta 0,05 (en puntos porcentuales; cien veces más si el fichero va en puntos
    básicos). El observado («raw») difiere del modelo por su error de ajuste: se da por coherente si la
    mediana de ese error no pasa de 0,5. Para la prima de liquidez prueba las tres posibilidades (suma,
    resta, no está) y se queda con la que mejor cuadra."""
    totales = dict(IDENTIDADES)
    por_plazo = {}
    for nombre, lectura in lecturas.items():
        if lectura["horizonte"] and lectura["componente"]:
            por_plazo.setdefault(lectura["horizonte"], []).append(
                (nombre, lectura["componente"], lectura.get("medida")))
    ultimas = filas[-250:]
    resultado = {}
    for plazo, columnas in sorted(por_plazo.items()):
        piezas, medidas = {}, {}
        for nombre, componente, medida in columnas:
            if componente in totales:
                continue
            if componente not in piezas or (medida == "modelo" and medidas[componente] != "modelo"):
                piezas[componente], medidas[componente] = nombre, medida
        for total, componente, medida in columnas:
            if componente not in totales:
                continue
            sumandos = totales[componente]
            presentes = [(c, s) for c, s in sumandos if c in piezas]
            variantes = [[]]
            for c, s in presentes:
                opciones = [s] if s is not None else [1, -1, 0]
                variantes = [v + [(c, o)] for v in variantes for o in opciones]
            mejor = None
            for variante in variantes:
                activos = [(c, s) for c, s in variante if s != 0]
                if len(activos) < 2:
                    continue
                residuos = []
                for _, valores in ultimas:
                    t = valores.get(total)
                    partes = [valores.get(piezas[c]) for c, _ in activos]
                    if t is None or any(p is None for p in partes):
                        continue
                    residuos.append(t - sum(s * p for (_, s), p in zip(activos, partes)))
                if not residuos:
                    continue
                tamano = statistics.median(abs(r) for r in residuos)
                if mejor is None or tamano < mejor["residuo_mediano"]:
                    mejor = {"total": total,
                             "suma": " ".join(("+ " if s > 0 else "- ") + piezas[c] for c, s in activos),
                             "fuera": [piezas[c] for c, s in variante if s == 0],
                             "filas": len(residuos), "residuo_mediano": round(tamano, 5),
                             "residuo_maximo": round(max(abs(r) for r in residuos), 5),
                             "residuo_medio": round(statistics.fmean(residuos), 5)}
            if not mejor:
                continue
            if medida == "observada":
                mejor["tipo"] = "aproximada: dato de mercado frente a las piezas del modelo (error de ajuste)"
                mejor["cuadra"] = mejor["residuo_mediano"] <= 0.5 * escala
            else:
                mejor["tipo"] = "exacta: identidad del modelo"
                mejor["cuadra"] = (mejor["residuo_mediano"] <= 0.01 * escala
                                   and mejor["residuo_maximo"] <= 0.05 * escala)
            mejor["faltan"] = [c for c, _ in sumandos if c not in piezas]
            clave = f"{plazo} · {componente}" + (f" · {medida}" if medida else "")
            if clave in resultado:
                clave += f" · {total}"
            resultado[clave] = mejor
    return resultado


def procesar_dkw(contenido, info):
    texto = decodificar(contenido)
    if parece_html(texto):
        raise NoEsElFichero("la respuesta es una página web, no el CSV")
    previas, cabecera, datos = separar(texto)
    ancho = max(len(f) for f in datos)
    nombres = nombres_de(cabecera, ancho)
    por_fecha = {}
    for fila in datos:
        f = leer_fecha(fila[0]) if fila else None
        if f is None:
            continue
        por_fecha[f] = {nombre: leer_numero(fila[j + 1]) if j + 1 < len(fila) else None
                        for j, nombre in enumerate(nombres)}
    filas = sorted(por_fecha.items())
    if len(filas) < 20:
        raise NoEsElFichero(f"solo {len(filas)} filas con fecha")
    numericas = [n for n in nombres if sum(1 for _, v in filas[-250:] if v.get(n) is not None) >= 5]
    if not numericas:
        raise NoEsElFichero("ninguna columna con números")
    lecturas = {n: {"horizonte": horizonte_de(n), "componente": componente_de(n), "medida": medida_de(n)}
                for n in numericas}
    tamano = {}
    for n in numericas:
        valores = [abs(v[n]) for _, v in filas[-250:] if v.get(n) is not None]
        tamano[n] = redondo(statistics.median(valores)) if valores else None
    en_basicos = statistics.median([t for t in tamano.values() if t is not None]) > 25
    escala = 100.0 if en_basicos else 1.0

    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / "dkw_bruto.csv").write_bytes(contenido)
    with open(DATA / "dkw_ultimos.csv", "w", newline="", encoding="utf-8") as salida:
        w = csv.writer(salida)
        w.writerow(["DATE"] + numericas)
        for f, v in filas[-FILAS_ULTIMAS:]:
            w.writerow([f.isoformat()] + ["" if v.get(n) is None else f"{v[n]:.4f}" for n in numericas])

    ultima = filas[-1][0]
    columnas = {}
    for n in numericas:
        serie = [(f, v.get(n)) for f, v in filas]
        actual = valor_en(serie, ultima)
        if not actual:
            continue
        datos_n = {"horizonte": lecturas[n]["horizonte"], "componente": lecturas[n]["componente"],
                   "medida": lecturas[n]["medida"], "fecha": actual[0].isoformat(), "ultimo": redondo(actual[1])}
        for etiqueta, dias in (("1_mes", 30), ("3_meses", 91), ("12_meses", 365)):
            antes = valor_en(serie, ultima - timedelta(days=dias))
            datos_n["variacion_" + etiqueta] = redondo(actual[1] - antes[1]) if antes else None
        ventana = [(f, x) for f, x in serie if x is not None and f > ultima - timedelta(days=365)]
        if ventana:
            fmax = max(ventana, key=lambda z: z[1])
            fmin = min(ventana, key=lambda z: z[1])
            datos_n.update(maximo_52s=redondo(fmax[1]), fecha_maximo_52s=fmax[0].isoformat(),
                           minimo_52s=redondo(fmin[1]), fecha_minimo_52s=fmin[0].isoformat())
        columnas[n] = datos_n
    resumen = {
        "actualizado_utc": ahora(), "version": VERSION, "fuente": info.get("url"),
        "primera_fecha": filas[0][0].isoformat(), "ultima_fecha": ultima.isoformat(), "filas": len(filas),
        "unidades_deducidas": "puntos básicos" if en_basicos else "puntos porcentuales",
        "lectura_de_columnas": "por su nombre; la confirman o la desmienten los cuadres",
        "columnas": columnas, "cuadres": cuadres(lecturas, filas, escala),
    }
    guardar_json("dkw_resumen.json", resumen)
    guardar_json("dkw_diagnostico.json", {
        "actualizado_utc": resumen["actualizado_utc"], "bytes": len(contenido), "sha256": info.get("sha256"),
        "lineas_previas": [",".join(f) for f in previas[:20]],
        "cabecera": cabecera, "columnas_numericas": numericas, "lectura_de_columnas": lecturas,
        "mediana_absoluta_ultimo_ano": tamano,
        "primeras_filas": [",".join(f) for f in datos[:3]], "ultimas_filas": [",".join(f) for f in datos[-3:]],
    })
    return {"resultado": "OK", "ultima_fecha": resumen["ultima_fecha"], "filas": len(filas),
            "columnas": len(numericas), "unidades": resumen["unidades_deducidas"],
            "cuadres_buenos": sum(1 for c in resumen["cuadres"].values() if c["cuadra"]),
            "cuadres_probados": len(resumen["cuadres"])}


def traer_dkw(fuentes, registro, limite, vetados):
    hay_salida = (DATA / "dkw_bruto.csv").exists() and (DATA / "dkw_resumen.json").exists()
    for i, url in enumerate(DKW_URLS):
        contenido, info = pedir(url, fuentes, registro, limite, vetados, condicional=hay_salida)
        http = info.get("http")
        if http == 304:
            return {"resultado": "SIN CAMBIOS", "url": url, "como": "la Fed respondió que no ha cambiado (304)"}
        if http == "no pedido":
            return {"resultado": "NO PEDIDO", "url": url, "motivo": info.get("motivo")}
        if contenido is None:
            if http == 404 and i == 0:
                time.sleep(PAUSA)
                continue
            return {"resultado": "SIN FICHERO", "url": url, "http": http, "avisos": info.get("avisos")}
        if hay_salida and ya_procesado(fuentes, url, info):
            return {"resultado": "SIN CAMBIOS", "url": url, "como": "misma huella que el último fichero leído"}
        try:
            resultado = procesar_dkw(contenido, info)
        except NoEsElFichero as e:
            vetados[urlparse(url).netloc] = f"DKW no dio el fichero: {e}"
            return {"resultado": "NO ES EL FICHERO", "url": url, "motivo": str(e), "bytes": len(contenido),
                    "sha256": info.get("sha256"), "inicio": contenido[:1500].decode("utf-8", "replace")}
        anotar_fuente(fuentes, url, info, True)
        for otra in DKW_URLS:
            if otra != url:
                fuentes.pop(otra, None)
        resultado["url"] = url
        return resultado
    return {"resultado": "SIN FICHERO", "http": 404}


# ---------------------------------------------------------------------------------------------
# r* (HLW y LW)
# ---------------------------------------------------------------------------------------------
def texto_de(valor):
    if valor is None:
        return ""
    if isinstance(valor, datetime):
        return valor.date().isoformat() if valor.time() == datetime.min.time() else valor.isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor)


def leer_excel(contenido):
    import openpyxl
    libro = openpyxl.load_workbook(io.BytesIO(contenido), data_only=True)
    hojas = []
    for hoja in libro.worksheets:
        celdas = [list(fila) for fila in hoja.iter_rows(values_only=True)]
        fusion = {}
        for rango in hoja.merged_cells.ranges:
            valor = hoja.cell(rango.min_row, rango.min_col).value
            for r in range(rango.min_row, rango.max_row + 1):
                for c in range(rango.min_col, rango.max_col + 1):
                    fusion[(r - 1, c - 1)] = valor
        hojas.append((hoja.title, celdas, fusion))
    return hojas


def celda(celdas, fusion, r, c):
    if r < 0 or c < 0 or r >= len(celdas) or c >= len(celdas[r]):
        return fusion.get((r, c))
    valor = celdas[r][c]
    return fusion.get((r, c)) if valor is None else valor


def trimestre_de(valor):
    """Devuelve (año, trimestre) o None. Acepta fechas, números de serie de Excel, '1961Q1',
    '1961:Q1', 'Q1 1961' y años decimales (1961.25)."""
    if isinstance(valor, datetime):
        valor = valor.date()
    if isinstance(valor, date):
        return valor.year, (valor.month - 1) // 3 + 1
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        if 10000 < valor < 80000:  # número de serie de Excel
            f = date(1899, 12, 30) + timedelta(days=int(valor))
            return f.year, (f.month - 1) // 3 + 1
        if 1900 <= valor < 2200:
            anio = int(valor)
            fraccion = round((valor - anio) * 4)
            if abs((valor - anio) * 4 - fraccion) < 0.01 and 0 <= fraccion <= 3:
                return anio, fraccion + 1
        return None
    t = str(valor).strip()
    m = re.match(r"^(\d{4})\s*[:.\-/ ]?\s*[Qq]\s*([1-4])$", t) or re.match(r"^[Qq]\s*([1-4])\s*[:.\-/ ]?\s*(\d{4})$", t)
    if m:
        a, b = m.groups()
        return (int(a), int(b)) if len(a) == 4 else (int(b), int(a))
    f = leer_fecha(t)
    return (f.year, (f.month - 1) // 3 + 1) if f else None


def un_pais(texto):
    """El país que nombra una etiqueta, si nombra uno solo (un título que nombra varios no cuenta)."""
    t = texto_de(texto)
    hallados = set()
    if PATRON_EEUU.search(t) or PATRON_US.search(t):
        hallados.add("Estados Unidos")
    for nombre, patron in PATRON_OTRAS:
        if patron.search(t):
            hallados.add(nombre)
    return next(iter(hallados)) if len(hallados) == 1 else None


def es_cabecera_rstar(valor):
    return isinstance(valor, str) and len(valor) <= 40 and bool(PATRON_RSTAR.search(valor))


def repartir(columnas, vistas, regla):
    """Reparte las etiquetas de encima de una fila de cabeceras entre sus columnas de r*. Regla
    «izquierda»: cada etiqueta es de la columna de r* que tiene en su columna o a su izquierda (las
    que quedan antes de la primera, de la primera). Regla «derecha»: la simétrica. Dentro de cada
    columna, primero las etiquetas más cercanas."""
    reparto = {c: [] for c in columnas}
    for rr, cc, t in vistas:
        if regla == "izquierda":
            duenas = [c for c in columnas if c <= cc]
            duena = max(duenas) if duenas else columnas[0]
        else:
            duenas = [c for c in columnas if c >= cc]
            duena = min(duenas) if duenas else columnas[-1]
        reparto[duena].append((rr, cc, t))
    for c in columnas:
        reparto[c].sort(key=lambda e: (-e[0], abs(e[1] - c)))
    return reparto


def pais_de_bloque(etiquetas):
    for _, _, t in etiquetas:
        pais = un_pais(t)
        if pais:
            return pais
    return None


def serie_bajo(celdas, fusion, r, c):
    columna_fecha = 0
    for cc in range(c - 1, -1, -1):
        if (PATRON_COLUMNA_FECHA.search(texto_de(celda(celdas, fusion, r, cc)))
                or PATRON_COLUMNA_FECHA.search(texto_de(celda(celdas, fusion, r + 1, cc)))):
            columna_fecha = cc
            break
    serie, vacias = [], 0
    for rr in range(r + 1, len(celdas)):
        q = trimestre_de(celda(celdas, fusion, rr, columna_fecha))
        x = leer_numero(celda(celdas, fusion, rr, c)) if q else None
        if q and x is not None:
            serie.append((q, x))
            vacias = 0
        elif serie:
            vacias += 1
            if vacias >= 3:
                break
    return serie


def candidatas_rstar(hojas):
    """Todas las columnas con cabecera de r* y al menos ocho trimestres debajo, con su país. Una
    cabecera puede abarcar varias columnas, con los países en la fila de debajo («Natural Rate (r*)»
    sobre US, Canada y Euro Area): entonces cada columna es una candidata, con el país que lleva
    debajo. Si no, el país sale del propio rótulo («r* (U.S.)»), de las etiquetas de encima repartidas
    por bloques o, en último término, del nombre de la hoja. De las dos reglas de reparto vale la que
    da a cada columna un país distinto; si ninguna lo logra, la de la izquierda."""
    encontradas = []
    for titulo, celdas, fusion in hojas:
        for r, fila in enumerate(celdas):
            cabeceras = [c for c, v in enumerate(fila) if es_cabecera_rstar(v)]
            if not cabeceras:
                continue
            debajo = celdas[r + 1] if r + 1 < len(celdas) else []

            def pais_debajo(cc):
                return un_pais(debajo[cc]) if cc < len(debajo) and isinstance(debajo[cc], str) else None

            columnas = []
            for c in cabeceras:
                columnas.append((c, c, pais_debajo(c)))
                cc = c + 1
                while (cc < len(debajo) and (cc >= len(fila) or fila[cc] is None or fusion.get((r, cc)) == fila[c])
                       and pais_debajo(cc)):
                    columnas.append((cc, c, pais_debajo(cc)))
                    cc += 1
            todas = [col for col, _, _ in columnas]
            arriba = range(max(0, r - FILAS_ARRIBA), r)
            ancho = max([len(celdas[rr]) for rr in arriba] + [len(fila)])
            vistas = []
            for rr in arriba:
                for cc in range(ancho):
                    t = texto_de(celda(celdas, fusion, rr, cc))
                    if t and len(t) <= 60:
                        vistas.append((rr, cc, t))
            repartos = {regla: repartir(todas, vistas, regla) for regla in ("izquierda", "derecha")}
            paises = {regla: {c: pais_de_bloque(repartos[regla][c]) for c in todas} for regla in repartos}

            def limpio(asignados):
                valores = [asignados[c] for c in todas]
                return all(valores) and len(set(valores)) == len(valores)

            regla = next((g for g in ("izquierda", "derecha") if limpio(paises[g])), "izquierda")
            for col, cab, abajo in columnas:
                serie = serie_bajo(celdas, fusion, r, col)
                if len(serie) < 8:
                    continue
                etiquetas = ([fila[cab]] + ([texto_de(debajo[col])] if abajo else [])
                             + [t for _, _, t in repartos[regla][col]][:8] + [titulo])
                junto = " | ".join(etiquetas)
                encontradas.append({
                    "hoja": titulo, "fila": r + 1, "columna": col + 1, "cabecera": fila[cab],
                    "etiquetas": etiquetas,
                    "economia": abajo or un_pais(fila[cab]) or paises[regla][col] or un_pais(titulo),
                    "pais_por": ("la fila de debajo" if abajo else "el rótulo" if un_pais(fila[cab])
                                 else "las etiquetas de encima" if paises[regla][col]
                                 else "la hoja" if un_pais(titulo) else None),
                    "reparto": regla if len(todas) > 1 else None,
                    "una_cola": bool(PATRON_UNA_COLA.search(junto)), "dos_colas": bool(PATRON_DOS_COLAS.search(junto)),
                    "serie": serie,
                })
    return encontradas


def elegir(candidatas, modelo):
    """La columna de r* de Estados Unidos; entre varias, la de una cola (la estimación oficial),
    después la más larga."""
    eeuu = [c for c in candidatas if c["economia"] == "Estados Unidos"]
    aviso = None
    if not eeuu:
        sin_pais = [c for c in candidatas if c["economia"] is None]
        if sin_pais and (modelo == "LW" or len(sin_pais) == len(candidatas)):
            eeuu = sin_pais
            aviso = ("sin etiqueta de país; LW es un modelo solo de Estados Unidos" if modelo == "LW"
                     else "sin etiqueta de país en ninguna columna: se toma la primera de r* (por cotejar)")
        elif len({(c["hoja"], c["fila"], c["columna"]) for c in sin_pais}) == 1:
            eeuu = sin_pais
            aviso = "por descarte: la única columna de r* sin país, junto a las de otras economías (por cotejar)"
        else:
            return None, "ninguna columna de r* reconocida como de Estados Unidos"
    eeuu.sort(key=lambda c: (not c["una_cola"], c["dos_colas"], -len(c["serie"]), c["hoja"], c["fila"], c["columna"]))
    return eeuu[0], aviso


def nombre_seguro(texto):
    limpio = re.sub(r"[^A-Za-z0-9]+", "_", texto).strip("_").lower()
    return limpio[:40] or "hoja"


def procesar_rstar(modelo, contenido, info):
    if contenido[:2] != b"PK":
        inicio = contenido[:400].decode("utf-8", "replace")
        raise NoEsElFichero("la respuesta no es un Excel (xlsx)" + (": parece una página web" if "<" in inicio else ""))
    try:
        hojas = leer_excel(contenido)
    except Exception as e:
        raise NoEsElFichero(f"no se puede abrir como Excel ({type(e).__name__})")
    DATA.mkdir(parents=True, exist_ok=True)
    for antiguo in DATA.glob(f"rstar_{modelo.lower()}_*.csv"):
        antiguo.unlink()
    for titulo, celdas, _ in hojas:
        with open(DATA / f"rstar_{modelo.lower()}_{nombre_seguro(titulo)}.csv", "w", newline="",
                  encoding="utf-8") as salida:
            csv.writer(salida).writerows([[texto_de(v) for v in fila] for fila in celdas])
    candidatas = candidatas_rstar(hojas)
    elegida, aviso = elegir(candidatas, modelo)
    diagnostico = {
        "hojas": [{"nombre": t, "filas": len(c), "columnas": max((len(f) for f in c), default=0),
                   "primeras_filas": [[texto_de(v)[:30] for v in f[:14]] for f in c[:12]]} for t, c, _ in hojas],
        "candidatas": [{k: v for k, v in c.items() if k != "serie"} | {
            "n": len(c["serie"]), "primero": "%dQ%d" % c["serie"][0][0], "ultimo": "%dQ%d" % c["serie"][-1][0],
            "ultimo_valor": redondo(c["serie"][-1][1])} for c in candidatas],
        "elegida": None if not elegida else {"hoja": elegida["hoja"], "fila": elegida["fila"],
                                             "columna": elegida["columna"], "cabecera": elegida["cabecera"]},
        "aviso": aviso, "bytes": len(contenido), "sha256": info.get("sha256"),
    }
    if not elegida:
        return None, diagnostico, {"resultado": "SIN SERIE", "aviso": aviso, "candidatas": len(candidatas)}
    serie = sorted(dict(elegida["serie"]).items())
    filas = [{"modelo": modelo, "economia": "Estados Unidos", "trimestre": "%dQ%d" % q,
              "fecha": date(q[0], 3 * (q[1] - 1) + 1, 1).isoformat(), "rstar": f"{x:.4f}"} for q, x in serie]
    return filas, diagnostico, {"resultado": "OK", "ultimo_trimestre": filas[-1]["trimestre"],
                                "rstar": redondo(serie[-1][1]), "filas": len(filas), "aviso": aviso}


def escribir_rstar(nuevas_por_modelo):
    ruta = DATA / "rstar.csv"
    filas = []
    if ruta.exists():
        with open(ruta, newline="", encoding="utf-8") as entrada:
            filas = [f for f in csv.DictReader(entrada) if f["modelo"] not in nuevas_por_modelo]
    for nuevas in nuevas_por_modelo.values():
        filas.extend(nuevas)
    filas.sort(key=lambda f: (f["modelo"], f["fecha"]))
    campos = ["modelo", "economia", "trimestre", "fecha", "rstar"]
    with open(ruta, "w", newline="", encoding="utf-8") as salida:
        w = csv.DictWriter(salida, fieldnames=campos)
        w.writeheader()
        w.writerows(filas)
    resumen = {"actualizado_utc": ahora(), "version": VERSION,
               "unidades": "puntos porcentuales (tipo real, anual)", "modelos": {}}
    por_modelo = {}
    for f in filas:
        por_modelo.setdefault(f["modelo"], []).append(f)
    for modelo, lista in por_modelo.items():
        ultimo = lista[-1]
        anterior = lista[-2] if len(lista) > 1 else None
        hace_un_ano = lista[-5] if len(lista) > 4 else None
        resumen["modelos"][modelo] = {
            "economia": ultimo["economia"], "ultimo_trimestre": ultimo["trimestre"], "rstar": float(ultimo["rstar"]),
            "trimestre_anterior": anterior and anterior["trimestre"],
            "rstar_anterior": anterior and float(anterior["rstar"]),
            "rstar_hace_un_ano": hace_un_ano and float(hace_un_ano["rstar"]),
            "primer_trimestre": lista[0]["trimestre"], "trimestres": len(lista)}
    guardar_json("rstar_resumen.json", resumen)


def rstar_tiene(modelo):
    ruta = DATA / "rstar.csv"
    if not ruta.exists():
        return False
    with open(ruta, newline="", encoding="utf-8") as entrada:
        return any(f.get("modelo") == modelo for f in csv.DictReader(entrada))


def traer_rstar(modelo, url, fuentes, registro, limite, vetados):
    hay_salida = rstar_tiene(modelo)
    contenido, info = pedir(url, fuentes, registro, limite, vetados, condicional=hay_salida)
    http = info.get("http")
    if http == 304:
        return None, None, {"resultado": "SIN CAMBIOS", "como": "la Fed de Nueva York respondió que no ha cambiado (304)"}
    if http == "no pedido":
        return None, None, {"resultado": "NO PEDIDO", "motivo": info.get("motivo")}
    if contenido is None:
        return None, None, {"resultado": "SIN FICHERO", "http": http, "avisos": info.get("avisos")}
    if hay_salida and ya_procesado(fuentes, url, info):
        return None, None, {"resultado": "SIN CAMBIOS", "como": "misma huella que el último fichero leído"}
    try:
        filas, diagnostico, resultado = procesar_rstar(modelo, contenido, info)
    except NoEsElFichero as e:
        vetados[urlparse(url).netloc] = f"{modelo} no dio el fichero: {e}"
        return None, None, {"resultado": "NO ES EL FICHERO", "motivo": str(e), "bytes": len(contenido),
                            "sha256": info.get("sha256")}
    anotar_fuente(fuentes, url, info, filas is not None)
    return filas, diagnostico, resultado


# ---------------------------------------------------------------------------------------------
def main(hasta=None):
    """hasta: instante (time.monotonic) en que debe haber terminado, para no alargar la ejecución
    entera del Mensajero; si queda poco, no empieza."""
    DATA.mkdir(parents=True, exist_ok=True)
    estado = {"ejecucion_utc": ahora(), "agente": AGENTE, "version": VERSION, "peticiones": []}
    limite = time.monotonic() + PRESUPUESTO
    if hasta is not None:
        limite = min(limite, hasta)
    if limite - time.monotonic() < MARGEN_MINIMO:
        estado["resultado"] = "SIN TIEMPO"
        estado["nota"] = "la ejecución del Mensajero ya había gastado su tiempo; se vuelve a intentar en la siguiente"
        guardar_json("reales_estado.json", estado)
        print(json.dumps({k: v for k, v in estado.items() if k != "peticiones"}, ensure_ascii=False))
        return 0
    fuentes = cargar_json("reales_fuentes.json", {})
    vetados = {}
    try:
        estado["dkw"] = traer_dkw(fuentes, estado["peticiones"], limite, vetados)
    except Rechazo as e:
        estado["dkw"] = {"resultado": "RECHAZO", "motivo": str(e)}
    except Exception as e:
        estado["dkw"] = {"resultado": "ERROR", "error": f"{type(e).__name__}: {e}"}
    estado["rstar"] = {}
    nuevas, diagnosticos = {}, cargar_json("rstar_diagnostico.json", {})
    for modelo, url in RSTAR.items():
        time.sleep(PAUSA)
        try:
            filas, diagnostico, resultado = traer_rstar(modelo, url, fuentes, estado["peticiones"], limite, vetados)
            if filas:
                nuevas[modelo] = filas
            if diagnostico:
                diagnosticos[modelo] = diagnostico | {"actualizado_utc": estado["ejecucion_utc"]}
            estado["rstar"][modelo] = resultado
        except Rechazo as e:
            estado["rstar"][modelo] = {"resultado": "RECHAZO", "motivo": str(e)}
        except Exception as e:
            estado["rstar"][modelo] = {"resultado": "ERROR", "error": f"{type(e).__name__}: {e}"}
    try:
        if nuevas:
            escribir_rstar(nuevas)
        guardar_json("rstar_diagnostico.json", diagnosticos)
    except Exception as e:
        estado["error_al_guardar_rstar"] = f"{type(e).__name__}: {e}"
    resultados = [estado["dkw"].get("resultado")] + [r.get("resultado") for r in estado["rstar"].values()]
    buenos = [r in ("OK", "SIN CAMBIOS") for r in resultados]
    estado["resultado"] = "OK" if all(buenos) else "PARCIAL" if any(buenos) else "SIN DATOS"
    guardar_json("reales_fuentes.json", fuentes)
    guardar_json("reales_estado.json", estado)
    print(json.dumps({k: v for k, v in estado.items() if k != "peticiones"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
