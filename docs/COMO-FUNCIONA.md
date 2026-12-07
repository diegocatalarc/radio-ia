# Cómo funciona Radio IA

Radio IA publica dos productos sobre inteligencia artificial y su impacto económico, ambos en
español y generados por flujos de GitHub Actions sin intervención manual:

| Producto | Cuándo | Qué es |
|---|---|---|
| **Podcast diario** | cada madrugada | MP3 de unos minutos + feed RSS + una "entrada" larga |
| **Video semanal** | cada domingo | Resumen de la semana en motion graphics, 16:9 y 9:16 (≤90 s) |

El video semanal se alimenta de los registros que deja el podcast diario.

## Vista general

```
Feeds RSS ──► radio.run (diario) ──► site/episodes/*.mp3, feed.xml, articles/, days/*.json
                                                        │
                              (últimos 7 días de days/) ▼
                     radio.weekly:  Director ► Editor ► Montaje (voz + Remotion)
                                                        │
                                                        ▼
                                   site/weekly/*.mp4 + weekly.json
Todo se publica en la rama gh-pages (GitHub Pages) y lo muestra web/index.html.
```

## 1. Podcast diario (`radio/run.py`, flujo `daily.yml`)

1. **Recolección**: descarga los feeds de `config.toml` (últimas 36 h), descarta lo ya usado en los
   últimos 14 días y arma un pool de hasta 30 titulares.
2. **Selección** (`radio/script.py`): un LLM barato elige 4–6 historias. Ve también lo contado los
   3 días anteriores (`site/days/`) para no repetir un suceso salvo que traiga algo nuevo.
3. **Guion**: el LLM escribe el guion con los artículos completos. Un control de cifras
   (`unsupported_numbers`) rechaza números que no estén en las fuentes; reintenta una vez.
   Si falla otra vez, el día no se publica (el respaldo de una hora después lo reintenta).
4. **Voz**: el proveedor de TTS (`tts_provider`) genera el MP3.
5. **Publicación**: actualiza `episodes.json`, `feed.xml`, la entrada larga
   (`articles/entrada-AAAA-MM-DD.json`, solo con medios de `trusted_domains`) y guarda el registro
   del día en `site/days/AAAA-MM-DD.json` (`radio/archive.py`).
6. Códigos de salida: 0 ok, 1 error real, 2 menos de 2 historias. 1 y 2 hacen fallar el job y GitHub
   envía un correo.

Horario: 05:17 UTC y respaldo a las 06:17 UTC; si el episodio de hoy ya existe, no hace nada.

## 2. Video semanal (`radio/weekly.py`, flujo `weekly.yml`)

Tres etapas modulares:

- **Director** (`radio/video/director.py`, prompt `director_es.md`): lee la semana y decide la
  tesis y 3–4 hilos (con `arc`, cifras clave y cuáles van al corte vertical). Una historia va en un
  solo hilo; un suceso de varios días se cuenta una vez. Conoce la tesis de las 2 semanas previas.
- **Editor** (`radio/video/editor.py`, prompt `editor_es.md`): convierte el briefing en 9–12
  escenas (`titular, cifra, porcentaje, linea, grafico, tarjeta, cierre`), cada una con narración
  hablada. Valida cifras contra el material y detecta escenas que repiten lo mismo.
  El contrato es el JSON de `radio/video/scenes.py`.
- **Montaje** (`voice.py`, `manifest.py`, `render.py` + proyecto `video/`): sintetiza la voz de
  cada escena con el mismo TTS del podcast; la duración de cada escena es la del audio real
  + 0,5 s; escribe `props.json` y renderiza con **Remotion** las composiciones
  `Semanal16x9` (1920×1080) y `Semanal9x16` (1080×1920) a 30 fps.

Requiere **al menos 4 días** de registros (`MIN_DAYS`); si no, sale con código 2 sin publicar.
Publica `site/weekly/<semana>-16x9.mp4`, `-9x16.mp4` y `weekly.json`; conserva 4 semanas.
Corre los domingos 09:17 UTC (siempre con `--force`) y se puede lanzar a mano:

```bash
gh workflow run "Video semanal" --repo diegocatalarc/radio-ia -f force=true
```

## Dónde viven los datos

- `main`: solo código. `gh-pages`: sitio publicado y estado (`state.json`, `days/`, MP3, MP4).
- gh-pages se aplasta cada día en un commit huérfano con `push --force`; no crece.
- Ambos flujos comparten el grupo de concurrencia `radio-ia-daily` para no pisarse al publicar.

## Estructura del repositorio

| Ruta | Contenido |
|---|---|
| `radio/` | pipeline Python (`run.py`, `script.py`, `audio.py`, `archive.py`, `weekly.py`, `check.py`) |
| `radio/video/` | Director, Editor, Montaje del video semanal |
| `radio/prompts/` | prompts en español (guion, Director, Editor) |
| `video/` | proyecto Remotion (React 18.3.1 fijado; React 19 se cuelga) |
| `web/index.html` | portal: episodios, entradas y sección de video semanal |
| `.github/workflows/` | `daily.yml`, `weekly.yml` |
| `config.toml` | feeds, proveedores (`llm_provider`, `tts_provider`), modelos, dominios confiables |
| `tests/` | pytest |

## Claves (secrets de GitHub)

`DEEPSEEK_API_KEY` (guion y video) y `OPENROUTER_API_KEY` (voz). Con `llm_provider = "openrouter"`
basta una sola clave.

## Desarrollo local

```bash
.venv/bin/python -m pytest -q          # tests
npm --prefix video run typecheck       # tipos de Remotion
python -m radio.check                  # chequeo/limpieza del sitio (--prune)
```

## Fallos conocidos y cómo se manejan

- **Cifra no respaldada** (p. ej. "billones" por "trillion"): el guion se reintenta una vez; si
  falla, ese intento no publica y el respaldo lo reintenta.
- **Narración vacía en una escena**: el Editor la rechaza; el prompt exige voz en toda escena.
- **Menos de 4 días de registros**: el video semanal no se publica (aviso, no error).
