# Mensajero Fed

Descarga automática de la **prima por plazo ACM** que publica la Reserva Federal de Nueva York (modelo de Adrian, Crump y Moench, 2013) y la guarda como texto (CSV), para poder leerla sin abrir Excel.

- Fuente: https://www.newyorkfed.org/medialibrary/media/research/data_indicators/ACMTermPremium.xls
- Programa: `descargar_acm.py`
- Calendario: `.github/workflows/acm.yml` (de lunes a sábado a las 06:17 UTC; también a mano y cada vez que cambia el programa)

El programa se identifica siempre con su propio nombre (`mensajero-fed/1.0`) y, si la Fed rechaza la descarga, no insiste: deja constancia del rechazo y termina.

## Archivos que produce

- `data/acm_term_premium.csv`: la serie diaria completa.
- `data/acm_ultimos.csv`: las últimas 300 sesiones, con las columnas principales.
- `data/resumen.json`: última fecha, últimos valores y máximo y mínimo de 52 semanas de la prima a 10 años.
- `data/estado.json`: resultado de la última ejecución, también cuando falla.

Solo contiene datos públicos de la Fed de Nueva York y el programa que los descarga. No contiene datos personales ni de ninguna cartera.

Datos: Federal Reserve Bank of New York. Referencia: Adrian, T., Crump, R. K. y Moench, E. (2013), «Pricing the Term Structure with Linear Regressions», *Journal of Financial Economics*, 110(1), 110-138.
