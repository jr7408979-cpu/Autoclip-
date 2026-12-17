"""Inicia sesion en YouTube con la cuenta secundaria (YT_EMAIL / YT_PASSWORD)
y guarda cookies.txt (formato Netscape) para yt-dlp. No imprime datos sensibles."""
import os, sys, time
from patchright.sync_api import sync_playwright

email, pw = os.environ.get("YT_EMAIL"), os.environ.get("YT_PASSWORD")
if not email or not pw:
    sys.exit("Faltan YT_EMAIL / YT_PASSWORD")

with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context("chrome-profile", channel="chrome", headless=False,
                                               no_viewport=True, locale="es-ES")
    b = ctx
    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
    pg.goto("https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F")
    try:
        pg.locator("#identifierId").wait_for(state="visible", timeout=30000)
    except Exception:
        print("Google no mostro el correo. Pagina:", pg.title(), pg.url.split("?")[0])
        print(pg.inner_text("body")[:500])
        sys.exit(1)
    pg.locator("#identifierId").click(); pg.locator("#identifierId").type(email, delay=60)
    pg.keyboard.press("Enter")
    try:
        pg.locator("input[name=Passwd]").wait_for(state="visible", timeout=25000)
    except Exception:
        print("Google no mostro la contrasena. Pagina:", pg.title(), pg.url.split("?")[0])
        print(pg.inner_text("body")[:400].replace(email, "<correo>"))
        sys.exit(1)
    time.sleep(1)
    pg.locator("input[name=Passwd]").click(); pg.locator("input[name=Passwd]").type(pw, delay=60)
    pg.keyboard.press("Enter")
    time.sleep(6)
    if "challenge" in pg.url:
        body = pg.inner_text("body")
        print("APROBAR EN EL TELEFONO:", body[:300].replace(email, "<correo>").replace("\n", " | "), flush=True)
        import re, subprocess
        nums = [l.strip() for l in body.splitlines() if re.fullmatch(r"\d{1,3}", l.strip())]
        desc = ("Numero: " + nums[0]) if nums else ("Aprobar: " + body.replace(email, "").replace("\n", " ")[:120])
        subprocess.run(["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/statuses/{os.environ['GITHUB_SHA']}",
                        "-f", "state=pending", "-f", "context=yt-login", "-f", f"description={desc[:139]}"])
    try:
        pg.wait_for_url("**youtube.com/**", timeout=300000)
    except Exception:
        print("Login no termino. Pagina:", pg.title(), pg.url.split("?")[0])
        print(pg.inner_text("body")[:400].replace(email, "<correo>"))
        sys.exit(1)
    pg.goto("https://www.youtube.com/")
    time.sleep(3)
    lines = ["# Netscape HTTP Cookie File"]
    for c in ctx.cookies():
        d = c["domain"]
        lines.append("\t".join([d, "TRUE" if d.startswith(".") else "FALSE", c["path"],
                                "TRUE" if c["secure"] else "FALSE", str(int(c.get("expires", 0)) if c.get("expires", -1) > 0 else 0),
                                c["name"], c["value"]]))
    with open("cookies.txt", "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Sesion de YouTube lista ({len(lines) - 1} cookies).")
    import subprocess
    os.makedirs("state", exist_ok=True)
    subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-md", "sha256", "-salt", "-pass", "env:TOKEN_KEY",
                    "-in", "cookies.txt", "-out", "state/yt_cookies.enc"], check=True)
    subprocess.run("git add state/yt_cookies.enc && git commit -qm 'Sesion de YouTube' && git push -q", shell=True)
    b.close()
