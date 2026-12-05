# Mensajero Fed

Descarga automática de datos públicos que no se pueden leer cómodamente por otros medios y los guarda como texto (CSV y JSON), para poder leerlos sin abrir Excel ni páginas web.

El programa se identifica siempre con su propio nombre (`mensajero-fed/1.1`) y, si una fuente rechaza la descarga, no insiste: deja constancia del rechazo y termina.

- Calendario: `.github/workflows/acm.yml` (de lunes a sábado a las 06:17 UTC; también a mano y cada vez que cambia `descargar_acm.py`).

## 1. La prima por plazo ACM (Fed de Nueva York)

- Fuente: https://www.newyorkfed.org/medialibrary/media/research/data_indicators/ACMTermPremium.xls
- Programa: `descargar_acm.py`

Archivos que produce:

- `data/acm_term_premium.csv`: la serie diaria completa.
- `data/acm_ultimos.csv`: las últimas 300 sesiones, con las columnas principales.
- `data/resumen.json`: última fecha, últimos valores y máximo y mínimo de 52 semanas de la prima a 10 años.
- `data/estado.json`: resultado de la última ejecución, también cuando falla.

Referencia: Adrian, T., Crump, R. K. y Moench, E. (2013), «Pricing the Term Structure with Linear Regressions», *Journal of Financial Economics*, 110(1), 110-138.

## 2. La cinta pública de la DTCC: CDS de seis emisores (desde el 5-dic-2026)

Desde el 14 de febrero de 2022, el Reglamento SBSR de la SEC obliga a difundir en público cada operación de permuta sobre valores y, con ella, cada CDS (seguro contra el impago) de un solo nombre, con su hora, su precio y su tamaño (topado). La DTCC publica cada día un informe acumulado con todo lo difundido ese día.

- Fuente: informes acumulados de la SEC, clase CREDITS, del panel público de la DTCC (https://pddata.dtcc.com/ppd/secdashboard).
- Programa: `cinta_dtcc.py` (lo llama `descargar_acm.py` al terminar, en su propio recinto).
- Emisores: Oracle, Microsoft, Alphabet, Amazon, Meta y Nvidia, reconocidos por su nombre, su LEI o el ISIN o CUSIP de sus bonos.

Archivos que produce:

- `data/dtcc_cds_operaciones.csv`: las filas de la cinta de los seis emisores, tal cual, con el emisor, la pista que lo reconoció y la fecha del informe.
- `data/dtcc_cds_normalizado.csv`: una fila por operación con fecha, plazo, nominal, precio, cupón y el diferencial en puntos básicos cuando puede deducirse.
- `data/dtcc_cds_resumen.csv`: por emisor y día, operaciones, nominal y mediana del diferencial a cinco años.
- `data/dtcc_resumen.json`: la última lectura de cada emisor.
- `data/dtcc_fechas.json`, `data/dtcc_estado.json` y `data/dtcc_diagnostico.json`: informes leídos, resultado de la ejecución, columnas y muestras.

Limitaciones: la cinta de la DTCC no es todo el mercado (otra parte se comunica a ICE Trade Vault); el nominal va topado; los contratos identificados solo por código RED no se reconocen; y el diferencial en puntos básicos se deduce del precio con una versión simplificada del modelo estándar de ISDA (tipo sin riesgo del 4,5 %, recuperación del 40 %, pagos trimestrales), así que es una aproximación.

Datos: DTCC Data Repository (U.S.) LLC, difusión pública conforme al Reglamento SBSR de la SEC.

---

Solo contiene datos públicos y el programa que los descarga. No contiene datos personales ni de ninguna cartera.
