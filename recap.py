"""Recopilacion diaria "Lo mejor de anoche".
Toma los 5 videos de TikTok de la cuenta con mas vistas de las ultimas 24 h, los une en
cuenta regresiva (5 -> 1) con un numerito en la esquina y un flash entre cada uno, y lo
manda a Telegram. El video en calidad alta queda en el Release "clips" para descargarlo.
Si TikTok no deja bajar videos, usa los clips de la clipeadora con mejor nota de IA.
"""
import json, os, subprocess, sys, time
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

USER = os.environ.get("TT_USER", "flaco_.music")
TOP = int(os.environ.get("TOP", "5"))
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
API = f"https://api.telegram.org/bot{TOKEN}"
RD = ZoneInfo("America/New_York")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
os.makedirs("recap", exist_ok=True)


def owner():
    try:
        return int(open("state/telegram_owner.txt").read().strip())
    except Exception:
        return None


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def tiktok_top():
    p = run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "-J", "--no-warnings", f"https://www.tiktok.com/@{USER}"], timeout=180)
    entries = (json.loads(p.stdout).get("entries") or []) if p.stdout.strip() else []
    now = time.time()
    vids = []
    for e in entries:
        ts = e.get("timestamp") or (int(e["id"]) >> 32)
        vids.append({"id": e["id"], "views": e.get("view_count") or 0, "ts": ts,
                     "url": e.get("url") or f"https://www.tiktok.com/@{USER}/video/{e['id']}"})
    for horas in (24, 48, 24 * 7):
        sel = [v for v in vids if now - v["ts"] <= horas * 3600]
        if len(sel) >= TOP:
            break
    sel = sorted(sel or vids, key=lambda v: -v["views"])[:TOP]
    out = []
    for v in sel:
        f = f"recap/tt_{v['id']}.mp4"
        r = run([sys.executable, "-m", "yt_dlp", "-q", "--no-warnings", "-f", "best[vcodec!=none][acodec!=none]/best", "-o", f, v["url"]], timeout=300)
        if os.path.exists(f) and os.path.getsize(f) > 100_000:
            out.append({"file": f, "views": v["views"]})
        else:
            print("no baje", v["id"], r.stderr[-200:])
    return out


def clips_top():
    data = json.load(open("clips/index.json"))
    now = time.time()
    sel = []
    for c in data:
        if c.get("status") == "descartado" or not c.get("video"):
            continue
        try:
            t = datetime.strptime(c["at"], "%Y-%m-%d %H:%M UTC").timestamp() - time.timezone * 0
        except Exception:
            continue
        if now - t <= 24 * 3600:
            sel.append(c)
    sel = sorted(sel, key=lambda c: -(c.get("ai_score") or 0))[:TOP]
    out = []
    for c in sel:
        f = f"recap/clip_{c['id']}.mp4"
        try:
            open(f, "wb").write(requests.get(c["video"], timeout=120).content)
            out.append({"file": f, "views": None})
        except Exception as e:
            print("no baje clip", c["id"], e)
    return out


def norm(src, dst, n):
    """1080x1920, 30 fps, numero arriba a la derecha y flash blanco al empezar."""
    vf = ("scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,"
          f"drawtext=fontfile={FONT}:text='#{n}':fontsize=64:fontcolor=white:borderw=5:bordercolor=black:x=w-tw-50:y=90,"
          "fade=t=in:st=0:d=0.35:color=white")
    r = run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
             "-filter_complex", f"[0:v]{vf}[v];[0:a]aresample=44100,aformat=channel_layouts=stereo[a]",
             "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
             "-c:a", "aac", "-b:a", "160k", "-shortest", dst])
    if r.returncode != 0:  # video sin audio
        r = run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                 "-vf", vf, "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                 "-c:a", "aac", "-b:a", "160k", "-shortest", dst])
    return r.returncode == 0


def main():
    chat = owner()
    vids = []
    try:
        vids = tiktok_top()
    except Exception as e:
        print("tiktok fallo:", e)
    fuente = "TikTok (mas vistas)"
    if len(vids) < 3:
        vids, fuente = clips_top(), "clipeadora (mejor nota IA)"
    if not vids:
        if chat and TOKEN:
            requests.post(f"{API}/sendMessage", json={"chat_id": chat, "text": "No pude armar la recopilacion de hoy: no encontre videos."})
        return
    vids = vids[::-1]  # cuenta regresiva: el 5 primero, el mas visto al final
    parts = []
    for i, v in enumerate(vids):
        dst = f"recap/p{i}.mp4"
        if norm(v["file"], dst, len(vids) - i):
            parts.append(dst)
    open("recap/list.txt", "w").write("".join(f"file '{os.path.basename(p)}'\n" for p in parts))
    day = datetime.now(RD).strftime("%Y%m%d")
    hq = f"recap/recap_{day}.mp4"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", "recap/list.txt", "-c", "copy",
         "-movflags", "+faststart", hq])
    dur = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", hq]).stdout.strip() or 0)
    link = ""
    r = run(["gh", "release", "upload", "clips", hq, "--clobber"])
    if r.returncode == 0:
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        link = f"https://github.com/{repo}/releases/download/clips/{os.path.basename(hq)}"
    # Telegram solo acepta 50 MB: version comprimida para verla y bajarla del chat
    tg_file = hq
    if os.path.getsize(hq) > 48_000_000:
        kbps = max(400, int(46_000 * 8 / max(dur, 1)) - 130)
        tg_file = "recap/recap_tg.mp4"
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", hq, "-vf", "scale=720:1280", "-c:v", "libx264", "-preset", "veryfast",
             "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", tg_file])
    cap = (f"🏆 Lo mejor de anoche: top {len(parts)} en cuenta regresiva ({int(dur // 60)} min {int(dur % 60)} s)\n"
           f"Fuente: {fuente}\n" + (f"\nCalidad alta para subir: {link}" if link else ""))
    if chat and TOKEN:
        for _ in range(3):
            try:
                with open(tg_file, "rb") as f:
                    rr = requests.post(f"{API}/sendVideo", timeout=600,
                                       data={"chat_id": chat, "caption": cap, "supports_streaming": "true", "width": 720, "height": 1280,
                                             "duration": int(dur)}, files={"video": ("lo_mejor_de_anoche.mp4", f, "video/mp4")})
                print("telegram:", rr.status_code, rr.text[:200])
                if rr.ok:
                    break
            except Exception as e:
                print("telegram error:", e)
            time.sleep(10)
    print(cap)


if __name__ == "__main__":
    main()
