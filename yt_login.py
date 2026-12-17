"""Inicia sesion en YouTube con la cuenta secundaria (YT_EMAIL / YT_PASSWORD)
y guarda cookies.txt (formato Netscape) para yt-dlp. No imprime datos sensibles."""
import os, sys, time
from playwright.sync_api import sync_playwright

email, pw = os.environ.get("YT_EMAIL"), os.environ.get("YT_PASSWORD")
if not email or not pw:
    sys.exit("Faltan YT_EMAIL / YT_PASSWORD")

with sync_playwright() as p:
    b = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
    ctx = b.new_context(locale="es-ES", viewport={"width": 1280, "height": 800},
                        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
    pg = ctx.new_page()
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
    try:
        pg.wait_for_url("**youtube.com/**", timeout=45000)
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
    b.close()
