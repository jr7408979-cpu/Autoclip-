"""Bot de Telegram de la clipeadora.
Manda cada clip nuevo al dueno con botones Publicar / Descartar, y los ejecuta el mismo
(no necesita GitHub ni a Hark). Si respondes al video con un texto, lo publica con ese texto.
El primer chat que mande /start queda como dueno (se guarda en state/telegram_owner.txt).
"""
import json, os, re, subprocess, threading, time
import requests

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
API = f"https://api.telegram.org/bot{TOKEN}"
OWNER_FILE = "state/telegram_owner.txt"
PAUSE_FILE = "state/pausa.txt"
KB_FILE = "state/teclado_v3.txt"
BTN_DESCANSO = "😴 Descansar"
BTN_DESPERTAR = "⏰ Despertar"
BTN_RECONECTAR = "🔄 Reconectar"
BTN_CLIP = "✂️ Clip ahora"
BTN_ESTADO = "📊 Estado"
TECLADO = {"keyboard": [[{"text": BTN_CLIP}, {"text": BTN_ESTADO}], [{"text": BTN_DESCANSO}, {"text": BTN_DESPERTAR}], [{"text": BTN_RECONECTAR}]], "resize_keyboard": True, "is_persistent": True}
_lock = threading.Lock()


def enabled():
    return bool(TOKEN)


def _git(*a):
    return subprocess.run(["git", *a], capture_output=True, text=True)


def owner():
    try:
        return int(open(OWNER_FILE).read().strip())
    except Exception:
        return None


def _save_owner(chat_id, work_lock):
    with work_lock:
        os.makedirs("state", exist_ok=True)
        open(OWNER_FILE, "w").write(str(chat_id))
        for _ in range(3):
            _git("add", OWNER_FILE); _git("commit", "-q", "-m", "Dueno del bot de Telegram")
            if _git("push", "-q").returncode == 0:
                break
            _git("pull", "--rebase", "-q")


def paused():
    return os.path.exists(PAUSE_FILE)


def _commit_state(path, msg, work_lock, write):
    with work_lock:
        _git("pull", "--rebase", "-q")
        os.makedirs("state", exist_ok=True)
        if write:
            open(path, "w").write(time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()))
        elif os.path.exists(path):
            os.remove(path)
        for _ in range(3):
            _git("add", "-A", "state"); _git("commit", "-q", "-m", msg)
            if _git("push", "-q").returncode == 0:
                break
            _git("pull", "--rebase", "-q")


def set_pause(on, work_lock):
    _commit_state(PAUSE_FILE, "Clipeadora en descanso (Telegram)" if on else "Clipeadora despierta (Telegram)", work_lock, on)


def ensure_keyboard(work_lock):
    """Manda los botones Descansar / Despertar una sola vez."""
    if not TOKEN or not owner() or os.path.exists(KB_FILE):
        return
    estado = "en descanso 😴" if paused() else "despierta y clipeando ⏰"
    if send(f"Botones abajo: Clip ahora corta los ultimos 90 s, Estado te dice como va, Descansar pausa los clips, Despertar los vuelve a prender, Reconectar la arranca en otra maquina con otra IP (tarda ~4 min). Ahora esta {estado}.", reply_markup=TECLADO):
        _commit_state(KB_FILE, "Teclado de Telegram enviado", work_lock, True)


def reconectar(log):
    """Pide una corrida nueva (otra maquina/IP) y cancela esta para que arranque ya."""
    repo, run = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_RUN_ID")
    r = subprocess.run(["gh", "workflow", "run", "clipper.yml", "--ref", "main"], capture_output=True, text=True)
    if r.returncode != 0:
        log("Telegram: reconectar fallo:", r.stderr.strip()[-120:])
        send("❌ No pude pedir la maquina nueva: " + r.stderr.strip()[-150:])
        return
    log("Telegram: reconectar pedido, cierro esta corrida")
    send("🔄 Listo. Arranca en otra maquina en ~4 min y te sigo mandando clips.", reply_markup=TECLADO)
    if repo and run:
        subprocess.run(["gh", "run", "cancel", run, "-R", repo], capture_output=True, text=True)


def estado_txt():
    try:
        st = json.load(open("statusrepo/status.json"))
    except Exception:
        st = {}
    try:
        idx = json.load(open("clips/index.json"))
    except Exception:
        idx = []
    from datetime import datetime, timezone, timedelta
    from zoneinfo import ZoneInfo
    def _t(a):
        try:
            return datetime.strptime(a, "%Y-%m-%d %H:%M UTC").replace(tzinfo=timezone.utc)
        except Exception:
            return None
    lim = datetime.now(timezone.utc) - timedelta(hours=24)
    n_hoy = sum(1 for c in idx if (_t(c.get("at", "")) or lim) > lim)
    u = _t(idx[0]["at"]) if idx else None
    ult = u.astimezone(ZoneInfo("America/New_York")).strftime("%-I:%M %p") if u else "-"
    est = "😴 descansando" if paused() else st.get("estado", "?")
    return (f"📊 Clipeadora: {est}\nClips en este turno: {st.get('clips', '?')}\nClips en 24 h: {n_hoy}\n"
            f"Ultimo clip: {ult}\nPrendida desde: {st.get('inicio', '?')}")


def send(text, chat=None, **kw):
    chat = chat or owner()
    if not (TOKEN and chat):
        return None
    try:
        return requests.post(f"{API}/sendMessage", json={"chat_id": chat, "text": text, **kw}, timeout=30).json()
    except Exception:
        return None


def send_clip(video_path, cid, clip):
    """Manda el video al dueno con botones."""
    chat = owner()
    if not (TOKEN and chat):
        return
    votes = clip.get("ai_votes") or {}
    vt = ", ".join(f"{k.replace('OR-', '')} {v}" for k, v in votes.items())
    cap = (f"🎬 {clip.get('title', '')}\n\n"
           f"IA: {clip.get('ai_score', '?')}/10" + (f" ({vt})" if vt else "") + "\n"
           f"Motivo: {clip.get('why', '')}\n"
           f"ID: {cid}\n\nResponde a este video con otro texto si quieres cambiar el titulo.")
    kb = {"inline_keyboard": [[{"text": "✅ Publicar", "callback_data": f"pub:{cid}"},
                               {"text": "🗑 Descartar", "callback_data": f"des:{cid}"}]]}
    w, h, d = 1080, 1920, 90
    try:
        pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                             "-of", "json", video_path], capture_output=True, text=True).stdout
        j = json.loads(pr)
        w, h = j["streams"][0]["width"], j["streams"][0]["height"]
        d = int(float(j["format"]["duration"]))
    except Exception:
        pass
    for _ in range(3):
        try:
            with open(video_path, "rb") as f:
                r = requests.post(f"{API}/sendVideo", timeout=120,
                                  data={"chat_id": chat, "caption": cap[:1000], "supports_streaming": "true",
                                        "width": w, "height": h, "duration": d,
                                        "reply_markup": json.dumps(kb)},
                                  files={"video": (os.path.basename(video_path), f, "video/mp4")})
            if r.ok:
                return
            time.sleep(5)
        except Exception:
            time.sleep(5)


def _review(action, cid, caption, work_lock, log):
    env = dict(os.environ)
    if caption:
        env["ISSUE_BODY"] = caption
    with work_lock:
        _git("pull", "--rebase", "-q")
        r = subprocess.run(["python", "review.py", f"{action} {cid}"], capture_output=True, text=True, env=env)
        out = (r.stdout + r.stderr).strip()[-300:]
        if r.returncode == 0:
            for _ in range(3):
                _git("add", "clips/index.json", "state")
                _git("commit", "-q", "-m", f"{action} clip {cid} (Telegram)")
                if _git("push", "-q").returncode == 0:
                    break
                _git("pull", "--rebase", "-q")
    log(f"Telegram: {action} {cid} -> {out[-120:]}")
    return r.returncode == 0, out


def _clear_buttons(msg, note):
    try:
        requests.post(f"{API}/editMessageReplyMarkup", timeout=20,
                      json={"chat_id": msg["chat"]["id"], "message_id": msg["message_id"],
                            "reply_markup": {"inline_keyboard": [[{"text": note, "callback_data": "x"}]]}})
    except Exception:
        pass


def loop(stop, work_lock, log):
    """Escucha botones y mensajes mientras corre la clipeadora."""
    if not TOKEN:
        return
    offset = None
    while not stop.is_set():
        try:
            r = requests.get(f"{API}/getUpdates", timeout=60,
                             params={"timeout": 50, "offset": offset, "allowed_updates": json.dumps(["message", "callback_query"])}).json()
        except Exception:
            time.sleep(5)
            continue
        for u in r.get("result", []):
            offset = u["update_id"] + 1
            try:
                handle(u, work_lock, log)
            except Exception as e:
                log("Telegram error:", e)


def handle(u, work_lock, log):
    own = owner()
    if "message" in u:
        m = u["message"]
        chat = m["chat"]["id"]
        text = (m.get("text") or "").strip()
        if own is None and text.startswith("/start") and m["chat"]["type"] == "private":
            _save_owner(chat, work_lock)
            send("✅ Listo, eres el dueno de la clipeadora. Te voy a mandar cada clip aqui con botones para publicar o descartar.", chat)
            return
        if chat != own:
            return
        if text == BTN_DESCANSO or text.startswith("/descansar"):
            set_pause(True, work_lock)
            log("Telegram: descanso activado")
            send("😴 Listo, la clipeadora esta descansando. No saca clips hasta que toques Despertar.", chat, reply_markup=TECLADO)
            return
        if text == BTN_DESPERTAR or text.startswith("/despertar"):
            set_pause(False, work_lock)
            log("Telegram: despertada")
            send("⏰ Despierta. Ya esta mirando el live y vuelve a sacar clips.", chat, reply_markup=TECLADO)
            return
        if text == BTN_CLIP or text.startswith("/clip"):
            if paused():
                send("😴 Esta descansando. Toca Despertar primero.", chat, reply_markup=TECLADO)
                return
            open("clip_ahora.flag", "w").write("1")
            log("Telegram: Clip ahora")
            send("✂️ Cortando los ultimos 90 s. Te llega en un par de minutos.", chat, reply_markup=TECLADO)
            return
        if text == BTN_ESTADO or text.startswith("/estado"):
            send(estado_txt(), chat, reply_markup=TECLADO)
            return
        if text == BTN_RECONECTAR or text.startswith("/reconectar"):
            kb = {"inline_keyboard": [[{"text": "Si, reconectar", "callback_data": "rec:si"},
                                       {"text": "No", "callback_data": "rec:no"}]]}
            send("🔄 La arranco en otra maquina con otra IP. Se pierden ~4 min de live. ¿Seguro?", chat, reply_markup=kb)
            return
        if text.startswith("/estado") or text.startswith("/start"):
            send("😴 La clipeadora esta descansando. Toca Despertar para que vuelva." if paused()
                 else "La clipeadora esta prendida y mirando el live. Te mando cada clip apenas sale.", chat, reply_markup=TECLADO)
            return
        rep = m.get("reply_to_message") or {}
        mm = re.search(r"ID: (\d{8}-\d{6})", rep.get("caption") or "")
        if mm and text:
            send("Publicando con tu texto...", chat)
            ok, out = _review("publicar", mm.group(1), text, work_lock, log)
            send(("✅ Publicado en TikTok. " if ok else "❌ No se pudo: ") + out[-200:], chat)
            if ok:
                _clear_buttons(rep, "✅ Publicado")
    elif "callback_query" in u:
        q = u["callback_query"]
        msg = q.get("message") or {}
        if q["from"]["id"] != own and msg.get("chat", {}).get("id") != own:
            return
        data = q.get("data") or ""
        requests.post(f"{API}/answerCallbackQuery", json={"callback_query_id": q["id"], "text": "Un momento..."}, timeout=20)
        if ":" not in data:
            return
        act, cid = data.split(":", 1)
        if act == "rec":
            if cid != "si":
                _clear_buttons(msg, "Cancelado, sigue igual")
                return
            _clear_buttons(msg, "⏳ Reconectando...")
            reconectar(log)
            return
        action = {"pub": "publicar", "des": "descartar"}.get(act)
        if not action:
            return
        _clear_buttons(msg, "⏳ Publicando..." if action == "publicar" else "⏳ Borrando...")
        ok, out = _review(action, cid, "", work_lock, log)
        if ok:
            _clear_buttons(msg, "✅ Publicado en TikTok" if action == "publicar" else "🗑 Descartado")
        else:
            kb = {"inline_keyboard": [[{"text": "✅ Publicar", "callback_data": f"pub:{cid}"},
                                       {"text": "🗑 Descartar", "callback_data": f"des:{cid}"}]]}
            requests.post(f"{API}/editMessageReplyMarkup", json={"chat_id": msg["chat"]["id"], "message_id": msg["message_id"], "reply_markup": kb}, timeout=20)
            send("❌ No se pudo: " + out[-200:])
