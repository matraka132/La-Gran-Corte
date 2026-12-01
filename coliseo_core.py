import os
import json
from datetime import datetime, timezone, timedelta
import requests
from concurrent.futures import ThreadPoolExecutor

session = requests.Session()

def sanitizar_key(raw_key):
    if not raw_key:
        return ""
    limpia = "".join(c for c in raw_key if 33 <= ord(c) <= 126).replace('"', '').replace("'", "")
    if limpia.lower().startswith("bearer"):
        limpia = limpia[6:].strip()
    return limpia

# ==========================================================
# 1. DESCARGA AUTOMÁTICA DE HARD ROCK BET (SIN OVER / UNDER)
# ==========================================================
def obtener_partidos_hoy_hardrock(odds_api_key, deportes=None):
    """
    Descarga los juegos de HOY en Hard Rock Bet.
    Solo trae 'h2h' (Moneyline) y 'spreads' (Hándicap). Excluye 'totals' (Over/Under).
    """
    if not odds_api_key:
        return ""

    if deportes is None:
        deportes = [
            "basketball_nba",
            "basketball_ncaab",
            "americanfootball_nfl",
            "americanfootball_ncaaf",
            "icehockey_nhl",
            "baseball_mlb",
            "soccer_usa_mls",
            "soccer_epl",
            "soccer_spain_la_liga",
            "soccer_uefa_champs_league"
        ]

    tz_est = timezone(timedelta(hours=-5))
    ahora_est = datetime.now(tz_est)
    fin_dia_est = ahora_est.replace(hour=23, minute=59, second=59)

    cartelera = []

    for deporte in deportes:
        url = f"https://api.the-odds-api.com/v4/sports/{deporte}/odds/"
        params = {
            "apiKey": odds_api_key,
            "regions": "us",
            "markets": "h2h,spreads",
            "bookmakers": "hardrockbet",
            "oddsFormat": "american"
        }
        try:
            r = session.get(url, params=params, timeout=12)
            if r.status_code != 200:
                continue

            for juego in r.json():
                inicio_utc = datetime.fromisoformat(juego["commence_time"].replace("Z", "+00:00"))
                inicio_est = inicio_utc.astimezone(tz_est)
                if not (ahora_est - timedelta(hours=1) <= inicio_est <= fin_dia_est):
                    continue

                lineas_texto = []
                for book in juego.get("bookmakers", []):
                    if book.get("key") != "hardrockbet":
                        continue
                    for market in book.get("markets", []):
                        m_key = market.get("key")
                        if m_key not in ("h2h", "spreads"):
                            continue

                        nombre_mercado = "Moneyline" if m_key == "h2h" else "Spread/Hándicap"
                        opciones = []
                        for o in market.get("outcomes", []):
                            punto = f" ({o['point']:+g})" if "point" in o and o["point"] is not None else ""
                            momio = f"{o['price']:+d}" if isinstance(o["price"], int) else str(o["price"])
                            opciones.append(f"{o['name']}{punto}: {momio}")
                        lineas_texto.append(f"{nombre_mercado} -> {', '.join(opciones)}")

                if lineas_texto:
                    hora_str = inicio_est.strftime("%I:%M %p EST")
                    cartelera.append(
                        f"[{juego.get('sport_title', deporte)}] {juego['away_team']} @ {juego['home_team']} ({hora_str})\n"
                        f"   Líneas Hard Rock: {' | '.join(lineas_texto)}"
                    )
        except Exception:
            continue

    return "\n\n".join(cartelera)

# ==========================================================
# 2. CONSULTA A OPENROUTER (TUS MODELOS EXACTOS)
# ==========================================================
def consultar_ia(model_id, prompt, key, system_prompt="Eres un analista experto."):
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://streamlit.app",
        "X-Title": "Coliseo de Expertos AI"
    }
    payload = {
        "model": model_id,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt}
        ]
    }

    try:
        response = session.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers=headers,
            json=payload,
            timeout=(10, 110)
        )
    except requests.RequestException as e:
        return {"status": "ERROR", "content": f"Error de conexión ({model_id}): {e}"}

    detalle = f"Modelo: {model_id}\nHTTP: {response.status_code}\nRespuesta:\n{response.text[:3000]}"

    if response.status_code != 200:
        return {"status": "ERROR", "content": detalle}

    try:
        data = response.json()
    except ValueError:
        return {"status": "ERROR", "content": f"JSON inválido.\n{detalle}"}

    if not isinstance(data, dict) or data.get("error"):
        return {"status": "ERROR", "content": detalle}

    choices = data.get("choices") or []
    if choices:
        texto = (choices[0].get("message") or {}).get("content")
        if isinstance(texto, str) and texto.strip():
            return {"status": "OK", "content": texto.strip()}

    return {"status": "ERROR", "content": f"Sin texto utilizable.\n{detalle}"}

def obtener_contenido_seguro(respuesta):
    return respuesta["content"] if respuesta["status"] == "OK" else "No disponible (Agente fuera de línea)."

# ==========================================================
# 3. PIPELINE DE 3 FASES (TUS IAs Y DIRECCIONES INTACTAS)
# ==========================================================
def ejecutar_pipeline_coliseo(pregunta, api_key, callback_progreso=None):
    regla_no_totals = (
        "REGLA ESTRICTA: Queda TOTALMENTE PROHIBIDO recomendar, analizar o incluir apuestas de "
        "Over/Under (Altas/Bajas o totales de puntos/goles). Enfócate exclusivamente en ganador directo "
        "(Moneyline), Hándicap/Spread o doble oportunidad."
    )

    if callback_progreso:
        callback_progreso("📡 Fase 1/3: Buscando datos en vivo y estadísticas...")

    prompt_fact = (
        f"Investiga a fondo y extrae el contexto real actual, bajas, lesiones, estadísticas clave y "
        f"datos de última hora para los siguientes eventos deportivos de hoy:\n{pregunta}\n\n{regla_no_totals}"
    )

    with ThreadPoolExecutor(max_workers=3) as executor:
        f_perp = executor.submit(
            consultar_ia, "perplexity/sonar", prompt_fact, api_key,
            f"Eres el Fact-Checker deportivo universal. Trae datos reales y actualizados de internet para cualquier deporte. {regla_no_totals}"
        )
        f_coh = executor.submit(
            consultar_ia, "deepseek/deepseek-chat-v3.1", f"{pregunta}\n\n{regla_no_totals}", api_key,
            f"Eres el Administrador de Datos. Organiza, procesa y cruza de forma matemática la información estadística entregada, buscando patrones de valor. {regla_no_totals}"
        )
        f_llam = executor.submit(
            consultar_ia, "google/gemini-2.5-pro", f"{pregunta}\n\n{regla_no_totals}", api_key,
            f"Eres el Generalista Deportivo. Ofrece una perspectiva situacional rápida y directa sobre el enfrentamiento o escenario planteado. {regla_no_totals}"
        )

        call_perplexity = f_perp.result()
        call_cohere = f_coh.result()
        call_llama = f_llam.result()

    if callback_progreso:
        callback_progreso("⚖️ Fase 2/3: Auditando probabilidades, incongruencias e intangibles...")

    prompt_debate = f"""
    CONSULTA ORIGINAL: {pregunta}

    REPORTE DE CONTEXTO WEB (Perplexity): {obtener_contenido_seguro(call_perplexity)}
    ANÁLISIS ESTADÍSTICO (Administrador): {obtener_contenido_seguro(call_cohere)}
    PERSPECTIVA SITUACIONAL (Llama): {obtener_contenido_seguro(call_llama)}

    Tu tarea: Evalúa críticamente esta información. Analiza las ventajas competitivas reales, tendencias del encuentro y la lógica de las probabilidades para determinar dónde está el verdadero valor del pick, neutralizando sesgos.
    {regla_no_totals}
    """

    with ThreadPoolExecutor(max_workers=4) as executor:
        f_deep = executor.submit(
            consultar_ia, "deepseek/deepseek-v4-pro", prompt_debate, api_key,
            f"Eres DeepSeek R1. Analiza con lógica matemática estricta la probabilidad de éxito de cada escenario basado en los datos recabados. {regla_no_totals}"
        )
        f_code = executor.submit(
            consultar_ia, "mistralai/codestral-2508", prompt_debate, api_key,
            f"Eres el Auditor Eficiente. Identifica incongruencias numéricas, datos cruzados falsos o contradicciones entre los reportes previos. {regla_no_totals}"
        )
        f_grok = executor.submit(
            consultar_ia, "x-ai/grok-4.20", prompt_debate, api_key,
            f"Eres Grok. Evalúa las variables intangibles, el factor de localía, motivación o comportamiento reciente en la disciplina analizada. {regla_no_totals}"
        )
        f_gem = executor.submit(
            consultar_ia, "google/gemini-2.5-pro", prompt_debate, api_key,
            f"Eres Gemini. Procesa todo el volumen masivo de argumentos anteriores para estructurar un panorama contextual completo del evento. {regla_no_totals}"
        )

        call_deepseek = f_deep.result()
        call_codestral = f_code.result()
        call_grok = f_grok.result()
        call_gemini = f_gem.result()

    if callback_progreso:
        callback_progreso("👑 Fase 3/3: Emitiendo veredicto final del Juez Supremo...")

    debate_completo = f"""
    CONSULTA DEL EVENTO: {pregunta}

    --- FASE 1: DATOS Y HECHOS ---
    Perplexity: {obtener_contenido_seguro(call_perplexity)}
    Datos/Patrones: {obtener_contenido_seguro(call_cohere)}
    Situacional: {obtener_contenido_seguro(call_llama)}

    --- FASE 2: DEBATE TÉCNICO Y AUDITORÍA ---
    Lógica Matemática (DeepSeek): {obtener_contenido_seguro(call_deepseek)}
    Auditoría de Contradicciones (Codestral): {obtener_contenido_seguro(call_codestral)}
    Variables Intangibles (Grok): {obtener_contenido_seguro(call_grok)}
    Síntesis Contextual (Gemini): {obtener_contenido_seguro(call_gemini)}
    """

    call_claude = consultar_ia(
        "anthropic/claude-sonnet-5.5",
        debate_completo,
        api_key,
        (
            "Eres el Analista Clínico de Anthropic. Actúas como el Juez Supremo del Coliseo. "
            "Filtra de forma definitiva todo el debate de tus compañeros y extrae con precisión matemática "
            "las 2 o 3 mejores opciones/jugadas con mayor factor de ganar en este deporte. "
            "PROHIBIDO incluir apuestas Over/Under o totales de puntos/goles: solo Moneyline o Spread/Hándicap. "
            "Muestra los resultados finales de forma sumamente bonita, limpia y compacta para una pantalla móvil, "
            "empleando viñetas y negritas."
           
 "REGLA DE NO BET OBLIGATORIO (PROHIBIDO FORZAR TOP 3):
   - No estás obligado a entregar 3 jugadas. Si tras auditar la cartelera detectas que los partidos son "coin flips" (50/50), carecen de datos verificables o ningún pick ofrece ventaja real frente al vigorish, TIENES PROHIBIDO rellenar el podio.
   - Emite únicamente los picks que pasen todos los filtros (puede ser 1 solo pick o 2).
   - Si NINGÚN partido cumple los criterios mínimos de calidad, cancela el formato de podio y responde exactamente:
     "🛑 JORNADA SIN VALOR — NO APOSTAR. Ningún partido de la cartelera supera el umbral de riesgo/beneficio tras la auditoría.""

 "PENALIZACIÓN POR LESIÓN SIMÉTRICA:
   - Queda estrictamente prohibido recomendar un equipo basándose en las lesiones del rival si el equipo elegido TAMBIÉN tiene fuera (OUT) o en duda seria (Doubtful) a uno de sus 3 jugadores principales o titulares clave.
   - Si ambos equipos llegan mermados (ej. rival sin una estrella, pero nuestro equipo sin su pívot o base titular), el argumento de ventaja médica queda ANULADO automáticamente y el pick debe descartarse, salvo que exista otra ventaja independiente comprobada."

 "TOPE DE MOMIO Y CONDICIÓN MÉDICA:
   - Prohibido recomendar cualquier Moneyline más caro de -220 (ej. -375, -450, -600 quedan descartados automáticamente por riesgo asimétrico).
   - Si un pick depende de que una estrella rival sea baja (estatus Doubtful/Questionable), no lo publiques como pick activo; muévelo a una sección de "⚠️ EN ESPERA DE CONFIRMACIÓN MÉDICA" indicando la condición exacta para entrar o descartar.
""
        )
    )

    resultados = {
        "perplexity": call_perplexity,
        "cohere": call_cohere,
        "llama": call_llama,
        "deepseek": call_deepseek,
        "codestral": call_codestral,
        "grok": call_grok,
        "gemini": call_gemini,
        "claude": call_claude,
        "fecha": datetime.now().strftime("%Y-%m-%d %I:%M %p")
    }

    with open("ultimo_veredicto.json", "w", encoding="utf-8") as f:
        json.dump(resultados, f, ensure_ascii=False, indent=2)

    return resultados

# ==========================================================
# 4. ENVÍO OFICIAL POR TELEGRAM (SIN LÍMITES NI BLOQUEOS)
# ==========================================================
def enviar_whatsapp(chat_id, bot_token, mensaje):
    """
    Envía el veredicto directo a tu Telegram personal.
    Mantiene el nombre de función para compatibilidad directa con ejecutar_5pm.py.
    """
    if not chat_id or not bot_token:
        return False, "Falta Chat ID o Token de Telegram."

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    try:
        # Divide en bloques de 4000 caracteres si el análisis es muy largo
        for i in range(0, len(mensaje), 4000):
            r = session.post(url, json={
                "chat_id": str(chat_id).strip(),
                "text": mensaje[i:i+4000]
            }, timeout=20)
            if r.status_code != 200:
                return False, r.text
        return True, "Enviado correctamente"
    except Exception as e:
        return False, str(e)
