"""Mensajero · La Sirena: el aviso por correo de El Correo Diario.

Qué hace: mira lo que correo_diario.py acaba de medir y, si algo está fuera de lo corriente, abre un
aviso («issue») en este repositorio; GitHub lo envía por correo a su dueño. Cuatro cosas la hacen
sonar, todas estadísticas y todas sobre datos públicos:
- FUENTE MUDA: una fuente lleva más días de la cuenta sin dato nuevo.
- SORPRESA: una serie de dinero, crédito o tensión se movió en la semana cuatro veces o más lo que
  suele moverse (las posiciones de los fondos no entran aquí: tienen su propio aviso, el siguiente).
- MANOS EXTREMAS: la posición de los fondos en un mercado entra en el 2,5 % más alto o más bajo de
  sus tres últimos años. Sola es una lectura: solo cuenta si el precio la acompaña.
- SUBASTA FLOJA: una subasta de bonos del Tesoro de los últimos diez días con poca demanda frente a
  las anteriores de su plazo y con los intermediarios quedándose más papel del habitual.

Lo que NO hace: no decide nada ni conoce ninguna cartera. No lleva umbrales de ninguna regla
privada: solo percentiles y desviaciones de las propias series. Abre como mucho un aviso por
ejecución y solo con lo nuevo: lo que ya avisó no lo repite mientras siga igual, y si deja de
cumplirse lo olvida, para volver a avisar si reaparece.

Solo puede abrir avisos dentro de GitHub Actions, con la credencial que el propio flujo le presta
(GITHUB_TOKEN, permiso «issues: write»); la credencial no se escribe en ningún fichero. Fuera de
ahí lo deja escrito y no envía nada. Usa solo la biblioteca estándar.

Archivo que produce (en data/): sirena_estado.json, los avisos en vigor y su fecha.
"""
import json
import os
from datetime import date, datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

VERSION = "sirena v1.0.1 (24-dic-2026)"
API = "https://api.github.com"
Z_SIRENA = 4.0            # sorpresa que la hace sonar, en veces lo que la serie suele moverse
EXTREMO = (2.5, 97.5)     # percentiles de tres años a partir de los cuales una posición entra en extremo
TOPE_AVISOS = 12
ESPERA_RED = 45


def cifra(valor):
    if valor is None:
        return "s/d"
    return str(int(round(valor))) if abs(valor - round(valor)) < 1e-9 else f"{valor:.3f}".rstrip("0").rstrip(".")


def condiciones(correo, hoy=None):
    """Lo que hoy está fuera de lo corriente: {clave: frase}. La clave identifica el suceso para no
    repetirlo; la frase es lo que leerá una persona."""
    c = {}
    for fila in correo.get("tabla_de_pulso", []):
        if fila.get("pulso") == "MUDA":
            c[f"muda:{fila['grupo']}"] = (
                f"FUENTE MUDA · {fila['fuente']}: {fila['dias_desde_el_ultimo_dato']} días sin dato nuevo (el último, del "
                f"{fila['ultimo_dato']}). Conviene mirar si la fuente cambió de sitio o de formato.")
    for s in correo.get("catalejo", {}).get("mayores_sorpresas", []):
        if abs(s["z_semana"]) >= Z_SIRENA and not s["serie"].startswith("cot."):
            c[f"sorpresa:{s['serie']}:{s['fecha']}"] = (
                f"SORPRESA · {s['nombre']} ({s['serie']}) se movió {abs(s['z_semana']):.1f} veces lo que suele en una semana, "
                f"{'al alza' if s['z_semana'] > 0 else 'a la baja'}; vale {cifra(s['valor'])} el {s['fecha']}.")
    for mercado, m in correo.get("manos", {}).items():
        p = m.get("percentil_3a")
        if p is not None and m.get("pulso") != "MUDA" and (p >= EXTREMO[1] or p <= EXTREMO[0]):
            lado = "comprador" if p >= EXTREMO[1] else "vendedor"
            c[f"manos:{mercado}:{lado}"] = (
                f"MANOS EXTREMAS · {m['mercado']}: los {m['fondos']} están en extremo {lado} ({cifra(m['fondos_neto'])} contratos "
                f"netos, el {m['neto_pct_de_los_contratos_abiertos']} % de los abiertos; percentil {p} de tres años, informe del "
                f"{m['fecha']}). Sola es lectura: cuenta si el precio la acompaña.")
    hoy = hoy or datetime.now(timezone.utc).date()
    for s in correo.get("subastas", [])[-4:]:
        if s.get("lectura") == "FLOJA" and (hoy - date.fromisoformat(s["fecha"])).days <= 10:
            c[f"subasta:{s['cusip']}"] = (
                f"SUBASTA FLOJA · {s['tipo']} a {s['plazo']} del {s['fecha']}: cobertura {s['cobertura']} (z {s['z_cobertura']}) y "
                f"los intermediarios se quedaron el {s['parte_intermediarios']} % (z {s['z_intermediarios']}), frente a las "
                f"subastas anteriores de su plazo.")
    return c


def abrir_aviso(titulo, cuerpo, agente):
    """Abre un aviso en el repositorio; GitHub lo envía por correo. Solo dentro de GitHub Actions."""
    ficha, repositorio = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not ficha or not repositorio:
        return {"enviado": False, "motivo": "sin credencial de GitHub: la ejecución no es la del repositorio"}
    datos = {"title": titulo, "body": cuerpo, "labels": ["sirena"]}
    if os.environ.get("GITHUB_REPOSITORY_OWNER"):
        datos["assignees"] = [os.environ["GITHUB_REPOSITORY_OWNER"]]
    cabeceras = {"User-Agent": agente, "Accept": "application/vnd.github+json", "Authorization": f"Bearer {ficha}",
                 "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"}
    motivo = "sin respuesta"
    for intento in (datos, {"title": titulo, "body": cuerpo}):     # si no admite etiqueta o destinatario, sin ellos
        try:
            peticion = Request(f"{API}/repos/{repositorio}/issues", method="POST",
                               data=json.dumps(intento).encode("utf-8"), headers=cabeceras)
            with urlopen(peticion, timeout=ESPERA_RED) as respuesta:
                creado = json.loads(respuesta.read().decode("utf-8"))
                return {"enviado": True, "numero": creado.get("number"), "direccion": creado.get("html_url")}
        except HTTPError as e:
            motivo = f"HTTP {e.code}"
            if e.code not in (410, 422):
                break
        except (URLError, OSError, ValueError) as e:
            motivo = type(e).__name__
            break
    return {"enviado": False, "motivo": motivo}


def sonar(correo, hoy, carpeta, agente):
    """Compara lo de hoy con lo que ya se avisó y, si hay algo nuevo, abre un solo aviso."""
    vigentes = condiciones(correo, hoy)
    archivo = carpeta / "sirena_estado.json"
    try:
        estado = json.loads(archivo.read_text(encoding="utf-8"))
        estado = estado if isinstance(estado, dict) else {}
    except (OSError, ValueError):
        estado = {}
    avisados = estado.get("avisados", {})
    nuevos = {clave: frase for clave, frase in vigentes.items() if clave not in avisados}
    informe = {"version": VERSION, "vigentes": len(vigentes), "nuevos": len(nuevos),
               "avisos_de_hoy": list(nuevos.values())[:TOPE_AVISOS]}
    estreno = not estado.get("estrenada")
    if nuevos or estreno:
        lineas = [f"- {frase}" for frase in list(nuevos.values())[:TOPE_AVISOS]]
        if len(nuevos) > TOPE_AVISOS:
            lineas.append(f"- … y {len(nuevos) - TOPE_AVISOS} más, en data/correo_diario.json.")
        if estreno:
            lineas.insert(0, "Primer aviso de La Sirena: si lees este correo, el canal funciona. Lo de abajo es lo que hoy "
                             "está fuera de lo corriente; desde mañana solo llegará lo que sea nuevo.\n")
            if not nuevos:
                lineas.append("Hoy no hay nada fuera de lo corriente.")
        cuerpo = "\n".join(lineas) + (f"\n\n{correo.get('nota', '')}\n\nEl detalle, en `data/correo_diario.json`. "
                                      f"Aviso automático de El Correo Diario ({VERSION}).")
        titulo = f"La Sirena · {hoy.isoformat()} · " + ("estreno" if not nuevos else
                                                        f"{len(nuevos)} aviso{'s' if len(nuevos) != 1 else ''}")
        informe["envio"] = abrir_aviso(titulo, cuerpo, agente)
        if informe["envio"].get("enviado"):
            estado["estrenada"] = True
            for clave in nuevos:
                avisados[clave] = hoy.isoformat()
    # lo que deja de cumplirse se olvida, para que vuelva a avisar si reaparece; las sorpresas y las
    # subastas llevan su fecha o su código en la clave y se olvidan a los noventa días
    limite = (hoy - timedelta(days=90)).isoformat()
    estado["avisados"] = {clave: dia for clave, dia in avisados.items()
                          if clave in vigentes or (clave.split(":")[0] in ("sorpresa", "subasta") and dia >= limite)}
    estado["actualizado_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    carpeta.mkdir(parents=True, exist_ok=True)
    archivo.write_text(json.dumps(estado, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return informe
