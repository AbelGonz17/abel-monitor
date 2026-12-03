# abel-monitor

Revisa mis proyectos de Render y Vercel cada 15 minutos con GitHub Actions y guarda el historial.

- `monitor/sitios.json`: las URLs que se revisan. Para pausar una sin borrarla, pon `"activo": false`.
- `monitor/monitor.py`: hace la revisión y calcula el resumen. Solo usa la librería estándar de Python.
- `.github/workflows/monitor.yml`: el cron.

Los resultados van a la rama **`datos`**, así `main` no se llena de commits:

- `uptime-AAAA-MM.jsonl`: cada revisión, una línea por sitio.
- `resumen.json`: los últimos 7 días, con % de disponibilidad, tiempos de respuesta y caídas (inicio, fin, duración y motivo).

Cómo se considera cada respuesta:
- Arriba: el servidor responde con un código menor a 500 (un 404 también cuenta como arriba).
- Caído: devuelve 5xx, no responde en 90 s o falla la conexión o el certificado.
- Lento: tarda más de 10 s. Pasa cuando Render Free despierta un servicio dormido.

Probarlo a mano: pestaña **Actions** → *Monitor de disponibilidad* → **Run workflow**.
