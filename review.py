"""Publica o descarta un clip de clips/index.json.
  python review.py "publicar 20261217-231500"   (titulo opcional en ISSUE_BODY)
  python review.py "descartar 20261217-231500"
"""
import json, os, subprocess, sys, time
import requests

action, _, cid = sys.argv[1].strip().partition(" ")
action, cid = action.lower(), cid.strip()
IDX = "clips/index.json"
idx = json.load(open(IDX))
clip = next((c for c in idx if c["id"] == cid), None)
if not clip:
    sys.exit(f"No encontre el clip {cid}")
if clip["status"] != "pendiente":
    print(f"El clip {cid} ya estaba {clip['status']}.")
    sys.exit(0)

if action == "publicar":
    import autoclips
    body = (os.environ.get("ISSUE_BODY") or "").strip()
    title = body if body and not body.lower().startswith("(opcional") else clip.get("title", "")
    for tag in ("#lacasadealofoke3", "#alofoke", "#clip", "#viral"):
        if tag.lower() not in title.lower().split():
            title = (title + " " + tag).strip()
    data = requests.get(clip["video"], timeout=300).content
    pid, status = autoclips.publish(autoclips.access_token(), data, title)
    clip.update(status="publicado", publish_id=pid, tiktok_status=status,
                published_at=time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), title=title)
    posted = autoclips.load_posted()
    posted[f"clip-{cid}"] = {"name": f"clip {cid}", "publish_id": pid, "status": status, "at": clip["published_at"]}
    autoclips.save_posted(posted)
    print(f"Publicado en TikTok: {status}")
elif action == "descartar":
    clip["status"] = "descartado"
    for f in (f"clip_{cid}.mp4", f"clip_{cid}.jpg"):
        subprocess.run(["gh", "release", "delete-asset", "clips", f, "-y"])
    print("Descartado y borrado.")
else:
    sys.exit("Accion no valida (usa publicar o descartar)")

json.dump(idx, open(IDX, "w"), indent=1, ensure_ascii=False)
