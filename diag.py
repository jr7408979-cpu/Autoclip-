import os, sys, time, requests
key = os.environ.get("GEMINI_API_KEY", "")
print("GEMINI key presente:", bool(key))
for m in ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-flash-latest"):
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent", params={"key": key},
                      json={"contents": [{"parts": [{"text": "di hola"}]}]}, timeout=60)
    print(m, r.status_code, r.text[:300].replace(key, "***"))
try:
    from chat_downloader import ChatDownloader
    n = 0; t = time.time()
    for msg in ChatDownloader(cookies="cookies.txt" if os.path.exists("cookies.txt") else None).get_chat("https://www.youtube.com/@Alofokeradioshow/live", timeout=40):
        n += 1
        if n >= 5: break
    print("chat mensajes:", n)
except Exception as e:
    print("chat error:", type(e).__name__, str(e)[:300])
