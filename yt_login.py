"""Sesion de YouTube con la cuenta secundaria usando un Chrome real con perfil guardado.
- Si el perfil guardado sigue con sesion, solo exporta cookies frescas.
- Si no, inicia sesion (Google puede pedir aprobar un numero en la app de Gmail;
  el numero se publica como estado del commit "yt-login").
Al final exporta cookies.txt (Netscape) y cierra Chrome para que el perfil quede guardado."""
import os, re, subprocess, sys, time
from patchright.sync_api import sync_playwright

email, pw = os.environ.get("YT_EMAIL"), os.environ.get("YT_PASSWORD")


def status(desc, state="pending"):
    if os.environ.get("GITHUB_SHA"):
        subprocess.run(["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/statuses/{os.environ['GITHUB_SHA']}",
                        "-f", f"state={state}", "-f", "context=yt-login", "-f", f"description={desc[:139]}"],
                       capture_output=True)


def signed_in(ctx):
    return any(c["name"] in ("SAPISID", "__Secure-3PAPISID") and "youtube.com" in c["domain"] for c in ctx.cookies())


def login(pg):
    if not email or not pw:
        sys.exit("Faltan YT_EMAIL / YT_PASSWORD")
    pg.goto("https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F")
    try:
        pg.locator("#identifierId").wait_for(state="visible", timeout=30000)
    except Exception:
        print("Google no mostro el correo:", pg.title(), pg.url.split("?")[0]); sys.exit(1)
    pg.locator("#identifierId").click(); pg.locator("#identifierId").type(email, delay=60)
    pg.keyboard.press("Enter")
    try:
        pg.locator("input[name=Passwd]").wait_for(state="visible", timeout=25000)
    except Exception:
        print("Google no mostro la contrasena:", pg.title(), pg.url.split("?")[0]); sys.exit(1)
    time.sleep(1)
    pg.locator("input[name=Passwd]").click(); pg.locator("input[name=Passwd]").type(pw, delay=60)
    pg.keyboard.press("Enter")
    time.sleep(6)
    if "challenge" in pg.url:
        body = pg.inner_text("body")
        nums = [l.strip() for l in body.splitlines() if re.fullmatch(r"\d{1,3}", l.strip())]
        desc = ("Numero: " + nums[0]) if nums else ("Aprobar: " + body.replace(email, "").replace("\n", " ")[:120])
        print("APROBAR EN EL TELEFONO:", desc, flush=True)
        status(desc)
    pg.wait_for_url("**youtube.com/**", timeout=300000)


with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context("chrome-profile", channel="chrome", headless=False,
                                               no_viewport=True, locale="es-ES")
    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
    pg.goto("https://www.youtube.com/")
    time.sleep(4)
    if signed_in(ctx):
        print("Perfil guardado con sesion activa.")
    else:
        print("Sin sesion, iniciando...")
        try:
            login(pg)
        except Exception as e:
            print("Login no termino:", pg.title(), pg.url.split("?")[0], str(e)[:120]); status("Login fallo", "failure"); sys.exit(1)
    status("Sesion OK", "success")
    pg.goto("https://www.youtube.com/robots.txt")
    time.sleep(2)
    lines = ["# Netscape HTTP Cookie File"]
    for c in ctx.cookies():
        d = c["domain"]
        exp = int(c["expires"]) if c.get("expires", -1) and c.get("expires", -1) > 0 else 0
        lines.append("\t".join([d, "TRUE" if d.startswith(".") else "FALSE", c["path"],
                                "TRUE" if c["secure"] else "FALSE", str(exp), c["name"], c["value"]]))
    open("cookies.txt", "w").write("\n".join(lines) + "\n")
    print(f"Cookies frescas: {len(lines) - 1}")
    ctx.close()
