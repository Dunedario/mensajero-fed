"""Mensajero Fed: descarga la prima por plazo ACM de la Fed de Nueva York y la guarda en CSV.

Se identifica siempre con su propio nombre. Si la Fed rechaza la descarga, no insiste:
deja constancia del rechazo en data/estado.json y termina.

Desde el 5-dic-2026, al terminar, lee también la cinta pública de la DTCC (cinta_dtcc.py): las
operaciones de CDS de seis grandes emisores. Va después de la Fed y en su propio recinto: si falla,
la prima ACM ya está guardada y el fallo queda escrito en data/dtcc_estado.json.

Desde el 18-dic-2026, lo último, lee los tipos reales por dentro (tipos_reales.py): la
descomposición D'Amico-Kim-Wei de la Junta de la Fed y el tipo natural r* de la Fed de Nueva York.
También en su propio recinto, y con el reloj de toda la ejecución: si la cinta ha gastado mucho
tiempo, se acorta o no empieza, y lo deja escrito en data/reales_estado.json.

Desde el 18-dic-2026 cierra la ejecución El Corro del Brent (corro_brent.py): las posiciones de los
fondos en el crudo (los dos informes semanales de la CFTC), el interés abierto y los precios del Brent
y del WTI de la EIA. En su propio recinto y con el mismo reloj; lo deja escrito en data/corro_estado.json.

Desde el 24-dic-2026, lo último de todo, El Correo Diario (correo_diario.py): un solo fichero con las
series públicas que las reglas leen —posiciones de los fondos en diez mercados, la prima excedente del
bono y el FCI-G de la Junta, el balance semanal de la Fed, la cuenta y las subastas del Tesoro, los
tipos a un día de la Fed de Nueva York y el índice de tensión de la OFR—, ya medidas, con su tabla de
pulso; y La Sirena (sirena.py), que abre un aviso en el repositorio cuando algo se sale de lo
corriente. En su propio recinto y con el mismo reloj; lo deja escrito en data/correo_estado.json.
"""
import hashlib
import io
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pandas as pd

URL = "https://www.newyorkfed.org/medialibrary/media/research/data_indicators/ACMTermPremium.xls"
AGENTE = "mensajero-fed/1.1 (+https://github.com/Dunedario/mensajero-fed)"
REVISION = ("2026-12-24 · prima ACM, cinta de la DTCC, tipos reales (DKW y r*), El Corro del Brent (v1.0.2) "
            "y El Correo Diario con La Sirena (v1.0.1)")
DATA = Path(__file__).resolve().parent / "data"
COLUMNAS_CLAVE = ["ACMTP02", "ACMTP05", "ACMTP10", "ACMY10", "ACMRNY10"]
INICIO = time.monotonic()
FIN_TIPOS_REALES = 12 * 60  # segundos desde el arranque; el flujo de GitHub corta a los 15 minutos
FIN_CORRO = 12 * 60 + 45   # El Corro del Brent
FIN_CORREO = 13 * 60 + 30  # El Correo Diario, el último: deja minuto y medio para guardar los datos


def ahora():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def numero(valor):
    return None if pd.isna(valor) else round(float(valor), 4)


def guardar_json(nombre, contenido):
    DATA.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(contenido, ensure_ascii=False, indent=2)
    (DATA / nombre).write_text(texto + "\n", encoding="utf-8")


def descargar():
    """Hasta tres intentos, solo ante fallos de red o del servidor (5xx). Un rechazo no se repite."""
    avisos = []
    for intento in range(3):
        try:
            peticion = Request(URL, headers={"User-Agent": AGENTE, "Accept": "*/*"})
            with urlopen(peticion, timeout=60) as respuesta:
                return respuesta.read(), respuesta.status, avisos
        except HTTPError as e:
            avisos.append(f"HTTP {e.code}")
            if e.code < 500:
                break
        except URLError as e:
            avisos.append(f"URLError {e.reason}")
        if intento < 2:
            time.sleep(10 * (intento + 1))
    raise RuntimeError("; ".join(avisos) or "descarga fallida")


def leer(contenido):
    """Entre las hojas con la columna ACMTP10 elige la de fechas más seguidas: la diaria, no la mensual."""
    hojas = pd.read_excel(io.BytesIO(contenido), sheet_name=None)
    candidatas = []
    for nombre, df in hojas.items():
        df.columns = [str(c).strip() for c in df.columns]
        if "ACMTP10" in df.columns:
            fecha = df.columns[0]
            df[fecha] = pd.to_datetime(df[fecha], errors="coerce")
            df = df.dropna(subset=[fecha]).rename(columns={fecha: "DATE"})
            df = df.sort_values("DATE").reset_index(drop=True)
            paso = df["DATE"].diff().dt.days.median() if len(df) > 1 else float("inf")
            candidatas.append((paso, -len(df), str(nombre), df))
    if not candidatas:
        raise RuntimeError("ninguna hoja tiene la columna ACMTP10; hojas: " + ", ".join(map(str, hojas)))
    _, _, nombre, df = min(candidatas, key=lambda c: (c[0], c[1]))
    return nombre, df, [str(h) for h in hojas]


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    estado = {"ejecucion_utc": ahora(), "fuente": URL, "agente": AGENTE, "revision": REVISION}
    try:
        contenido, http, avisos = descargar()
        estado.update(http=http, bytes=len(contenido), sha256=hashlib.sha256(contenido).hexdigest(),
                      avisos=avisos)
        hoja, df, hojas = leer(contenido)
        df.to_csv(DATA / "acm_term_premium.csv", index=False, date_format="%Y-%m-%d", float_format="%.4f")
        clave = ["DATE"] + [c for c in COLUMNAS_CLAVE if c in df.columns]
        df[clave].tail(300).to_csv(DATA / "acm_ultimos.csv", index=False, date_format="%Y-%m-%d",
                                   float_format="%.4f")
        ultima = df.iloc[-1]
        ventana = df[df["DATE"] > ultima["DATE"] - pd.Timedelta(days=365)]
        imax, imin = ventana["ACMTP10"].idxmax(), ventana["ACMTP10"].idxmin()
        resumen = {
            "actualizado_utc": estado["ejecucion_utc"],
            "hoja": str(hoja),
            "hojas_del_fichero": hojas,
            "filas": int(len(df)),
            "primera_fecha": df["DATE"].iloc[0].strftime("%Y-%m-%d"),
            "ultima_fecha": ultima["DATE"].strftime("%Y-%m-%d"),
            "ultimos": {c: numero(ultima[c]) for c in COLUMNAS_CLAVE if c in df.columns},
            "acmtp10_52_semanas": {
                "maximo": numero(df.loc[imax, "ACMTP10"]),
                "fecha_maximo": df.loc[imax, "DATE"].strftime("%Y-%m-%d"),
                "minimo": numero(df.loc[imin, "ACMTP10"]),
                "fecha_minimo": df.loc[imin, "DATE"].strftime("%Y-%m-%d"),
            },
            "unidades": "puntos porcentuales",
        }
        guardar_json("resumen.json", resumen)
        estado.update(resultado="OK", ultima_fecha=resumen["ultima_fecha"], filas=resumen["filas"])
    except Exception as e:  # cualquier fallo queda escrito en estado.json
        estado.update(resultado="ERROR", error=f"{type(e).__name__}: {e}")
    guardar_json("estado.json", estado)
    print(json.dumps(estado, ensure_ascii=False))
    leer_la_cinta()
    leer_los_tipos_reales()
    leer_el_corro()
    leer_el_correo()
    return 0


def leer_la_cinta():
    """La cinta de la DTCC va en su propio recinto: nada de lo que pase ahí toca la prima ACM."""
    try:
        import cinta_dtcc
        cinta_dtcc.main()
    except Exception as e:
        print(f"Cinta DTCC: {type(e).__name__}: {e}")


def leer_los_tipos_reales():
    """Los tipos reales (DKW) y el tipo natural (r*) van también en su propio recinto, tras la cinta."""
    try:
        import tipos_reales
        tipos_reales.main(hasta=INICIO + FIN_TIPOS_REALES)
    except Exception as e:
        print(f"Tipos reales: {type(e).__name__}: {e}")


def leer_el_corro():
    """El Corro del Brent (posiciones, aforo y precios del crudo) cierra la ejecución, en su propio recinto."""
    try:
        import corro_brent
        corro_brent.main(hasta=INICIO + FIN_CORRO)
    except Exception as e:
        print(f"Corro del Brent: {type(e).__name__}: {e}")


def leer_el_correo():
    """El Correo Diario y La Sirena cierran la ejecución, en su propio recinto y con el mismo reloj."""
    try:
        import correo_diario
        correo_diario.main(hasta=INICIO + FIN_CORREO)
    except Exception as e:
        print(f"Correo diario: {type(e).__name__}: {e}")


if __name__ == "__main__":
    sys.exit(main())
