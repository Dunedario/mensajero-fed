# Mensajero Fed

Descarga automática de datos públicos que no se pueden leer cómodamente por otros medios y los guarda como texto (CSV y JSON), para poder leerlos sin abrir Excel ni páginas web.

El programa se identifica siempre con su propio nombre (`mensajero-fed/1.1`; El Correo Diario, `mensajero-fed/1.2`) y, si una fuente rechaza la descarga, no insiste: deja constancia del rechazo y termina.

- Calendario: `.github/workflows/acm.yml` (de lunes a sábado a las 06:17 UTC; también a mano y cada vez que cambian `descargar_acm.py`, `correo_diario.py` o `sirena.py`).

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

## 3. Los tipos reales por dentro (DKW) y el tipo natural r* (desde el 18-dic-2026)

El tipo de interés real a diez años (el rendimiento de los TIPS, los bonos del Tesoro ligados a la inflación) suma piezas que se mueven por razones distintas: el tipo real a corto que el mercado espera de la Fed y la prima por plazo real, que es lo que se cobra por prestar a largo. Al otro lado de la balanza, la inflación descontada suma la inflación esperada y la prima por el riesgo de inflación, y en los TIPS se cuela además una prima de liquidez. La descomposición de D'Amico, Kim y Wei (DKW), que mantiene la Junta de la Reserva Federal, separa esas piezas. El tipo natural r* sirve de vara de medir: es el tipo real que ni frena ni empuja la economía. Lo estiman los modelos de Holston, Laubach y Williams (HLW) y de Laubach y Williams (LW), que publica la Fed de Nueva York. Un tipo real por encima de r* aprieta; por debajo, afloja.

- Fuentes:
  - DKW (diaria desde 1983; la Fed la pone al día una vez al mes, hacia el cuarto día hábil): https://www.federalreserve.gov/econres/notes/feds-notes/DKW_updates.csv
  - HLW (trimestral): https://www.newyorkfed.org/medialibrary/media/research/economists/williams/data/Holston_Laubach_Williams_current_estimates.xlsx
  - LW (trimestral): https://www.newyorkfed.org/medialibrary/media/research/economists/williams/data/Laubach_Williams_current_estimates.xlsx
- Programa: `tipos_reales.py` (lo llama `descargar_acm.py` al final, en su propio recinto y con el reloj de toda la ejecución).

Archivos que produce:

- `data/dkw_bruto.csv`: el fichero de la Fed, tal cual.
- `data/dkw_ultimos.csv`: las últimas 600 sesiones.
- `data/dkw_resumen.json`: por columna, plazo, pieza y medida reconocidos (dato de mercado, «raw», o ajuste del modelo, «fitted»), último valor, variaciones a 1, 3 y 12 meses y máximo y mínimo de 52 semanas; y los cuadres: si las piezas suman lo que deben.
- `data/dkw_diagnostico.json`: cabecera, columnas y muestras.
- `data/rstar_hlw_<hoja>.csv` y `data/rstar_lw_<hoja>.csv`: cada hoja de los Excel, celda a celda.
- `data/rstar.csv`: la serie de r* de Estados Unidos de cada modelo.
- `data/rstar_resumen.json` y `data/rstar_diagnostico.json`: último trimestre de cada modelo, columnas de r* encontradas, con su país, y primeras filas de cada hoja.
- `data/reales_fuentes.json` y `data/reales_estado.json`: huella de cada fichero leído y resultado de la ejecución.

Cómo trabaja: antes de descargar, pregunta a la Fed si el fichero ha cambiado; si no, no lo baja. Reconoce las columnas por su nombre y lo comprueba con los cuadres. Si una fuente rechaza la descarga o responde con algo que no es el fichero, no insiste ni vuelve a ella en la misma ejecución.

Qué traen los ficheros, comprobado con la primera ejecución (18-dic-2026): el de DKW tiene 27 columnas. Para los plazos de 5 y 10 años y para el plazo a plazo de 5 a 10 años da las cinco piezas: tipo real a corto esperado, prima por plazo real, inflación esperada, prima de riesgo de inflación y prima de liquidez de los TIPS. Da además el rendimiento nominal y la compensación por inflación, como dato de mercado y como ajuste del modelo. Dos identidades se cumplen al pie de la letra: el rendimiento nominal del modelo es la suma del tipo real esperado, la prima real, la inflación esperada y la prima de riesgo de inflación; y la compensación del modelo es la inflación esperada más la prima de riesgo de inflación menos la prima de liquidez. El Excel de HLW trae r* de una cola para Estados Unidos, Canadá y la zona del euro, con los países en la fila de debajo de «Natural Rate (r*)»; el de LW, solo de Estados Unidos, de una y de dos colas. La versión 1.1 del programa se ajustó a ese formato.

Limitaciones: las piezas de DKW son estimaciones de un modelo, no precios de mercado, y su inflación esperada se apoya en encuestas a previsores (Blue Chip, mensual, desde la reestimación de noviembre de 2025, según el propio fichero). r* es trimestral, se revisa con cada dato nuevo y sus márgenes de error son muy anchos.

Referencias:

- D'Amico, S., Kim, D. H. y Wei, M. (2018), «Tips from TIPS: The Informational Content of Treasury Inflation-Protected Security Prices», *Journal of Financial and Quantitative Analysis*, 53(1), 395-436.
- Laubach, T. y Williams, J. C. (2003), «Measuring the Natural Rate of Interest», *Review of Economics and Statistics*, 85(4), 1063-1070.
- Kim, D. H., Walsh, C. y Wei, M. (2019), «Tips from TIPS: Update and Discussions», *FEDS Notes*, Junta de Gobernadores de la Reserva Federal, 21 de mayo de 2019.
- Holston, K., Laubach, T. y Williams, J. C. (2017), «Measuring the Natural Rate of Interest: International Trends and Determinants», *Journal of International Economics*, 108, S59-S75.
- Holston, K., Laubach, T. y Williams, J. C. (2023), «Measuring the Natural Rate of Interest after COVID-19», *Federal Reserve Bank of New York Staff Reports*, n.º 1063 (la versión del modelo que publica hoy la Fed de Nueva York).

## 4. El Corro del Brent: quién está dentro del mercado del crudo (desde el 18-dic-2026)

El corro era el círculo de agentes que contrataban a viva voz en el parqué de la bolsa: mirarlo era saber quién estaba dentro y de qué lado. Este módulo hace lo mismo con el petróleo. Cada semana, la CFTC (el regulador de los mercados de futuros de Estados Unidos) publica el informe de posiciones de los operadores (COT, «Commitments of Traders»): cuántos contratos tienen comprados y vendidos los fondos («managed money»), los productores y comerciantes, los bancos de permutas y el resto. El programa lee los tres mercados de crudo de ese informe —el WTI de Nueva York, el WTI de ICE y el Brent financiero de NYMEX— en sus dos versiones: la de solo futuros y la de futuros con opciones.

La resta de las dos versiones es la pieza más fina. La CFTC cuenta cada opción por su delta, es decir, por lo que pesa como si fuera un futuro. Si los fondos salen vendidos en la versión de solo futuros y comprados en la que incluye opciones, es que su apuesta al alza la llevan en opciones y los futuros vendidos son, en buena parte, su cobertura. Esa diferencia, la delta de las opciones, dice cuánta posición en opciones llevan los fondos y hacia qué lado.

El interés abierto (los contratos vivos) se lee junto al precio de la misma semana: precio y contratos que suben a la vez es dinero nuevo que compra; precio que sube con contratos que bajan, vendedores que cierran; precio que baja con contratos que suben, dinero nuevo que vende; y los dos bajando, compradores que se van.

- Fuentes:
  - CFTC, informe desagregado, por su API pública: solo futuros, https://publicreporting.cftc.gov/resource/72hh-3qpy.json; futuros y opciones, https://publicreporting.cftc.gov/resource/kh3c-gbw2.json. Espejo de la primera, con la última semana: https://www.cftc.gov/dea/futures/petroleum_sf.htm
  - Precios: el Brent y el WTI al contado de la EIA (U.S. Energy Information Administration), tomados del espejo público https://github.com/datasets/oil-prices, que copia cada día los ficheros de la EIA (`RBRTEd.xls` y `RWTCd.xls`).
- Programa: `corro_brent.py` (lo llama `descargar_acm.py` el último, en su propio recinto y con el reloj de toda la ejecución). Solo usa la biblioteca estándar de Python.

Archivos que produce:

- `data/corro_cot.csv`: una fila por informe y mercado, con el interés abierto, los contratos comprados, vendidos y en diferencial de cada grupo, el neto de los fondos y el número de fondos a cada lado. Mercados: `WTI_NYMEX`, `WTI_ICE` y `BRENT_NYMEX` (solo futuros) y los mismos acabados en `_OPC` (futuros y opciones). La historia arranca en enero de 2025 y crece sola.
- `data/corro_precios.csv`: Brent y WTI al contado, por fecha.
- `data/corro_resumen.json`: la lectura. `manos` (cada mercado y base: neto de los fondos, su cambio en uno y en cuatro informes y su sitio en las últimas 52 semanas), `manos_enteras` (la suma de los tres mercados en cada base y la delta de las opciones, con su reparto entre los grupos —quién la lleva y quién está enfrente— y con el interés abierto de opciones), `aforo` (el cambio semanal del interés abierto con el del precio), `miedo` (la volatilidad realizada del Brent y del WTI: lo que el precio se ha movido de verdad), `brecha_brent_wti` (el Brent al contado menos el WTI al contado), `relojes` (el precio de hoy frente al de hace 21, 63, 126 y 252 sesiones) y `tabla_de_pulso` (cada pieza con su dato, su fecha y su vía).
- `data/corro_estado.json` y `data/corro_diagnostico.json`: resultado de la ejecución y muestras de cada fuente.

Cómo trabaja: a la CFTC le pide solo los informes posteriores a los que ya tiene (con tres semanas de solape) y solo los campos que usa; si la API de solo futuros falla, lee la última semana en la página de texto. Reconoce los campos por su nombre. Si una fuente rechaza la descarga o responde con algo que no es el fichero, no insiste ni vuelve a ella en la misma ejecución, y las demás siguen.

Lo que no trae, y por qué:

- El Brent de ICE, que es el mercado mayor. ICE Futures Europe publica su propio informe de posiciones, pero las condiciones de acceso a su web dicen que su contenido no se reproduce sin permiso expreso, y este repositorio es público.
- Los precios de las opciones (el sesgo entre las de compra y las de venta, y el coste de las muy lejanas). Cboe rechaza el acceso automático a su cadena de opciones, y las condiciones de uso de datos de CME prohíben el acceso con robots, el archivo y la publicación de sus datos.
- El OVX (la volatilidad implícita del petróleo, un índice de Cboe) ni ningún dato tomado de FRED, la base de datos de la Fed de San Luis. Sus condiciones de uso prohíben guardar o archivar su contenido en otra base de datos y restringen la extracción automática. La versión 1.0.1 llegó a pedirle un fichero una vez (18-dic-2026, 15:12 UTC); no supo leerlo y no se guardó nada suyo. El OVX se lee en sesión, no aquí.

Limitaciones: el informe es semanal y sale con varios días de retraso; solo cuenta lo que pasa por bolsa, no las permutas privadas; la delta de las opciones mezcla opciones de compra compradas con opciones de venta vendidas, porque las dos pesan hacia el mismo lado; los precios son al contado (EIA, con unos tres días de retraso), no los de los futuros; el interés abierto de opciones cae cada mes al vencer las opciones y se rehace después, así que su cambio semanal solo se compara con la misma altura del mes; y los cuatro relojes son una estimación sencilla de por dónde andan los seguidores de tendencia, no un dato de mercado.

Fuentes y derechos: U.S. Commodity Futures Trading Commission y U.S. Energy Information Administration, dominio público de Estados Unidos. Los precios de la EIA se toman del espejo `datasets/oil-prices`, publicado con la licencia Open Data Commons Public Domain Dedication and License (PDDL) 1.0. Regla de la casa: de una fuente no se pide nada sin haber leído antes sus condiciones de uso.

## 5. El Correo Diario y La Sirena: un solo fichero al día y un aviso cuando algo se sale de lo corriente (desde el 24-dic-2026)

Los cuatro módulos anteriores traen cada uno su dato. Este trae el correo de toda la casa: reúne en un solo fichero las series públicas que una mesa mira cada día, ya medidas, de modo que quien lo lee no tiene que capturar cifras una a una. No decide nada: son lecturas estadísticas sobre datos públicos, y ningún umbral de ninguna cartera vive aquí.

Qué trae, y de dónde:

- **El corro general.** Las posiciones de los fondos en diez mercados, del informe semanal de la CFTC: los futuros del S&P 500, del VIX (el índice del miedo), de los bonos del Tesoro a dos y a diez años, del euro, del yen y del franco suizo (informe de futuros financieros), y el oro, la plata y el cobre (informe desagregado). De cada uno, el neto de los fondos, lo que pesa sobre los contratos abiertos y en qué punto de sus tres últimos años está. Una posición extrema, sola, es una lectura: solo cuenta acompañada del precio, que no vive en este repositorio.
- **El apetito y el viento de cara.** Dos series mensuales de la Junta de la Reserva Federal: la prima excedente del bono (EBP: lo que el crédito paga de más una vez descontado el riesgo de impago, que mide el miedo de quien presta), con la probabilidad de recesión que la Junta deduce de ella, y el índice FCI-G, que traduce las condiciones financieras en puntos de crecimiento que restan o suman.
- **El embalse.** El balance semanal de la Reserva Federal (informe H.4.1): reservas de los bancos, cuenta del Tesoro, repo inverso, cartera de valores y billetes. Y, cada día, el saldo de la cuenta del Tesoro y las subastas de bonos (datos abiertos del Tesoro) y los tipos a un día y la ventanilla de repo inverso de la Fed de Nueva York. La historia del H.4.1 se recupera poco a poco, seis informes por ejecución, hasta tener tres años.
- **El estrés.** El índice de tensión financiera de la OFR, la oficina de investigación financiera del Tesoro, con sus cinco familias y sus tres regiones.

Con todo ello el programa calcula tres cosas. **El catalejo**: cuánto se movió cada serie en la semana, medido en lo que suele moverse (su propia historia de tres años), las diez mayores sorpresas, los máximos y mínimos de un año y las parejas de series que suelen ir juntas y esta semana se han separado. **La tabla de pulso**: los días que lleva cada fuente sin dato nuevo. Y **La Sirena** (`sirena.py`): si una fuente enmudece, una serie da una sorpresa de cuatro veces su movimiento habitual, una posición entra en el 2,5 % más extremo de sus tres años o una subasta sale floja, abre un aviso («issue») en este repositorio, que GitHub envía por correo a su dueño. Como mucho uno por ejecución, y solo con lo nuevo.

- Programas: `correo_diario.py` y `sirena.py`, llamados al final de `descargar_acm.py`, en su propio recinto (si fallan, lo anterior ya está guardado) y con el reloj de toda la ejecución. Solo usan la biblioteca estándar de Python. La Sirena usa la credencial que el propio flujo de GitHub le presta para abrir avisos (`issues: write`) y no la escribe en ningún fichero.

Archivos que produce:

- `data/correo_diario.json`: el fichero del día: tabla de pulso, series medidas (con su nombre en palabras corrientes), catalejo, manos, subastas y avisos.
- `data/correo_cot.csv`, `correo_junta.csv`, `correo_h41.csv`, `correo_tesoro.csv`, `correo_nyfed.csv` y `correo_ofr.csv`: la historia, una fila por serie y fecha (`serie, fecha, valor`).
- `data/correo_subastas.csv`: las subastas de bonos y obligaciones del Tesoro, con su cobertura y el reparto entre compradores.
- `data/correo_estado.json`, `correo_diagnostico.json` y `correo_fuentes.json`: resultado de la ejecución, muestras de cada fuente y huella de cada fichero. `data/sirena_estado.json`: los avisos en vigor.

Lo que no trae, y por qué: precios de bolsa o de futuros, ni nada de FRED, de ICE, de CME o de Cboe, cuyas condiciones no dejan archivar o automatizar sus datos; eso se lee en sesión.

Fuentes, derechos y condiciones leídas antes de entrar (24-dic-2026): U.S. Commodity Futures Trading Commission, dominio público; Board of Governors of the Federal Reserve System, dominio público (la EBP y el FCI-G son productos de investigación de su personal, que pueden revisarse o dejar de publicarse); U.S. Department of the Treasury, Bureau of the Fiscal Service, Fiscal Data, que ofrece sus datos sin restricción, sin clave ni registro; Federal Reserve Bank of New York, Markets Data API, cuyas condiciones permiten el acceso automático que no dañe la web y la copia y distribución de sus datos; Office of Financial Research, «OFR Financial Stress Index», obra de empleados federales, que pide que se cite.

---

Solo contiene datos públicos y el programa que los descarga. No contiene datos personales ni de ninguna cartera.
