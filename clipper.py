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
AFTER_SECONDS = int(os.environ.get("AFTER_SECONDS", "20"))      # espera tras el pico para que el momento termine
COOLDOWN = int(os.environ.get("COOLDOWN_MIN", "4")) * 60
MAX_CLIPS = int(os.environ.get("MAX_CLIPS", "40"))                # clips por sesion (se revisan antes de publicar)
SPIKE_X = float(os.environ.get("SPIKE_X", "2.5"))
MIN_MSGS = int(os.environ.get("MIN_MSGS", "25"))
WINDOW = 15
WARMUP = 180
MAX_RUNTIME = int(os.environ.get("MAX_RUNTIME_MIN", "340")) * 60
TITLE = os.environ.get("TITLE", "La Casa de Alofoke 3 \U0001F525 #lacasadealofoke #alofoke #clips")
SEG = 10
BUF = "buffer"
HYPE = re.compile(r"(ja){2,}|(js){2,}|jaj|xd|\U0001F602|\U0001F923|\U0001F480|\U0001F525|\U0001F631|wao|diablo|klk|lol", re.I)

events = collections.deque()   # (timestamp, peso)
stop = threading.Event()


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def resolve():
    base = ["yt-dlp", "--no-warnings", "-f", "best[height<=720]/best", "--print", "id", "-g"]
    if os.environ.get("YT_COOKIES"):
        with open("cookies.txt", "w") as f:
            f.write(os.environ["YT_COOKIES"])
        base += ["--cookies", "cookies.txt"]
    elif os.path.exists("cookies.txt"):
        base += ["--cookies", "cookies.txt"]
    err = ""
    for client in ("web_embedded", "default", "tv", "web_safari", "mweb", "android_vr"):
        out = subprocess.run(base + ["--extractor-args", f"youtube:player_client={client}", LIVE_URL],
                             capture_output=True, text=True, timeout=120)
        lines = [l for l in out.stdout.splitlines() if l.strip()]
        if out.returncode == 0 and len(lines) >= 2:
            log(f"Abierto con cliente {client}")
            return lines[0], lines[-1]
        err = out.stderr.strip()[-200:]
        log(f"Cliente {client} bloqueado")
    raise RuntimeError(f"yt-dlp no pudo abrir el live: {err}")


def chat_thread(video_id):
    from chat_downloader import ChatDownloader
    try:
        for m in ChatDownloader().get_chat(f"https://www.youtube.com/watch?v={video_id}"):
            if stop.is_set():
                return
            w = 2 if HYPE.search(m.get("message") or "") else 1
            if m.get("money"):
                w += 2
            events.append((time.time(), w))
    except Exception as e:
        log("Chat se corto:", e)
    stop.set()


def buffer_proc(stream_url):
    os.makedirs(BUF, exist_ok=True)
    for f in glob.glob(f"{BUF}/*.ts"):
        os.remove(f)
    wrap = math.ceil(240 / SEG)
    return subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", stream_url, "-c", "copy",
                             "-f", "segment", "-segment_time", str(SEG), "-segment_wrap", str(wrap),
                             "-reset_timestamps", "1", f"{BUF}/s%03d.ts"])


def score(now, start, end):
    return sum(w for t, w in events if now - end <= t < now - start)


def make_clip(path):
    segs = sorted(glob.glob(f"{BUF}/*.ts"), key=os.path.getmtime)[:-1]   # el ultimo se esta escribiendo
    segs = segs[-math.ceil(CLIP_SECONDS / SEG):]
    if len(segs) * SEG < 50:
        raise RuntimeError("Todavia no hay suficiente buffer")
    with open("list.txt", "w") as f:
        f.writelines(f"file '{s}'\n" for s in segs)
    vf = ("[0:v]split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20:5[bg];"
          "[b]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt",
                    "-filter_complex", vf, "-map", "[v]", "-map", "0:a?", "-t", str(CLIP_SECONDS),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-r", "30",
                    "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", path], check=True, timeout=600)


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def save_for_review(path, n, cur, base):
    """Sube el clip a la Release 'clips' y lo anota en clips/index.json como pendiente."""
    import json
    cid = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    video, thumb = f"clip_{cid}.mp4", f"clip_{cid}.jpg"
    os.replace(path, video)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "20", "-i", video,
                    "-frames:v", "1", "-vf", "scale=360:-2", thumb], check=True)
    subprocess.run(["gh", "release", "upload", "clips", video, thumb, "--clobber"], check=True)
    base_url = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/releases/download/clips/"
    for attempt in range(3):
        git("pull", "--rebase", "-q")
        idx_path = "clips/index.json"
        idx = json.load(open(idx_path)) if os.path.exists(idx_path) else []
        idx.insert(0, {"id": cid, "video": base_url + video, "thumb": base_url + thumb,
                       "at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "seconds": CLIP_SECONDS,
                       "chat": int(cur), "normal": round(base, 1), "status": "pendiente", "title": TITLE})
        os.makedirs("clips", exist_ok=True)
        json.dump(idx, open(idx_path, "w"), indent=1, ensure_ascii=False)
        git("add", idx_path)
        git("commit", "-q", "-m", f"Nuevo clip {cid}")
        if git("push", "-q").returncode == 0:
            break
        git("reset", "-q", "--hard", "origin/main")
    for f in (video, thumb):
        if os.path.exists(f):
            os.remove(f)
    return cid


def main():
    started = time.time()
    video_id, stream = resolve()
    log(f"Live encontrado: {video_id}. Clips de {CLIP_SECONDS}s.")
    threading.Thread(target=chat_thread, args=(video_id,), daemon=True).start()
    proc = buffer_proc(stream)
    last_clip, clips, fails = 0, 0, 0
    while not stop.is_set() and time.time() - started < MAX_RUNTIME and clips < MAX_CLIPS:
        time.sleep(3)
        if proc.poll() is not None:
            fails += 1
            if fails > 5:
                log("El stream se cayo varias veces; paro.")
                break
            log("Reconectando stream...")
            video_id, stream = resolve()
            proc = buffer_proc(stream)
        now = time.time()
        while events and events[0][0] < now - 900:
            events.popleft()
        if now - started < WARMUP or now - last_clip < COOLDOWN:
            continue
        cur = score(now, 0, WINDOW)
        base = score(now, WINDOW, 600) / ((600 - WINDOW) / WINDOW)
        if cur >= MIN_MSGS and cur >= SPIKE_X * max(base, 1):
            log(f"Pico en el chat: {cur} vs normal {base:.1f}. Cortando...")
            last_clip = now
            time.sleep(AFTER_SECONDS)
            clips += 1
            path = f"clip_{clips}.mp4"
            try:
                make_clip(path)
                log("Clip guardado para revisar:", save_for_review(path, clips, cur, base))
            except Exception as e:
                log("Error con el clip:", e)
            finally:
                if os.path.exists(path):
                    os.remove(path)
    stop.set()
    proc.terminate()
    log(f"Fin. {clips} clip(s).")


if __name__ == "__main__":
    if "--probe" in sys.argv:
        print("Live abierto:", resolve()[0])
    else:
        main()
