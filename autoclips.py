"""AutoClips: publica en TikTok los videos nuevos de una carpeta de Google Drive.

Modos:
  python autoclips.py auth <code>   -> cambia el code de TikTok por tokens (una vez)
  python autoclips.py run           -> revisa Drive y publica lo nuevo
"""
import io, json, os, subprocess, sys, time, urllib.parse
import requests

API = "https://open.tiktokapis.com"
REDIRECT_URI = "https://autoclip1.netlify.app/callback/"
STATE_DIR = "state"
TOKENS_ENC = os.path.join(STATE_DIR, "tokens.enc")
POSTED = os.path.join(STATE_DIR, "posted.json")
VIDEO_EXT = (".mp4", ".mov", ".webm")
MAX_PER_RUN = int(os.environ.get("MAX_PER_RUN", "1"))
# Mientras TikTok no audite la app, solo se permite SELF_ONLY (privado).
PRIVACY = os.environ.get("PRIVACY_LEVEL", "SELF_ONLY")

CLIENT_KEY = os.environ["TIKTOK_CLIENT_KEY"]
CLIENT_SECRET = os.environ["TIKTOK_CLIENT_SECRET"]
TOKEN_KEY = os.environ["TOKEN_KEY"]


# ---------- estado cifrado ----------
def _openssl(args, data):
    return subprocess.run(
        ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-md", "sha256", "-pass", "env:TOKEN_KEY"] + args,
        input=data, capture_output=True, check=True).stdout

def save_tokens(tok):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(TOKENS_ENC, "wb") as f:
        f.write(_openssl(["-salt"], json.dumps(tok).encode()))

def load_tokens():
    with open(TOKENS_ENC, "rb") as f:
        return json.loads(_openssl(["-d"], f.read()))

def load_posted():
    if os.path.exists(POSTED):
        with open(POSTED) as f:
            return json.load(f)
    return {}

def save_posted(p):
    with open(POSTED, "w") as f:
        json.dump(p, f, indent=2, ensure_ascii=False)


# ---------- TikTok OAuth ----------
def token_request(data):
    r = requests.post(f"{API}/v2/oauth/token/", data={
        "client_key": CLIENT_KEY, "client_secret": CLIENT_SECRET, **data},
        headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
    j = r.json()
    if "access_token" not in j:
        sys.exit(f"Error de token TikTok: {j.get('error')} {j.get('error_description')}")
    j["obtained_at"] = int(time.time())
    return j

def auth(code):
    code = urllib.parse.unquote(code.strip())
    tok = token_request({"code": code, "grant_type": "authorization_code", "redirect_uri": REDIRECT_URI})
    save_tokens(tok)
    print(f"Listo. Scopes: {tok.get('scope')}. open_id guardado.")

def access_token():
    tok = load_tokens()
    if time.time() > tok["obtained_at"] + tok.get("expires_in", 86400) - 600:
        tok = token_request({"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]})
        save_tokens(tok)
    return tok["access_token"]


# ---------- Google Drive ----------
def drive():
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    raw = os.environ["GDRIVE_SA_JSON"].strip()
    info, _ = json.JSONDecoder().raw_decode(raw[raw.find("{"):])  # tolera texto extra pegado
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/drive.readonly"])
    return build("drive", "v3", credentials=creds, cache_discovery=False)

def list_videos(svc, folder):
    q = f"'{folder}' in parents and trashed=false and mimeType contains 'video/'"
    res = svc.files().list(q=q, orderBy="createdTime", pageSize=100,
                           fields="files(id,name,size,createdTime)").execute()
    return [f for f in res.get("files", []) if f["name"].lower().endswith(VIDEO_EXT)]

def download(svc, fid):
    from googleapiclient.http import MediaIoBaseDownload
    buf = io.BytesIO()
    dl = MediaIoBaseDownload(buf, svc.files().get_media(fileId=fid), chunksize=32 * 1024 * 1024)
    done = False
    while not done:
        _, done = dl.next_chunk()
    return buf.getvalue()


# ---------- TikTok Direct Post (FILE_UPLOAD) ----------
def tt(path, token, body):
    r = requests.post(f"{API}{path}", json=body, timeout=60, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"})
    j = r.json()
    if j.get("error", {}).get("code") not in (None, "ok"):
        raise RuntimeError(f"{path}: {j['error']}")
    return j.get("data", {})

def chunk_plan(size):
    MB = 1024 * 1024
    if size <= 64 * MB:
        return size, 1
    chunk = 10 * MB
    return chunk, size // chunk  # el ultimo chunk absorbe el resto (<= 2x chunk)

def publish(token, data, title):
    info = tt("/v2/post/publish/creator_info/query/", token, {})
    allowed = info.get("privacy_level_options", [])
    privacy = PRIVACY if PRIVACY in allowed or not allowed else allowed[0]
    size = len(data)
    chunk, total = chunk_plan(size)
    init = tt("/v2/post/publish/video/init/", token, {
        "post_info": {"title": title[:2200], "privacy_level": privacy,
                      "disable_duet": False, "disable_comment": False, "disable_stitch": False},
        "source_info": {"source": "FILE_UPLOAD", "video_size": size,
                        "chunk_size": chunk, "total_chunk_count": total}})
    url, pid = init["upload_url"], init["publish_id"]
    for i in range(total):
        start = i * chunk
        end = size - 1 if i == total - 1 else start + chunk - 1
        r = requests.put(url, data=data[start:end + 1], timeout=300, headers={
            "Content-Type": "video/mp4", "Content-Length": str(end - start + 1),
            "Content-Range": f"bytes {start}-{end}/{size}"})
        if r.status_code not in (200, 201, 206):
            raise RuntimeError(f"Upload chunk {i} fallo: {r.status_code} {r.text[:200]}")
    for _ in range(30):
        st = tt("/v2/post/publish/status/fetch/", token, {"publish_id": pid})
        status = st.get("status")
        if status in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"):
            return pid, status
        if status == "FAILED":
            raise RuntimeError(f"TikTok rechazo el video: {st.get('fail_reason')}")
        time.sleep(10)
    return pid, "PROCESSING"


def run():
    svc = drive()
    posted = load_posted()
    token = access_token()
    new = [f for f in list_videos(svc, os.environ["DRIVE_FOLDER_ID"]) if f["id"] not in posted]
    print(f"{len(new)} video(s) nuevo(s) en Drive.")
    for f in new[:MAX_PER_RUN]:
        title = os.path.splitext(f["name"])[0]
        print(f"Publicando: {f['name']}")
        try:
            pid, status = publish(token, download(svc, f["id"]), title)
            posted[f["id"]] = {"name": f["name"], "publish_id": pid, "status": status,
                               "at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}
            print(f"  -> {status}")
        except Exception as e:
            print(f"  -> ERROR: {e}")
        save_posted(posted)


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "auth":
        auth(sys.argv[2])
    elif len(sys.argv) >= 2 and sys.argv[1] == "run":
        run()
    else:
        sys.exit(__doc__)
