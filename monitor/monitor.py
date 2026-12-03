"""
Monitor de disponibilidad para mis proyectos en Render y Vercel.

Cada ejecución:
  1. Revisa las URLs activas de sitios.json.
  2. Agrega una línea por sitio a uptime-AAAA-MM.jsonl (historial del mes).
  3. Recalcula resumen.json con los últimos 7 días: % arriba, tiempos de
     respuesta y caídas (con hora de inicio, fin y motivo).

Solo usa la librería estándar, así no hay que instalar nada en el runner.
"""

import argparse
import json
import socket
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

TIMEOUT_SEG = 90      # Render Free tarda hasta ~1 min en despertar
LENTO_MS = 10_000     # más de 10 s cuenta como "lento", no como caída
DIAS_RESUMEN = 7


def revisar(url):
    """Hace un GET y devuelve (arriba, codigo_http, ms, motivo)."""
    req = urllib.request.Request(url, headers={"User-Agent": "abel-monitor/1.0"})
    inicio = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SEG) as resp:
            ms = int((time.monotonic() - inicio) * 1000)
            return True, resp.status, ms, None
    except urllib.error.HTTPError as e:
        ms = int((time.monotonic() - inicio) * 1000)
        # 4xx significa que el servidor respondió: está arriba aunque la ruta no exista.
        if e.code < 500:
            return True, e.code, ms, None
        return False, e.code, ms, f"HTTP {e.code}"
    except (socket.timeout, TimeoutError):
        return False, None, TIMEOUT_SEG * 1000, f"Sin respuesta en {TIMEOUT_SEG} s"
    except urllib.error.URLError as e:
        ms = int((time.monotonic() - inicio) * 1000)
        motivo = e.reason
        if isinstance(motivo, (socket.timeout, TimeoutError)):
            return False, None, ms, f"Sin respuesta en {TIMEOUT_SEG} s"
        if isinstance(motivo, ssl.SSLError):
            return False, None, ms, f"Error de certificado: {motivo}"
        return False, None, ms, f"Error de conexión: {motivo}"
    except Exception as e:  # por si acaso, que el monitor nunca se caiga
        ms = int((time.monotonic() - inicio) * 1000)
        return False, None, ms, f"{type(e).__name__}: {e}"


def leer_jsonl(ruta):
    if not ruta.exists():
        return []
    filas = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea:
            try:
                filas.append(json.loads(linea))
            except json.JSONDecodeError:
                pass
    return filas


def archivo_mes(out, fecha):
    return out / f"uptime-{fecha:%Y-%m}.jsonl"


def calcular_resumen(registros, sitios, ahora):
    desde = ahora - timedelta(days=DIAS_RESUMEN)
    recientes = [r for r in registros if datetime.fromisoformat(r["ts"]) >= desde]
    recientes.sort(key=lambda r: r["ts"])

    resumen_sitios = []
    for s in sitios:
        if not s.get("activo", True):
            resumen_sitios.append({
                "nombre": s["nombre"],
                "plataforma": s.get("plataforma"),
                "url": s["url"],
                "activo": False,
                "nota": s.get("nota", "Desactivado en sitios.json"),
            })
            continue

        filas = [r for r in recientes if r["nombre"] == s["nombre"]]
        if not filas:
            continue

        arriba = [r for r in filas if r["arriba"]]
        tiempos = [r["ms"] for r in arriba]

        # Agrupar revisiones caídas seguidas en un solo incidente.
        caidas, actual = [], None
        for r in filas:
            if not r["arriba"]:
                if actual is None:
                    actual = {"inicio": r["ts"], "fin": None, "revisiones": 0, "motivo": r["motivo"]}
                actual["revisiones"] += 1
                actual["ultima"] = r["ts"]
            elif actual is not None:
                actual["fin"] = r["ts"]
                caidas.append(actual)
                actual = None
        if actual is not None:
            caidas.append(actual)  # sigue caído (fin = None)

        for c in caidas:
            fin = datetime.fromisoformat(c["fin"]) if c["fin"] else ahora
            c["duracion_min"] = round((fin - datetime.fromisoformat(c["inicio"])).total_seconds() / 60)
            c.pop("ultima", None)

        ultimo = filas[-1]
        resumen_sitios.append({
            "nombre": s["nombre"],
            "plataforma": s.get("plataforma"),
            "url": s["url"],
            "activo": True,
            "estado_actual": "arriba" if ultimo["arriba"] else "caido",
            "ultimo_codigo": ultimo["codigo"],
            "ultima_revision": ultimo["ts"],
            "revisiones": len(filas),
            "disponibilidad_pct": round(100 * len(arriba) / len(filas), 2),
            "respuesta_prom_ms": int(sum(tiempos) / len(tiempos)) if tiempos else None,
            "respuesta_max_ms": max(tiempos) if tiempos else None,
            "respuestas_lentas": sum(1 for t in tiempos if t > LENTO_MS),
            "caidas": caidas,
        })

    return {
        "generado": ahora.isoformat(timespec="seconds"),
        "periodo_dias": DIAS_RESUMEN,
        "desde": desde.isoformat(timespec="seconds"),
        "sitios": resumen_sitios,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", required=True, help="Ruta a sitios.json")
    p.add_argument("--out", required=True, help="Carpeta donde se guardan los datos")
    args = p.parse_args()

    sitios = json.loads(Path(args.config).read_text(encoding="utf-8"))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    ahora = datetime.now(timezone.utc).replace(microsecond=0)
    nuevos = []
    for s in sitios:
        if not s.get("activo", True):
            continue
        arriba, codigo, ms, motivo = revisar(s["url"])
        fila = {
            "ts": ahora.isoformat(),
            "nombre": s["nombre"],
            "arriba": arriba,
            "codigo": codigo,
            "ms": ms,
            "motivo": motivo,
        }
        nuevos.append(fila)
        icono = "OK " if arriba else "CAÍDO"
        print(f"[{icono}] {s['nombre']:<22} {codigo or '-':>4} {ms:>6} ms  {motivo or ''}")

    ruta = archivo_mes(out, ahora)
    with ruta.open("a", encoding="utf-8") as f:
        for fila in nuevos:
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")

    # Historial de este mes + el anterior (para cubrir 7 días al inicio de mes).
    mes_anterior = ahora.replace(day=1) - timedelta(days=1)
    registros = leer_jsonl(archivo_mes(out, mes_anterior)) + leer_jsonl(ruta)

    resumen = calcular_resumen(registros, sitios, ahora)
    (out / "resumen.json").write_text(
        json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
