import os, json, time, uuid, random, asyncio, subprocess, tempfile, traceback
import requests, edge_tts
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build as yt_build
from googleapiclient.http import MediaFileUpload

E = os.getenv
GEMINI = E("GEMINI_API_KEY")
PIXABAY = E("PIXABAY_API_KEY")
TG = E("TELEGRAM_BOT_TOKEN")
CHAT = E("TELEGRAM_CHAT_ID")
NICHE = E("CHANNEL_NICHE") or "Urdu mein dilchasp maloomat aur sabaq amoz kahaniyan"
LANG = E("CHANNEL_LANGUAGE") or "Urdu"
VOICE = E("TTS_VOICE") or "ur-PK-AsadNeural"
PRIVACY = E("PRIVACY") or "public"
SCENES = 8
TOPIC = (E("TOPIC") or "").strip()
MODELS = ["gemini-flash-latest", "gemini-3.5-flash-lite", "gemini-3.6-flash"]
W, H = 1280, 720
API = f"https://api.telegram.org/bot{TG}"
STYLE = ("FontName=Noto Sans Arabic,FontSize=16,PrimaryColour=&HFFFFFF&,"
         "OutlineColour=&H000000&,BorderStyle=1,Outline=2,Alignment=2,MarginV=25")

def sh(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr[-1500:])
    return r.stdout

def dur(p):
    return float(sh(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                     "-of", "default=nw=1:nk=1", p]).strip())

def ts(t):
    h, m, s = int(t // 3600), int(t % 3600 // 60), t % 60
    return f"{h:02}:{m:02}:{s:06.3f}".replace(".", ",")

def plan(recent):
    topic_line = (f"The owner asked for this topic, make the video about it: {TOPIC}"
                  if TOPIC else "Choose a fresh topic yourself.")
    prompt = f"""You run a YouTube channel. Niche: {NICHE}. Narration language: {LANG}. Write narration ONLY in Urdu script (Arabic letters), never Roman Urdu or English letters.
Recent videos (do NOT repeat): {recent}
{topic_line}
Create ONE new original video with exactly {SCENES} scenes (60-120 seconds of narration total).
Return ONLY valid JSON:
{{"title": "catchy title in {LANG}, max 90 chars",
  "description": "2-3 short paragraphs in {LANG} plus 3 hashtags",
  "tags": ["tag1","tag2","tag3","tag4","tag5"],
  "scenes": [{{"narration": "2 short sentences in {LANG}", "search_query": "1-3 English words naming concrete things visible on screen that literally match this narration, e.g. crow bird, old street, night sky", "alt_query": "one simple common English noun like bird, sky, water, city"}}]}}
Rules: only accurate verifiable facts, no invented stories presented as real, strong hook in scene 1, short call to subscribe in the last scene."""
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9}}
    last = None
    for model in MODELS:
        for _ in range(2):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": GEMINI}, json=body, timeout=120)
                if r.status_code == 404:
                    last = f"{model}: 404 model not found"
                    break
                r.raise_for_status()
                parts = r.json()["candidates"][0]["content"]["parts"]
                t = "".join(x.get("text", "") for x in parts)
                p = json.loads(t.replace("```json", "").replace("```", "").strip())
                assert p["title"] and p["scenes"]
                return p
            except Exception as e:
                last = f"{model}: {str(e)[:200]}"
    raise RuntimeError(f"Gemini fail: {last}")

def tts(text, path):
    async def go():
        await edge_tts.Communicate(text, VOICE).save(path)
    asyncio.run(go())

def _hits(q):
    r = requests.get("https://pixabay.com/api/videos/",
                     params={"key": PIXABAY, "q": q[:100], "per_page": 20, "safesearch": "true"}, timeout=30)
    r.raise_for_status()
    return r.json().get("hits", [])

def _save(hit, out):
    for size in ("medium", "small", "large", "tiny"):
        url = (hit["videos"].get(size) or {}).get("url")
        if url:
            d = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=120)
            d.raise_for_status()
            open(out, "wb").write(d.content)
            return True
    return False

def clip(sc, out):
    qs = [q for q in (sc.get("search_query"), sc.get("alt_query")) if q]
    weak = []
    for q in qs:
        try:
            hits = _hits(q)
        except Exception:
            continue
        words = [w.lower() for w in q.split() if len(w) > 2]
        good = [h for h in hits if any(w in h.get("tags", "").lower() for w in words)]
        if good:
            try:
                if _save(random.choice(good[:5]), out):
                    return True
            except Exception:
                pass
        elif hits and not weak:
            weak = hits[:5]
    if weak:
        try:
            if _save(random.choice(weak), out):
                return True
        except Exception:
            pass
    try:
        hits = _hits("nature landscape")
        return bool(hits) and _save(random.choice(hits[:5]), out)
    except Exception:
        return False

def build(p, work):
    srt, t, n, lst = [], 0.0, 1, []
    for i, sc in enumerate(p["scenes"]):
        a = f"{work}/a{i}.mp3"
        tts(sc["narration"], a)
        speech = dur(a)
        d = speech + 0.4
        c = f"{work}/c{i}.mp4"
        got = clip(sc, c)
        inp = (["-stream_loop", "-1", "-i", c] if got
               else ["-f", "lavfi", "-i", f"color=c=0x203040:s={W}x{H}:r=30"])
        sh(["ffmpeg", "-y", *inp, "-i", a, "-t", f"{d:.2f}",
            "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps=30,format=yuv420p",
            "-af", "apad=pad_dur=0.4,aresample=44100", "-ac", "2", "-map", "0:v", "-map", "1:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-c:a", "aac", "-b:a", "128k",
            f"{work}/s{i}.mp4"])
        lst.append(f"file 's{i}.mp4'")
        w = sc["narration"].split()
        parts = [" ".join(w[k:k + 6]) for k in range(0, len(w), 6)] or [sc["narration"]]
        total = sum(len(x) for x in parts)
        cur = t
        for x in parts:
            span = speech * len(x) / total
            srt.append(f"{n}\n{ts(cur)} --> {ts(cur + span)}\n{x}\n")
            cur += span
            n += 1
        t += d
    open(f"{work}/list.txt", "w").write("\n".join(lst))
    open(f"{work}/subs.srt", "w", encoding="utf-8").write("\n".join(srt))
    sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", "joined.mp4"], cwd=work)
    sh(["ffmpeg", "-y", "-i", "joined.mp4", "-vf", f"subtitles=subs.srt:force_style='{STYLE}'",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-c:a", "copy", "final.mp4"], cwd=work)
    sh(["ffmpeg", "-y", "-ss", "1", "-i", "final.mp4", "-frames:v", "1", "-q:v", "2", "thumb.jpg"], cwd=work)
    return f"{work}/final.mp4", f"{work}/thumb.jpg"

def notify(text):
    try:
        requests.post(f"{API}/sendMessage", data={"chat_id": CHAT, "text": text}, timeout=30)
    except Exception:
        pass

def send_video(path, caption, rid):
    kb = {"inline_keyboard": [[{"text": "✅ Approve", "callback_data": f"approve:{rid}"},
                               {"text": "❌ Reject", "callback_data": f"reject:{rid}"}]]}
    with open(path, "rb") as f:
        r = requests.post(f"{API}/sendVideo",
                          data={"chat_id": CHAT, "caption": caption[:1000], "supports_streaming": "true",
                                "reply_markup": json.dumps(kb)}, files={"video": f}, timeout=600)
    r.raise_for_status()

def wait(rid, minutes=300):
    offset, end = None, time.time() + minutes * 60
    while time.time() < end:
        params = {"timeout": 30, "allowed_updates": json.dumps(["callback_query"])}
        if offset:
            params["offset"] = offset
        try:
            res = requests.get(f"{API}/getUpdates", params=params, timeout=45).json()
        except Exception:
            time.sleep(5)
            continue
        for u in res.get("result", []):
            offset = u["update_id"] + 1
            cq = u.get("callback_query")
            if not cq or str(cq["message"]["chat"]["id"]) != str(CHAT):
                continue
            action, _, r = cq["data"].partition(":")
            if r == rid:
                requests.post(f"{API}/answerCallbackQuery",
                              data={"callback_query_id": cq["id"], "text": "Theek hai!"}, timeout=30)
                return action
    return "timeout"

def yt():
    creds = Credentials(None, refresh_token=E("YT_REFRESH_TOKEN"), client_id=E("YT_CLIENT_ID"),
                        client_secret=E("YT_CLIENT_SECRET"), token_uri="https://oauth2.googleapis.com/token",
                        scopes=["https://www.googleapis.com/auth/youtube"])
    return yt_build("youtube", "v3", credentials=creds)

def recent_titles(y):
    try:
        ch = y.channels().list(part="contentDetails", mine=True).execute()
        pl = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        it = y.playlistItems().list(part="snippet", playlistId=pl, maxResults=30).execute()
        return [i["snippet"]["title"] for i in it.get("items", [])]
    except Exception:
        return []

def upload(y, video, thumb, p):
    body = {"snippet": {"title": p["title"][:100], "description": p["description"][:4900],
                        "tags": p.get("tags", [])[:15], "categoryId": "22"},
            "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False}}
    req = y.videos().insert(part="snippet,status", body=body,
                            media_body=MediaFileUpload(video, chunksize=-1, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    try:
        y.thumbnails().set(videoId=resp["id"], media_body=MediaFileUpload(thumb)).execute()
    except Exception:
        pass
    return resp["id"]

def run():
    y = yt()
    recent = recent_titles(y)
    for attempt in range(1, 4):
        notify(f"🎬 Naya video ban raha hai (koshish {attempt}/3)...")
        p = plan(recent)
        video, thumb = build(p, tempfile.mkdtemp())
        rid = uuid.uuid4().hex[:8]
        send_video(video, f"{p['title']}\n\n{p['description'][:400]}", rid)
        d = wait(rid)
        if d == "approve":
            vid = upload(y, video, thumb, p)
            notify(f"✅ Upload ho gaya: https://youtu.be/{vid}")
            return
        if d == "reject":
            recent.append(p["title"])
            notify("❌ Reject. Naya video bana raha hoon...")
            continue
        notify("⏰ Approval nahi mili, aaj upload nahi hua.")
        return
    notify("Sab koshishein reject ho gayin. Kal dobara koshish hogi.")

if __name__ == "__main__":
    try:
        run()
    except Exception:
        notify("⚠️ Error:\n" + traceback.format_exc()[-800:])
        raise
