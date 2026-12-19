"""Clipeadora en vivo: mira el chat del live y, cuando explota, corta los ultimos
1-3 minutos, los pone verticales (sin subtitulos) y los guarda para que tu
elijas en la pagina cuales se publican en TikTok.

No graba el live: solo guarda en memoria temporal los ultimos ~4 minutos
y los va borrando/sobrescribiendo sin parar.

  python clipper.py
Variables: LIVE_URL, CLIP_SECONDS (60-180), COOLDOWN_MIN, MAX_CLIPS, SPIKE_X, MIN_MSGS, TITLE
"""
import collections, glob, math, os, re, subprocess, sys, threading, time

LIVE_URL = os.environ.get("LIVE_URL", "https://www.youtube.com/@Alofokeradioshow/live")
CLIP_SECONDS = max(60, min(180, int(os.environ.get("CLIP_SECONDS", "90"))))
AFTER_SECONDS = int(os.environ.get("AFTER_SECONDS", "10"))      # espera tras el pico para que el momento termine
COOLDOWN = int(os.environ.get("COOLDOWN_SEC", "60"))
MAX_GAP = int(os.environ.get("MAX_GAP_SEC", "170"))      # como minimo un clip cada ~3 minutos      # si pasa este tiempo sin clip, corta el mejor momento igual
MAX_CLIPS = int(os.environ.get("MAX_CLIPS", "120"))                # clips por sesion (se revisan antes de publicar)
SPIKE_X = float(os.environ.get("SPIKE_X", "1.8"))
MIN_MSGS = int(os.environ.get("MIN_MSGS", "15"))
WINDOW = 15
WARMUP = 60
MAX_RUNTIME = int(os.environ.get("MAX_RUNTIME_MIN", "340")) * 60
HASHTAGS = "#lacasadealofoke3 #alofoke #clip #viral"
TITLE = os.environ.get("TITLE", "La Casa de Alofoke 3 \U0001F525 " + HASHTAGS)
SEG = 10
BUF = "buffer"
HYPE = re.compile(r"(ja){2,}|(js){2,}|jaj|xd|\U0001F602|\U0001F923|\U0001F480|\U0001F525|\U0001F631|wao|diablo|klk|lol", re.I)

events = collections.deque()   # (timestamp, peso)
stop = threading.Event()


LOGS = collections.deque(maxlen=12)
STATE = {"estado": "arrancando", "clips": 0, "descartados_ia": 0, "ultimo": "", "inicio": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}


def log(*a):
    line = time.strftime("%H:%M:%S") + " " + " ".join(str(x) for x in a)
    print(line, flush=True)
    LOGS.append(time.strftime("%Y-%m-%d %H:%M:%S UTC ", time.gmtime()) + " ".join(str(x) for x in a))


def status_loop():
    """Publica cada minuto que esta haciendo la clipeadora (rama 'status', status.json)."""
    import json
    token = os.environ.get("GH_TOKEN")
    if not token:
        return
    repo = f"https://x-access-token:{token}@github.com/{os.environ['GITHUB_REPOSITORY']}.git"
    os.makedirs("statusrepo", exist_ok=True)
    g = lambda *a: subprocess.run(["git", *a], cwd="statusrepo", capture_output=True, text=True)
    if not os.path.isdir("statusrepo/.git"):
        g("init", "-q", "-b", "status"); g("remote", "add", "origin", repo)
        g("config", "user.name", "autoclips-bot"); g("config", "user.email", "autoclips-bot@users.noreply.github.com")
    while True:
        data = dict(STATE, actualizado=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()), log=list(LOGS)[::-1])
        json.dump(data, open("statusrepo/status.json", "w"), ensure_ascii=False, indent=1)
        g("add", "-A")
        sha = g("commit-tree", g("write-tree").stdout.strip(), "-m", "status").stdout.strip()
        if sha:
            g("reset", "-q", "--soft", sha); g("push", "-q", "-f", "origin", "HEAD:status")
        if stop.is_set() and STATE["estado"].startswith("apagada"):
            return
        time.sleep(60)


def resolve():
    for intento in range(6):
        try:
            return _resolve()
        except RuntimeError as e:
            log(f"YouTube no abrio el live (intento {intento + 1}/6). Reintento en 40 s.")
            if intento == 5:
                relanzar()
                raise
            time.sleep(40)


def relanzar():
    # Pide una corrida nueva (otra maquina, otra IP) antes de salir, sin esperar al vigilante.
    try:
        r = subprocess.run(["gh", "workflow", "run", "clipper.yml", "--ref", "main"], capture_output=True, text=True, timeout=60)
        log("Pedi una corrida nueva con otra IP." if r.returncode == 0 else f"No pude pedir corrida nueva: {r.stderr.strip()[-120:]}")
    except Exception as e:
        log("No pude pedir corrida nueva:", e)


CLIENTS = ("web_embedded", "default", "tv", "web_safari", "mweb", "android_vr")


def _resolve():
    base = ["yt-dlp", "--no-warnings", "-f", "best[height<=1080]/best", "--print", "id", "-g"]
    if os.environ.get("YT_COOKIES"):
        with open("cookies.txt", "w") as f:
            f.write(os.environ["YT_COOKIES"])
    modos = []
    if os.path.exists("cookies.txt"):
        modos.append(("con cuenta", ["--cookies", "cookies.txt"]))
    modos.append(("sin cuenta", []))
    err = ""
    for nombre, extra in modos:
        for client in CLIENTS:
            out = subprocess.run(base + extra + ["--extractor-args", f"youtube:player_client={client}", LIVE_URL],
                                 capture_output=True, text=True, timeout=120)
            lines = [l for l in out.stdout.splitlines() if l.strip()]
            if out.returncode == 0 and len(lines) >= 2:
                log(f"Abierto con cliente {client} ({nombre})")
                return lines[0], lines[-1]
            err = out.stderr.strip()[-200:]
            log(f"Cliente {client} bloqueado ({nombre})")
    raise RuntimeError(f"yt-dlp no pudo abrir el live: {err}")


def chat_thread(video_id):
    from chat_downloader import ChatDownloader
    try:
        for m in ChatDownloader(cookies="cookies.txt" if os.path.exists("cookies.txt") else None).get_chat(f"https://www.youtube.com/watch?v={video_id}"):
            if stop.is_set():
                return
            w = 2 if HYPE.search(m.get("message") or "") else 1
            if m.get("money"):
                w += 2
            events.append((time.time(), w))
    except Exception as e:
        log("Chat se corto (sigo con audio):", e)


def buffer_proc(stream_url):
    os.makedirs(BUF, exist_ok=True)
    for f in glob.glob(f"{BUF}/*.ts"):
        os.remove(f)
    wrap = math.ceil(240 / SEG)
    return subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-reconnect", "1", "-reconnect_streamed", "1", "-i", stream_url, "-c", "copy",
                             "-f", "segment", "-segment_time", str(SEG), "-segment_wrap", str(wrap),
                             "-reset_timestamps", "0", f"{BUF}/s%03d.ts"])


def score(now, start, end):
    return sum(w for t, w in events if now - end <= t < now - start)


HQ_KBPS = max(1500, min(4000, int(44 * 8 * 1000 / max(CLIP_SECONDS, 1))))   # alta calidad, <45 MB para Telegram


def make_clip(path, listfile="list.txt"):
    segs = sorted(glob.glob(f"{BUF}/*.ts"), key=os.path.getmtime)[:-1]   # el ultimo se esta escribiendo
    segs = segs[-math.ceil(CLIP_SECONDS / SEG):]
    if len(segs) * SEG < 50:
        raise RuntimeError("Todavia no hay suficiente buffer")
    src = "concat:" + "|".join(segs)   # union byte a byte: el audio y el video quedan en sincronia
    logo = "assets/logo.png" if os.path.exists("assets/logo.png") else None
    vf = ("[0:v]split[a][b];[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=8:2,scale=1080:1920[bg];"
          "[b]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2[m];")
    if logo:   # logo coki_clip centrado en la franja de abajo
        vf += "[1:v]format=rgba,colorchannelmixer=aa=0.92[lg];[m][lg]overlay=(W-w)/2:1590-h/2,format=yuv420p[v]"
    else:
        vf += "[m]format=yuv420p[v]"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-fflags", "+genpts", "-i", src,
                    *(["-i", logo] if logo else []),
                    "-filter_complex", vf, "-map", "[v]", "-map", "0:a?", "-t", str(CLIP_SECONDS),
                    "-af", "aresample=async=1000", "-fps_mode", "cfr", "-r", "30",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-maxrate", f"{HQ_KBPS}k", "-bufsize", f"{HQ_KBPS * 2}k",
                    "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", path], check=True, timeout=600)


LOUD = {}


def make_preview(src, dst):
    """Copia liviana (540x960) para la pagina; la de alta calidad va a Telegram/TikTok."""
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-vf", "scale=540:960",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-maxrate", "1200k", "-bufsize", "2400k",
                    "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", dst], check=True, timeout=300)



def seg_loudness():
    """Volumen medio (dB) de cada segmento terminado del buffer."""
    segs = sorted(glob.glob(f"{BUF}/*.ts"), key=os.path.getmtime)[:-1]
    for sg in segs[-3:]:
        key = (sg, int(os.path.getmtime(sg)))
        if key in LOUD:
            continue
        out = subprocess.run(["ffmpeg", "-hide_banner", "-i", sg, "-vn", "-af", "volumedetect", "-f", "null", "-"],
                             capture_output=True, text=True).stderr
        m = re.search(r"mean_volume: (-?[\d.]+) dB", out)
        LOUD[key] = float(m.group(1)) if m else None
    vals = [v for k, v in sorted(LOUD.items(), key=lambda kv: kv[0][1]) if v is not None]
    while len(LOUD) > 200:
        LOUD.pop(min(LOUD, key=lambda k: k[1]))
    if len(vals) < 6:
        return 0.0
    recent = max(vals[-2:])
    hist = sorted(vals[:-2])
    return recent - hist[len(hist) // 2]   # dB por encima de lo normal


def ai_judge(path, mp3="a.mp3"):
    """Gemini escucha el clip y dice si vale la pena (1-10) y propone titulo."""
    import base64, json, requests
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", path, "-vn", "-ac", "1", "-b:a", "48k", mp3], check=True)
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    audio = base64.b64encode(open(mp3, "rb").read()).decode()
    frames = []
    for i, t in enumerate((10, CLIP_SECONDS // 2, CLIP_SECONDS - 15)):
        fj = f"{mp3}_{i}.jpg"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", str(t), "-i", path,
                        "-frames:v", "1", "-vf", "scale=360:-2", fj])
        if os.path.exists(fj):
            frames.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(open(fj, "rb").read()).decode()}})
            os.remove(fj)
    prompt = ("Eres editor de clips virales de 'La Casa de Alofoke' (reality dominicano en vivo 24/7). Escucha el audio y mira las imagenes "
              "de este fragmento (peleas, discusiones, chismes, confesiones, risas, bailes, momentos polemicos valen mas; "
              "gente durmiendo, silencio o pantallas de espera valen poco) y "
              "Si se escucha o se ve a alguien de la casa (por ejemplo Hector, Masha, Supremo, Edward), pon su nombre en el titulo, porque la gente busca por nombre. "
              "responde SOLO JSON: {\"score\": 1-10 (que tan viral/gracioso/polemico es para TikTok), "
              "\"titulo\": \"titulo corto y llamativo en espanol dominicano, max 80 caracteres, sin hashtags\", "
              "\"motivo\": \"max 12 palabras\"}")
    body = {"contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": "audio/mp3", "data": audio}}] + frames}],
            "generationConfig": {"response_mime_type": "application/json"}}
    for model in (os.environ.get("GEMINI_MODEL", "gemini-flash-latest"), "gemini-3.5-flash-lite"):
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              params={"key": key}, json=body, timeout=40)
            if r.status_code == 200:
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(txt)
            log(f"Gemini {model}: {r.status_code}")

        except Exception as e:
            log("Gemini error:", e)
    return None


PROMPT_TXT = ("Eres editor de clips virales de 'La Casa de Alofoke' (reality dominicano en vivo 24/7). "
              "Peleas, discusiones, chismes, confesiones, risas y momentos polemicos valen mas; silencio o relleno vale poco. "
              "Si se escucha o se ve a alguien de la casa (por ejemplo Hector, Masha, Supremo, Edward), pon su nombre en el titulo, porque la gente busca por nombre. "
              "Con esta transcripcion del fragmento responde SOLO JSON: {\"score\": 1-10, \"titulo\": \"titulo corto llamativo en "
              "espanol dominicano, max 80 caracteres, sin hashtags\", \"motivo\": \"max 12 palabras\"}\n\nTRANSCRIPCION:\n")
_MODELS = {}


def _json_from(txt):
    import json
    m = re.search(r"\{.*\}", txt or "", re.S)
    return json.loads(m.group(0)) if m else None


def groq_transcribe(mp3):
    import requests
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return ""
    try:
        r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", headers={"Authorization": f"Bearer {key}"},
                          files={"file": ("a.mp3", open(mp3, "rb"), "audio/mpeg")},
                          data={"model": "whisper-large-v3-turbo", "language": "es"}, timeout=30)
        return r.json().get("text", "") if r.status_code == 200 else ""
    except Exception as e:
        log("Groq whisper error:", e)
        return ""


def _pick(url, key, prefer, free_only=False):
    import requests
    if url in _MODELS:
        return _MODELS[url]
    try:
        ids = [m["id"] for m in requests.get(url.split("#")[0], headers={"Authorization": f"Bearer {key}"}, timeout=15).json().get("data", [])]
    except Exception:
        ids = []
    if free_only:
        ids = [i for i in ids if i.endswith(":free")]
    pick = next((i for p in prefer for i in ids if p in i.lower()), ids[0] if ids else None)
    _MODELS[url] = pick
    return pick


def chat_judge(name, base, key, model, text):
    import requests
    try:
        r = requests.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"}, timeout=40,
                          json={"model": model, "messages": [{"role": "user", "content": PROMPT_TXT + text[:6000]}], "temperature": 0.3})
        if r.status_code == 200:
            return _json_from(r.json()["choices"][0]["message"]["content"])
        log(f"{name} {model}: {r.status_code}")
    except Exception as e:
        log(f"{name} error:", e)
    return None


def multi_judge(path, mp3):
    """5 IAs en paralelo: Gemini (audio + imagenes) y, con la transcripcion de Whisper (Groq),
    Llama en Groq y 3 modelos gratis de OpenRouter. Promedia los votos; ninguna puede atrasar mas de ~40 s."""
    from concurrent.futures import ThreadPoolExecutor, wait
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", path, "-vn", "-ac", "1", "-b:a", "48k", mp3], check=True)
    ex = ThreadPoolExecutor(max_workers=6)
    jobs = {"Gemini": ex.submit(ai_judge, path, mp3)}
    text = groq_transcribe(mp3)
    if text.strip():
        gk = os.environ.get("GROQ_API_KEY")
        if gk:
            m = _pick("https://api.groq.com/openai/v1/models", gk, ["llama-3.3-70b", "gpt-oss-120b", "llama", "qwen"])
            if m:
                jobs["Groq"] = ex.submit(chat_judge, "Groq", "https://api.groq.com/openai/v1", gk, m, text)
        ok = os.environ.get("OPENROUTER_API_KEY")
        if ok:
            n = 0
            for fam in ("deepseek", "llama", "qwen", "gemma", "mistral"):
                if n >= 3:
                    break
                m = _pick(f"https://openrouter.ai/api/v1/models#{fam}", ok, [fam], free_only=True)
                if m and fam in m.lower():
                    jobs[f"OR-{fam}"] = ex.submit(chat_judge, "OpenRouter", "https://openrouter.ai/api/v1", ok, m, text)
                    n += 1
    wait(list(jobs.values()), timeout=45)
    votes = [(k, f.result()) for k, f in jobs.items() if f.done() and not f.exception() and f.result()]
    ex.shutdown(wait=False, cancel_futures=True)
    scores = [float(v["score"]) for _, v in votes if isinstance(v.get("score"), (int, float))]
    if not scores:
        return None
    best = dict(votes)
    lead = best.get("Gemini") or votes[0][1]
    return {"score": round(sum(scores) / len(scores), 1), "titulo": lead.get("titulo"),
            "motivo": lead.get("motivo"), "votos": {n: v.get("score") for n, v in votes}, "texto": text[:300]}


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def publish_media(video, thumb, keep=60):
    """Guarda el clip en la rama 'media' (un solo commit con los ultimos clips) y devuelve el sha.
    Se sirve por jsDelivr con el tipo correcto para que el video se reproduzca en el telefono."""
    import shutil
    repo = f"https://x-access-token:{os.environ['GH_TOKEN']}@github.com/{os.environ['GITHUB_REPOSITORY']}.git"
    if not os.path.isdir("media/.git"):
        r = subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", "media", repo, "media"])
        if r.returncode != 0:
            os.makedirs("media", exist_ok=True)
            subprocess.run(["git", "init", "-q", "-b", "media"], cwd="media")
            subprocess.run(["git", "remote", "add", "origin", repo], cwd="media")
    m = lambda *a: subprocess.run(["git", *a], cwd="media", capture_output=True, text=True)
    m("config", "user.name", "autoclips-bot"); m("config", "user.email", "autoclips-bot@users.noreply.github.com")
    shutil.copy(video, "media/" + os.path.basename(video)); shutil.copy(thumb, "media/" + os.path.basename(thumb))
    vids = sorted(glob.glob("media/clip_*.mp4"))
    for old in vids[:-keep]:
        for f in (old, old[:-4] + ".jpg"):
            if os.path.exists(f):
                os.remove(f)
    m("add", "-A")
    tree = m("write-tree").stdout.strip()
    sha = m("commit-tree", tree, "-m", "clips").stdout.strip()
    m("reset", "-q", "--soft", sha)
    r = m("push", "-q", "-f", "origin", "HEAD:media")
    if r.returncode != 0:
        raise RuntimeError("No pude subir el clip: " + r.stderr[-200:].replace(os.environ["GH_TOKEN"], "***"))
    return sha


def save_for_review(path, n, cur, base, ai=None, why=""):
    """Sube el clip a la Release 'clips' y lo anota en clips/index.json como pendiente."""
    import json
    cid = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    video, thumb = f"clip_{cid}.mp4", f"clip_{cid}.jpg"
    hq = f"hq_{cid}.mp4"
    os.replace(path, hq)
    make_preview(hq, video)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "20", "-i", video,
                    "-frames:v", "1", "-vf", "scale=360:-2", thumb], check=True)
    sha = publish_media(video, thumb)
    tg_video = hq
    base_url = f"https://cdn.jsdelivr.net/gh/{os.environ['GITHUB_REPOSITORY']}@{sha}/"
    for attempt in range(3):
        git("pull", "--rebase", "-q")
        idx_path = "clips/index.json"
        idx = json.load(open(idx_path)) if os.path.exists(idx_path) else []
        idx.insert(0, {"id": cid, "video": base_url + video, "thumb": base_url + thumb,
                       "at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "seconds": CLIP_SECONDS,
                       "chat": int(cur), "normal": round(base, 1), "status": "pendiente",
                       "why": why, "ai_score": (ai or {}).get("score"), "ai_reason": (ai or {}).get("motivo"),
                       "ai_votes": (ai or {}).get("votos"),
                       "title": (((ai or {}).get("titulo") or "").strip() + " " + HASHTAGS).strip() if ai else TITLE})
        os.makedirs("clips", exist_ok=True)
        json.dump(idx, open(idx_path, "w"), indent=1, ensure_ascii=False)
        git("add", idx_path)
        git("commit", "-q", "-m", f"Nuevo clip {cid}")
        if git("push", "-q").returncode == 0:
            break
        git("reset", "-q", "--hard", "origin/main")
    try:
        import importlib, telegram_bot
        importlib.reload(telegram_bot)   # toma cambios del bot sin reiniciar la clipeadora
        if telegram_bot.enabled():
            import shutil
            tg_copy = f"tg_{cid}.mp4"
            shutil.copy(tg_video, tg_copy)
            def _tg(path=tg_copy, c=cid, item=dict(idx[0])):
                try:
                    telegram_bot.send_clip(path, c, item)
                finally:
                    if os.path.exists(path):
                        os.remove(path)
            threading.Thread(target=_tg, daemon=True).start()
    except Exception as e:
        log("Telegram no pudo mandar el clip:", e)
    for f in (video, thumb, hq):
        if os.path.exists(f):
            os.remove(f)
    return cid


WORK_LOCK = threading.Lock()


def process_clip(n, cur, base, why):
    """Corta, revisa con IA y sube el clip en segundo plano (la deteccion sigue mientras tanto)."""
    threading.current_thread().name = f"clip-{n}"
    time.sleep(AFTER_SECONDS)
    path = f"clip_{n}.mp4"
    try:
        make_clip(path, f"list_{n}.txt")
        ai = multi_judge(path, f"a_{n}.mp3")
        if ai and isinstance(ai.get("score"), (int, float)) and ai["score"] < float(os.environ.get("MIN_SCORE", "0")):
            STATE["descartados_ia"] += 1
            log(f"IA lo descarto ({ai.get('score')}/10): {ai.get('motivo')}")
        else:
            with WORK_LOCK:
                cid = save_for_review(path, n, cur, base, ai, why)
                STATE["clips"] += 1
                STATE["ultimo"] = cid
                log(f"Clip nuevo listo en la pagina: {cid}" + (f" (IA {ai.get('score')}/10 {ai.get('votos')}: {ai.get('titulo')})" if ai else ""))
    except Exception as e:
        log("Error con el clip:", e)
    finally:
        for f in (path, f"a_{n}.mp3", f"list_{n}.txt"):
            if os.path.exists(f):
                os.remove(f)


def main():
    started = time.time()
    threading.Thread(target=status_loop, daemon=True).start()
    try:
        import telegram_bot
        if telegram_bot.enabled():
            threading.Thread(target=telegram_bot.loop, args=(stop, WORK_LOCK, log), daemon=True).start()
            log("Bot de Telegram escuchando.")
            threading.Thread(target=telegram_bot.ensure_keyboard, args=(WORK_LOCK,), daemon=True).start()
    except Exception as e:
        log("Telegram no arranco:", e)
    STATE["estado"] = "conectando al live"
    video_id, stream = resolve()
    log(f"Live encontrado: {video_id}. Clips de {CLIP_SECONDS}s.")
    threading.Thread(target=chat_thread, args=(video_id,), daemon=True).start()
    proc = buffer_proc(stream)
    STATE["estado"] = "mirando el live"
    last_clip, clips, fails = 0, 0, 0
    while not stop.is_set() and time.time() - started < MAX_RUNTIME and clips < MAX_CLIPS:
        time.sleep(3)
        if proc.poll() is not None:
            fails += 1
            if fails > 5:
                log("El stream se cayo varias veces; paro.")
                break
            log("Reconectando stream...")
            try:
                video_id, stream = resolve()
            except RuntimeError:
                break
            proc = buffer_proc(stream)
        now = time.time()
        if os.path.exists("state/pausa.txt"):
            if STATE["estado"] != "descansando":
                STATE["estado"] = "descansando"
                log("En descanso (Telegram). No saco clips.")
            last_clip = now
            continue
        elif STATE["estado"] == "descansando":
            STATE["estado"] = "mirando el live"
            log("Desperte (Telegram). Vuelvo a sacar clips.")
        while events and events[0][0] < now - 900:
            events.popleft()
        ahora = os.path.exists("clip_ahora.flag")
        if ahora:
            os.remove("clip_ahora.flag")
        if not ahora and (now - started < WARMUP or now - last_clip < COOLDOWN):
            continue
        cur = score(now, 0, WINDOW)
        base = score(now, WINDOW, 600) / ((600 - WINDOW) / WINDOW)
        loud = seg_loudness()
        why = ""
        if ahora:
            why = "pedido por ti (Clip ahora)"
        elif cur >= MIN_MSGS and cur >= SPIKE_X * max(base, 1):
            why = f"chat {cur} vs {base:.0f}"
        elif loud >= 6:
            why = f"audio +{loud:.0f} dB"
        elif now - max(last_clip, started - WARMUP) > MAX_GAP:
            why = "mejor momento reciente"
        if why:
            log(f"Momento detectado ({why}). Cortando y revisando con IA...")
            last_clip = now
            clips += 1
            threading.Thread(target=process_clip, args=(clips, cur, base, why), daemon=True).start()
    for t in threading.enumerate():
        if t.name.startswith("clip-"):
            t.join(timeout=600)
    stop.set()
    proc.terminate()
    log(f"Turno terminado. {clips} momento(s) detectados. El siguiente turno arranca solo.")
    STATE["estado"] = "apagada (cambio de turno)"
    time.sleep(70)


if __name__ == "__main__":
    if "--probe" in sys.argv:
        print("Live abierto:", resolve()[0])
    else:
        main()
