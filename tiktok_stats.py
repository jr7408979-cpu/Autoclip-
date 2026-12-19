"""Metricas de TikTok en vivo para Telegram.
Cada 5 minutos lee las vistas, likes y seguidores de la cuenta publica y actualiza
un mensaje fijado en el chat del bot. Es independiente de la clipeadora (no la toca).
"""
import json, os, re, subprocess, sys, time
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

USER = os.environ.get("TT_USER", "flaco_.music")
EVERY = int(os.environ.get("EVERY_SEC", "120"))
RUN_FOR = int(os.environ.get("RUN_FOR_SEC", str(5 * 3600 + 45 * 60)))
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
API = f"https://api.telegram.org/bot{TOKEN}"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
RD = ZoneInfo("America/New_York")  # hora del dueno


def owner():
    try:
        return int(open("state/telegram_owner.txt").read().strip())
    except Exception:
        return None


def tg(method, **kw):
    try:
        return requests.post(f"{API}/{method}", json=kw, timeout=30).json()
    except Exception as e:
        return {"ok": False, "description": str(e)}


def profile():
    r = requests.get(f"https://www.tiktok.com/@{USER}",
                     headers={"User-Agent": UA, "Accept-Language": "es-ES,es;q=0.9"}, timeout=30)
    m = re.search(r'id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', r.text, re.S)
    st = json.loads(m.group(1))["__DEFAULT_SCOPE__"]["webapp.user-detail"]["userInfo"]["stats"]
    return {"seguidores": int(st["followerCount"]), "likes": int(st["heartCount"]),
            "videos": int(st["videoCount"])}


def videos():
    p = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "-J", "--no-warnings",
                        f"https://www.tiktok.com/@{USER}"], capture_output=True, text=True, timeout=180)
    d = json.loads(p.stdout)
    out = []
    for e in d.get("entries") or []:
        out.append({"id": e["id"], "vistas": e.get("view_count") or 0, "likes": e.get("like_count") or 0,
                    "coment": e.get("comment_count") or 0, "guardados": e.get("save_count") or 0,
                    "titulo": re.sub(r"\s*#\S+", "", (e.get("description") or e.get("title") or "")).replace("🎬", "").strip()})
    return out


def snap():
    s = {}
    try:
        s.update(profile())
    except Exception as e:
        print("perfil fallo:", e)
    try:
        v = videos()
        s["lista"] = v
        s["vistas"] = sum(x["vistas"] for x in v)
        s.setdefault("videos", len(v))
    except Exception as e:
        print("videos fallo:", e)
    return s


def d(a, b, k):
    if k not in a or not b or k not in b:
        return ""
    x = a[k] - b[k]
    return f" ({'+' if x >= 0 else ''}{x:,})" if x else ""


HIST = []  # listas de videos de los ultimos ~30 min


def texto(s, prev, start):
    now = datetime.now(RD).strftime("%-I:%M %p")
    L = [f"📊 TikTok @{USER} en vivo", f"Actualizado {now} (cada {EVERY // 60} min)", ""]
    if "vistas" in s:
        L.append(f"👁 Vistas: {s['vistas']:,}{d(s, prev, 'vistas')}")
    if "likes" in s:
        L.append(f"❤️ Likes: {s['likes']:,}{d(s, prev, 'likes')}")
    if "seguidores" in s:
        L.append(f"👥 Seguidores: {s['seguidores']:,}{d(s, prev, 'seguidores')}")
    if "videos" in s:
        L.append(f"🎬 Videos: {s['videos']}")
    if start and "vistas" in s and "vistas" in start:
        L.append(f"\nDesde {start['_hora']}: +{s['vistas'] - start['vistas']:,} vistas"
                 + (f", +{s['seguidores'] - start['seguidores']} seguidores" if 'seguidores' in s and 'seguidores' in start else ""))
    lst = s.get("lista") or []
    if lst:
        pv = {x["id"]: x["vistas"] for x in (prev or {}).get("lista") or []}
        L.append("\n🔥 Top videos:")
        for x in sorted(lst, key=lambda x: -x["vistas"])[:5]:
            g = x["vistas"] - pv.get(x["id"], x["vistas"])
            L.append(f"• {x['vistas']:,} 👁 {x['likes']} ❤️{f' (+{g})' if g > 0 else ''} {x['titulo'][:38]}")
        HIST.append({x["id"]: x["vistas"] for x in lst})
        del HIST[:-max(2, 1800 // max(EVERY, 1))]
        old = HIST[0]
        crece = max(lst, key=lambda x: x["vistas"] - old.get(x["id"], x["vistas"]))
        g = crece["vistas"] - old.get(crece["id"], crece["vistas"])
        if g > 0:
            L.append(f"\n🚀 El que mas crece (+{g:,} en ~30 min): {crece['titulo'][:45]}")
        L.append("\n🆕 Ultimos:")
        for x in lst[:3]:
            L.append(f"• {x['vistas']:,} 👁 {x['likes']} ❤️ {x['titulo'][:38]}")
    if not s:
        L.append("TikTok no respondio esta vez, reintento en un momento.")
    return "\n".join(L)


def main():
    chat = owner()
    if not (TOKEN and chat):
        print("Falta token o dueno del bot"); return
    end = time.time() + RUN_FOR
    start = snap()
    start["_hora"] = datetime.now(RD).strftime("%-I:%M %p")
    r = tg("sendMessage", chat_id=chat, text=texto(start, None, None), disable_notification=True)
    if not r.get("ok"):
        print("Telegram:", r); return
    mid = r["result"]["message_id"]
    tg("unpinAllChatMessages", chat_id=chat)
    tg("pinChatMessage", chat_id=chat, message_id=mid, disable_notification=True)
    prev = start
    while time.time() + EVERY < end:
        time.sleep(EVERY)
        s = snap()
        r = tg("editMessageText", chat_id=chat, message_id=mid, text=texto(s, prev, start))
        if not r.get("ok") and "not modified" not in r.get("description", ""):
            print("Telegram:", r)
        print(datetime.now(RD).isoformat(), {k: v for k, v in s.items() if k != "lista"}, flush=True)
        if s.get("lista"):
            prev = s


if __name__ == "__main__":
    main()
