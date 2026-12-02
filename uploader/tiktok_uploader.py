#!/usr/bin/env python3
"""Wissens Storys Uploader: lädt ein Video über die offizielle TikTok Content Posting API hoch.

Nur Python-Standardbibliothek, keine Installation nötig.

  python tiktok_uploader.py setup                 # einmalig: Client Key + Secret speichern
  python tiktok_uploader.py login                 # einmalig: bei TikTok anmelden und erlauben
  python tiktok_uploader.py post VIDEO.mp4 TEXT.txt [--privacy SELF_ONLY]
  python tiktok_uploader.py status PUBLISH_ID

Zugangsdaten liegen nur auf diesem PC in ~/.wissens-storys/config.json.
"""
import json, os, secrets, sys, time, urllib.parse, urllib.request, webbrowser, getpass
from pathlib import Path

API = "https://open.tiktokapis.com"
AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
REDIRECT = "https://maxik-hub-arch.github.io/wissens-storys/callback.html"
SCOPES = "user.info.basic,video.publish,video.upload"
CFG = Path.home() / ".wissens-storys" / "config.json"


def load():
    return json.loads(CFG.read_text(encoding="utf-8")) if CFG.exists() else {}


def save(cfg):
    CFG.parent.mkdir(parents=True, exist_ok=True)
    CFG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    try:
        os.chmod(CFG, 0o600)
    except OSError:
        pass


def http(method, url, data=None, headers=None, form=False):
    headers = dict(headers or {})
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif isinstance(data, (bytes, bytearray)):
            body = bytes(data)
        else:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json; charset=UTF-8"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raw = e.read()
    try:
        return json.loads(raw or b"{}")
    except ValueError:
        return {"raw": raw.decode(errors="replace")}


def token(cfg):
    """liefert ein gültiges Access-Token, erneuert es bei Bedarf"""
    if cfg.get("access_token") and cfg.get("expires_at", 0) > time.time() + 60:
        return cfg["access_token"]
    if not cfg.get("refresh_token"):
        sys.exit("Noch nicht angemeldet. Bitte zuerst: python tiktok_uploader.py login")
    r = http("POST", f"{API}/v2/oauth/token/", {
        "client_key": cfg["client_key"], "client_secret": cfg["client_secret"],
        "grant_type": "refresh_token", "refresh_token": cfg["refresh_token"]}, form=True)
    store_token(cfg, r)
    return cfg["access_token"]


def store_token(cfg, r):
    if "access_token" not in r:
        sys.exit(f"Token-Fehler: {r}")
    cfg["access_token"] = r["access_token"]
    cfg["refresh_token"] = r.get("refresh_token", cfg.get("refresh_token"))
    cfg["expires_at"] = time.time() + int(r.get("expires_in", 86400))
    cfg["open_id"] = r.get("open_id", cfg.get("open_id"))
    save(cfg)


def cmd_setup(key=None):
    """Client Key als Argument oder Eingabe. Secret aus ~/.wissens-storys/secret.txt
    (wird danach gelöscht) oder verdeckte Eingabe."""
    cfg = load()
    cfg["client_key"] = (key or input("Client Key: ")).strip()
    sf = CFG.parent / "secret.txt"
    if sf.exists():
        cfg["client_secret"] = sf.read_text(encoding="utf-8-sig").strip()
        sf.unlink()
    else:
        cfg["client_secret"] = getpass.getpass("Client Secret (wird nicht angezeigt): ").strip()
    if not cfg["client_secret"]:
        sys.exit("Kein Client Secret gefunden.")
    save(cfg)
    print(f"Gespeichert in {CFG}")


def auth_url(cfg):
    return AUTH_URL + "?" + urllib.parse.urlencode({
        "client_key": cfg["client_key"], "scope": SCOPES, "response_type": "code",
        "redirect_uri": REDIRECT, "state": secrets.token_urlsafe(16)})


def cmd_login(code=None):
    """ohne Code: Anmeldeadresse ausgeben; mit Code (oder ganzer Rückleitungsadresse): Token holen"""
    cfg = load()
    if not cfg.get("client_key"):
        sys.exit("Bitte zuerst: python tiktok_uploader.py setup")
    if not code:
        url = auth_url(cfg)
        print("Diese Adresse öffnen und bei TikTok auf „Erlauben“ klicken:")
        print(url)
        if sys.stdin.isatty():
            webbrowser.open(url)
            code = input("Danach den Code von der Bestätigungsseite hier einfügen: ").strip()
        else:
            return
    if "code=" in code:  # ganze Adresse eingefügt
        q = urllib.parse.parse_qs(urllib.parse.urlparse(code).query)
        code = q["code"][0]
    r = http("POST", f"{API}/v2/oauth/token/", {
        "client_key": cfg["client_key"], "client_secret": cfg["client_secret"],
        "code": urllib.parse.unquote(code), "grant_type": "authorization_code",
        "redirect_uri": REDIRECT}, form=True)
    store_token(cfg, r)
    info = http("GET", f"{API}/v2/user/info/?fields=open_id,display_name",
                headers={"Authorization": f"Bearer {cfg['access_token']}"})
    name = info.get("data", {}).get("user", {}).get("display_name", "?")
    print(f"Angemeldet als: {name}")


def cmd_post(video, textfile, privacy=None):
    cfg = load()
    tok = token(cfg)
    auth = {"Authorization": f"Bearer {tok}"}
    caption = Path(textfile).read_text(encoding="utf-8").strip() if textfile else ""
    caption = " ".join(caption.split())[:2200]
    ci = http("POST", f"{API}/v2/post/publish/creator_info/query/", {}, auth)
    if ci.get("error", {}).get("code") not in ("ok", None):
        sys.exit(f"creator_info Fehler: {ci}")
    d = ci.get("data", {})
    options = d.get("privacy_level_options", [])
    level = privacy or ("PUBLIC_TO_EVERYONE" if "PUBLIC_TO_EVERYONE" in options else "SELF_ONLY")
    if options and level not in options:
        level = "SELF_ONLY" if "SELF_ONLY" in options else options[0]
    size = os.path.getsize(video)
    chunk = size if size <= 64 * 1024 * 1024 else 10 * 1024 * 1024
    count = max(1, size // chunk)
    init = http("POST", f"{API}/v2/post/publish/video/init/", {
        "post_info": {"title": caption, "privacy_level": level,
                      "disable_duet": False, "disable_comment": False, "disable_stitch": False,
                      "is_aigc": True},
        "source_info": {"source": "FILE_UPLOAD", "video_size": size,
                        "chunk_size": chunk, "total_chunk_count": count}}, auth)
    if init.get("error", {}).get("code") != "ok":
        sys.exit(f"init Fehler: {init}")
    pid, up = init["data"]["publish_id"], init["data"]["upload_url"]
    with open(video, "rb") as f:
        for i in range(count):
            start = i * chunk
            n = size - start if i == count - 1 else chunk
            f.seek(start)
            part = f.read(n)
            r = http("PUT", up, part, {"Content-Type": "video/mp4",
                                       "Content-Range": f"bytes {start}-{start + n - 1}/{size}"})
            print(f"Teil {i + 1}/{count} hochgeladen")
    print(f"Hochgeladen (Sichtbarkeit {level}), publish_id {pid}")
    for _ in range(30):
        time.sleep(5)
        s = http("POST", f"{API}/v2/post/publish/status/fetch/", {"publish_id": pid}, auth)
        st = s.get("data", {}).get("status")
        print("Status:", st)
        if st in ("PUBLISH_COMPLETE", "FAILED"):
            if st == "FAILED":
                print(s)
            break


def main():
    a = sys.argv[1:]
    if not a:
        sys.exit(__doc__)
    if a[0] == "setup":
        cmd_setup(a[1] if len(a) > 1 else None)
    elif a[0] == "login":
        cmd_login(a[1] if len(a) > 1 else None)
    elif a[0] == "post":
        priv = a[a.index("--privacy") + 1] if "--privacy" in a else None
        rest = [x for x in a[1:] if x != "--privacy" and x != priv]
        cmd_post(rest[0], rest[1] if len(rest) > 1 else None, priv)
    elif a[0] == "status":
        cfg = load()
        print(http("POST", f"{API}/v2/post/publish/status/fetch/", {"publish_id": a[1]},
                   {"Authorization": f"Bearer {token(cfg)}"}))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
