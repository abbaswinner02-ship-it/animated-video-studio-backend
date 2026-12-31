"""Self-hosted provider gateway for Animated Video Studio.

Secrets are read only from server environment variables. This service is not
exposed to the browser; protect it with STUDIO_API_TOKEN and HTTPS.
"""
from __future__ import annotations
import json, os, re, sqlite3, time, uuid, secrets, subprocess
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import FastAPI, BackgroundTasks, Depends, Header, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

ROOT = Path(os.getenv("STUDIO_DATA_DIR", "./studio_data")).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
DB = ROOT / "jobs.sqlite3"
MAGIC = "https://api.magichour.ai/v1"
ELEVEN = "https://api.elevenlabs.io/v1"
J2V = "https://api.json2video.com/v2"
HTTP_TIMEOUT = httpx.Timeout(90.0, connect=20.0)
app = FastAPI(title="Animated Video Studio Provider Gateway", version="1.0.0")


def db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con

with db() as con:
    con.execute("CREATE TABLE IF NOT EXISTS usage (id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT UNIQUE, seconds REAL NOT NULL, created REAL NOT NULL)")
    con.execute("""CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY, status TEXT NOT NULL, stage TEXT NOT NULL,
        detail TEXT, payload TEXT, created REAL NOT NULL, updated REAL NOT NULL
    )""")


def update_job(job_id: str, status: str, stage: str, detail: str = "", payload: dict | None = None):
    with db() as con:
        con.execute("UPDATE jobs SET status=?, stage=?, detail=?, payload=COALESCE(?,payload), updated=? WHERE id=?",
                    (status, stage, detail, json.dumps(payload) if payload is not None else None, time.time(), job_id))


def new_job(payload: dict) -> str:
    job_id = uuid.uuid4().hex
    now = time.time()
    with db() as con:
        con.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?)",
                    (job_id, "queued", "queued", "Waiting to start", json.dumps(payload), now, now))
    return job_id


def auth(authorization: str | None = Header(default=None)):
    expected = os.getenv("STUDIO_API_TOKEN")
    if not expected:
        raise HTTPException(503, "STUDIO_API_TOKEN is not configured on the server")
    if not authorization or not secrets.compare_digest(authorization, f"Bearer {expected}"):
        raise HTTPException(401, "Invalid studio token")


def secret(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise HTTPException(503, f"Provider is not configured: {name}")
    return value


def safe_error(resp: httpx.Response, provider: str):
    # Do not echo request headers or credential-bearing URLs into logs/responses.
    try:
        body = resp.json()
        msg = body.get("message") or body.get("detail") or body.get("error") or body.get("code")
    except Exception:
        msg = resp.text[:500]
    msg = str(msg)[:500]
    for env_name in ("MAGIC_HOUR_API_KEY", "ELEVENLABS_API_KEY", "JSON2VIDEO_API_KEY", "STUDIO_API_TOKEN"):
        value = os.getenv(env_name)
        if value: msg = msg.replace(value, "[REDACTED]")
    raise HTTPException(resp.status_code if resp.status_code < 500 else 502,
                        f"{provider} API returned HTTP {resp.status_code}: {msg}")


def request_json(method: str, url: str, provider: str, **kwargs) -> dict:
    # Retry only idempotent reads. Never automatically retry generation/render POSTs,
    # because a timed-out POST may already have created a billable job.
    attempts = 3 if method.upper() == "GET" else 1
    last_error = None
    for attempt in range(attempts):
        try:
            with httpx.Client(timeout=HTTP_TIMEOUT, follow_redirects=True) as client:
                r = client.request(method, url, **kwargs)
            if method.upper() == "GET" and (r.status_code == 429 or r.status_code >= 500) and attempt < attempts-1:
                time.sleep(1.5 ** attempt); continue
            if not r.is_success: safe_error(r, provider)
            try: return r.json()
            except ValueError: raise HTTPException(502, f"{provider} returned non-JSON data")
        except httpx.HTTPError as e:
            last_error=e
            if attempt < attempts-1: time.sleep(1.5 ** attempt); continue
    raise HTTPException(502, f"{provider} network error after safe retries: {type(last_error).__name__ if last_error else 'unknown'}")


def download_url(url: str, target: Path):
    if not url.startswith("https://"):
        raise HTTPException(502, "Provider returned a non-HTTPS media URL")
    last_error=None
    for attempt in range(3):
        try:
            with httpx.stream("GET", url, timeout=HTTP_TIMEOUT, follow_redirects=True) as r:
                r.raise_for_status()
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("wb") as f:
                    for chunk in r.iter_bytes(): f.write(chunk)
            if target.exists() and target.stat().st_size > 0: return
            raise RuntimeError("empty media download")
        except (httpx.HTTPError, RuntimeError) as e:
            last_error=e; target.unlink(missing_ok=True)
            if attempt < 2: time.sleep(1.5 ** attempt)
    raise HTTPException(502, f"Media download failed after safe retries: {type(last_error).__name__ if last_error else 'unknown'}")


def magic_headers():
    return {"Authorization": f"Bearer {secret('MAGIC_HOUR_API_KEY')}", "Content-Type": "application/json"}


def eleven_headers():
    return {"xi-api-key": secret("ELEVENLABS_API_KEY")}


def j2v_headers():
    return {"x-api-key": secret("JSON2VIDEO_API_KEY"), "Content-Type": "application/json"}


class SceneRequest(BaseModel):
    scene_id: str = Field(min_length=1, max_length=80)
    prompt: str = Field(min_length=10, max_length=4000)
    duration_seconds: int = Field(default=5, ge=1, le=10)
    negative_prompt: str | None = Field(default=None, max_length=1000)

class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=10000)
    voice_id: str | None = None
    model_id: str = "eleven_multilingual_v2"
    language_code: str | None = None

class RenderRequest(BaseModel):
    scene_files: list[str] = Field(min_length=1)
    scene_durations: list[float] = Field(min_length=1)
    narration_file: str
    captions_srt_file: str
    music_file: str | None = None
    title: str = "Animated Video Studio"

class ProductionRequest(BaseModel):
    narration_text: str = Field(min_length=1, max_length=10000)
    research_sources: list[dict] = Field(default_factory=list)
    storyboard: dict = Field(default_factory=dict)
    visual_bible: dict = Field(default_factory=dict)
    voice_id: str | None = None
    model_id: str = "eleven_multilingual_v2"
    language_code: str | None = None
    scenes: list[SceneRequest] = Field(min_length=1, max_length=12)
    music_file: str | None = None
    title: str = "Animated Video Studio"


def magic_create(scene: SceneRequest) -> str:
    body = {
        "end_seconds": scene.duration_seconds,
        "style": {"prompt": scene.prompt},
        "aspect_ratio": "9:16",
        "audio": False,
        "model": "ltx-2.5",
        "name": f"AVS-{scene.scene_id[:50]}",
        "resolution": "480p",
    }
    if scene.negative_prompt:
        body["style"]["prompt"] += "\nAvoid: " + scene.negative_prompt
    data = request_json("POST", f"{MAGIC}/text-to-video", "Magic Hour", headers=magic_headers(), json=body)
    project_id = data.get("id") or data.get("project_id")
    if not project_id:
        raise HTTPException(502, "Magic Hour response did not include a project ID")
    return str(project_id)


def magic_status(project_id: str) -> dict:
    return request_json("GET", f"{MAGIC}/video-projects/{quote(project_id, safe='')}", "Magic Hour", headers=magic_headers())


def extract_magic_download(data: dict) -> str | None:
    def walk(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k.lower() in {"url", "download_url", "downloadurl"} and isinstance(v, str) and v.startswith("https://"):
                    if any(x in v.lower() for x in (".mp4", "download", "video")):
                        return v
                got = walk(v)
                if got: return got
        elif isinstance(obj, list):
            for v in obj:
                got = walk(v)
                if got: return got
        return None
    return walk(data.get("downloads") or data)


def wait_magic(project_id: str, timeout_s: int = 900) -> Path:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        data = magic_status(project_id)
        status = str(data.get("status", "")).lower()
        if status in {"error", "canceled"}:
            err = data.get("error") or data.get("message") or "Generation failed"
            raise RuntimeError(f"Magic Hour job {project_id} {status}: {str(err)[:400]}")
        if status == "complete":
            url = extract_magic_download(data)
            if not url:
                raise RuntimeError(f"Magic Hour job {project_id} completed but no download URL was returned")
            out = ROOT / "assets" / f"magic_{project_id}.mp4"
            download_url(url, out)
            return out
        time.sleep(4 if status in {"queued", "rendering"} else 6)
    raise TimeoutError(f"Magic Hour job {project_id} still pending after {timeout_s}s; keep the ID and poll again")


def eleven_tts(text: str, voice_id: str | None, model_id: str, language_code: str | None) -> Path:
    voice = voice_id or os.getenv("ELEVENLABS_VOICE_ID", "").strip()
    if not voice:
        raise HTTPException(503, "Set ELEVENLABS_VOICE_ID or provide a voice_id")
    params = {"output_format": "mp3_44100_128"}
    body: dict[str, Any] = {"text": text, "model_id": model_id}
    if language_code:
        body["language_code"] = language_code
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            r = client.post(f"{ELEVEN}/text-to-speech/{quote(voice, safe='')}", params=params,
                            headers={**eleven_headers(), "Content-Type": "application/json"}, json=body)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"ElevenLabs TTS network error: {type(e).__name__}")
    if not r.is_success: safe_error(r, "ElevenLabs TTS")
    out = ROOT / "assets" / f"narration_{uuid.uuid4().hex}.mp3"
    out.parent.mkdir(parents=True, exist_ok=True); out.write_bytes(r.content)
    if len(r.content) < 100: raise HTTPException(502, "ElevenLabs returned an unexpectedly small audio file")
    return out


def eleven_transcribe(audio_path: Path) -> dict:
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            with audio_path.open("rb") as f:
                r = client.post(f"{ELEVEN}/speech-to-text", headers=eleven_headers(),
                    data={"model_id": "scribe_v2", "timestamps_granularity": "word", "tag_audio_events": "false"},
                    files={"file": (audio_path.name, f, "audio/mpeg")})
    except httpx.HTTPError as e:
        raise HTTPException(502, f"ElevenLabs transcription network error: {type(e).__name__}")
    if not r.is_success: safe_error(r, "ElevenLabs Scribe")
    data = r.json()
    words = data.get("words") or []
    if not words or not any(w.get("type") == "word" and isinstance(w.get("start"), (int,float)) for w in words):
        raise HTTPException(502, "Scribe returned no usable word-level timestamps")
    return data


def timestamp(sec: float, vtt=False) -> str:
    ms = max(0, round(float(sec) * 1000)); h, rem = divmod(ms, 3600000); m, rem = divmod(rem, 60000); s, milli = divmod(rem, 1000)
    sep = "." if vtt else ","
    return f"{h:02}:{m:02}:{s:02}{sep}{milli:03}"


def captions_from_words(words: list[dict], max_words: int = 5) -> tuple[str,str]:
    units = [w for w in words if w.get("type") == "word" and isinstance(w.get("start"), (int,float)) and isinstance(w.get("end"), (int,float))]
    groups=[]
    for i in range(0, len(units), max_words): groups.append(units[i:i+max_words])
    srt=[]; vtt=[]
    for idx, group in enumerate(groups, 1):
        text=" ".join(str(w.get("text", "")).strip() for w in group if str(w.get("text", "")).strip()).strip()
        if not text: continue
        start=min(float(w["start"]) for w in group); end=max(float(w["end"]) for w in group)
        srt.append(f"{idx}\n{timestamp(start)} --> {timestamp(end)}\n{text}\n")
        vtt.append(f"{timestamp(start, True)} --> {timestamp(end, True)}\n{text}\n")
    return "\n".join(srt), "WEBVTT\n\n" + "\n".join(vtt)


def ensure_studio_file(path_value: str) -> Path:
    path=Path(path_value).resolve()
    try: path.relative_to(ROOT)
    except ValueError: raise HTTPException(403, "Media files must be stored inside STUDIO_DATA_DIR")
    if not path.is_file(): raise HTTPException(422, f"Media file not found: {path.name}")
    return path


def j2v_upload(path: Path, folder: str) -> str:
    path=ensure_studio_file(str(path))
    if path.stat().st_size > 500 * 1024 * 1024:
        raise HTTPException(413, f"{path.name} exceeds JSON2Video's 500 MB media upload limit")
    mime = "video/mp4" if path.suffix.lower()==".mp4" else "audio/mpeg" if path.suffix.lower()==".mp3" else "text/plain"
    meta = request_json("POST", f"{J2V}/media/file", "JSON2Video", headers=j2v_headers(),
                        json={"name": re.sub(r"[^a-zA-Z0-9._-]", "_", path.name), "contentType": mime,
                              "size": path.stat().st_size, "folder": folder})
    upload_url, file_url = meta.get("uploadUrl"), meta.get("fileUrl")
    if not upload_url or not file_url: raise HTTPException(502, "JSON2Video did not return media upload URLs")
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT, follow_redirects=True) as client:
            with path.open("rb") as f: r=client.put(upload_url, content=f, headers={"Content-Type": mime})
    except httpx.HTTPError as e:
        raise HTTPException(502, f"JSON2Video media upload failed: {type(e).__name__}")
    if not r.is_success: safe_error(r, "JSON2Video media storage")
    return file_url


def j2v_create_movie(scene_urls: list[str], durations: list[float], voice_url: str, srt_text: str,
                     music_url: str | None, title: str, speeds: list[float] | None = None) -> str:
    if len(scene_urls) != len(durations): raise HTTPException(422, "scene_urls and durations must have equal lengths")
    if any((not isinstance(d, (int, float)) or d <= 0) for d in durations): raise HTTPException(422, "Every scene duration must be a positive number")
    total = sum(durations)
    if total <= 0 or total > 60.0: raise HTTPException(422, "JSON2Video free-plan target is limited to 60 seconds per movie; shorten the scene timeline")
    check_json2video_budget(total)
    scenes=[]
    for index, (url, dur) in enumerate(zip(scene_urls, durations)):
        speed = speeds[index] if speeds else 1.0
        scenes.append({"duration": float(dur), "elements": [{"type":"video", "src":url, "duration":float(dur), "speed":float(speed), "muted":True}]})
    elements=[{"type":"audio", "src":voice_url, "start":0, "duration":-2, "volume":1.0},
              {"type":"subtitles", "captions":srt_text, "settings":{"style":"classic-progressive", "position":"bottom-center", "font-family":"Roboto", "font-size":58, "max-words-per-line":4, "word-color":"#FFE45E", "line-color":"#FFFFFF", "outline-color":"#000000", "outline-width":4}}]
    if music_url: elements.append({"type":"audio", "src":music_url, "start":0, "duration":-2, "volume":0.18, "loop":-1})
    body={"width":1080,"height":1920,"resolution":"custom","fps":30,"title":title[:120],"scenes":scenes,"elements":elements}
    data=request_json("POST", f"{J2V}/movies", "JSON2Video", headers=j2v_headers(), json=body)
    if not data.get("success") or not data.get("project"):
        raise HTTPException(502, f"JSON2Video did not create a render job: {data.get('message','unknown error')}")
    return str(data["project"])


def j2v_status(project_id: str) -> dict:
    return request_json("GET", f"{J2V}/movies", "JSON2Video", headers={"x-api-key": secret("JSON2VIDEO_API_KEY")}, params={"project":project_id,"format":"simple"})


def check_json2video_budget(requested_seconds: float):
    configured=float(os.getenv("JSON2VIDEO_FREE_BUDGET_SECONDS", "600"))
    with db() as con:
        row=con.execute("SELECT COALESCE(SUM(seconds),0) AS used FROM usage").fetchone()
    used=float(row["used"] or 0)
    local_remaining=max(0.0,configured-used)
    if requested_seconds > local_remaining:
        raise HTTPException(402, f"Local JSON2Video budget reached: {used:.1f}/{configured:.1f} seconds used; this job needs {requested_seconds:.1f}s")
    # Provider-reported remaining quota is authoritative when supplied.
    info=request_json("GET", f"{J2V}/movies", "JSON2Video", headers={"x-api-key":secret("JSON2VIDEO_API_KEY")}, params={"limit":1,"format":"simple"})
    remaining=(info.get("remaining_quota") or {}).get("time")
    if isinstance(remaining,(int,float)) and requested_seconds > float(remaining):
        raise HTTPException(402, f"JSON2Video account reports only {float(remaining):.1f}s of render quota remaining; this job needs {requested_seconds:.1f}s")


def record_json2video_usage(job_id: str, seconds: float):
    with db() as con:
        con.execute("INSERT OR IGNORE INTO usage(job_id,seconds,created) VALUES (?,?,?)",(job_id,float(seconds),time.time()))


def verify_final_video(path: Path) -> dict:
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, text=True)
    if probe.returncode: raise RuntimeError("ffprobe could not read the rendered MP4")
    info=json.loads(probe.stdout); streams=info.get("streams", [])
    video=next((s for s in streams if s.get("codec_type")=="video"),None)
    audio=next((s for s in streams if s.get("codec_type")=="audio"),None)
    if not video or not audio: raise RuntimeError("Rendered file is missing a video or audio stream")
    rate=video.get("avg_frame_rate","0/1").split("/")
    fps=float(rate[0])/float(rate[1]) if len(rate)==2 and float(rate[1]) else 0
    checks={"resolution": [video.get("width"),video.get("height")] == [1080,1920],
            "fps": abs(fps-30)<0.1, "h264": video.get("codec_name")=="h264", "aac": audio.get("codec_name")=="aac"}
    if not all(checks.values()): raise RuntimeError(f"Rendered MP4 failed format QA: {checks}")
    decode=subprocess.run(["ffmpeg","-v","error","-i",str(path),"-f","null","-"],capture_output=True,text=True)
    if decode.returncode: raise RuntimeError("Rendered MP4 failed full-decode QA")
    return {"status":"passed","checks":checks,"duration_seconds":float(info.get("format",{}).get("duration",0))}


def run_production(job_id: str, payload: dict):
    try:
        update_job(job_id,"running","generating_scenes","Submitting scene prompts to Magic Hour")
        (ROOT/"assets"/f"{job_id}_narration.txt").write_text(payload["narration_text"],encoding="utf-8")
        (ROOT/"assets"/f"{job_id}_research_sources.json").write_text(json.dumps(payload.get("research_sources",[]),ensure_ascii=False,indent=2),encoding="utf-8")
        (ROOT/"assets"/f"{job_id}_storyboard.json").write_text(json.dumps(payload.get("storyboard",{}),ensure_ascii=False,indent=2),encoding="utf-8")
        (ROOT/"assets"/f"{job_id}_visual_bible.json").write_text(json.dumps(payload.get("visual_bible",{}),ensure_ascii=False,indent=2),encoding="utf-8")
        clip_paths=[]; scene_durations=[]; scene_ids=[]
        for scene in payload["scenes"]:
            scene_obj=SceneRequest(**scene)
            project_id=magic_create(scene_obj)
            update_job(job_id,"running","generating_scenes",f"Magic Hour job created for {scene_obj.scene_id}",{"current_provider_job_id":project_id,"completed_scenes":len(clip_paths)})
            clip=wait_magic(project_id)
            clip_paths.append(clip); scene_durations.append(float(scene_obj.duration_seconds)); scene_ids.append(project_id)
        update_job(job_id,"running","voice_generation","Generating narration with ElevenLabs")
        narration=eleven_tts(payload["narration_text"],payload.get("voice_id"),payload.get("model_id","eleven_multilingual_v2"),payload.get("language_code"))
        update_job(job_id,"running","transcription","Transcribing generated narration with Scribe word timestamps")
        transcript=eleven_transcribe(narration)
        srt,vtt=captions_from_words(transcript["words"])
        last_word_end=max(float(w["end"]) for w in transcript["words"] if w.get("type")=="word" and isinstance(w.get("end"),(int,float)))
        scene_total=sum(scene_durations)
        # Re-time the storyboard proportions to the actual audio clock; speed-adjust each generated clip within the provider-supported range.
        target_durations=[last_word_end*(d/scene_total) for d in scene_durations]
        speeds=[source/target for source,target in zip(scene_durations,target_durations)]
        if any(speed < 0.5 or speed > 4.0 for speed in speeds):
            raise RuntimeError("Actual narration duration would require a scene playback speed outside JSON2Video supported range 0.5–4.0. Regenerate the storyboard with closer scene-duration estimates.")
        if last_word_end>60.0: raise RuntimeError(f"Narration is {last_word_end:.2f}s; JSON2Video free-plan render target is capped at 60 seconds.")
        srt_path=ROOT/"assets"/f"{job_id}.srt"; vtt_path=ROOT/"assets"/f"{job_id}.vtt"
        srt_path.write_text(srt,encoding="utf-8"); vtt_path.write_text(vtt,encoding="utf-8")
        update_job(job_id,"running","uploading_assets","Uploading generated media to JSON2Video storage")
        scene_urls=[j2v_upload(p,"studio-scenes") for p in clip_paths]
        voice_url=j2v_upload(narration,"studio-audio")
        music_url=j2v_upload(ensure_studio_file(payload["music_file"]),"studio-audio") if payload.get("music_file") else None
        project=j2v_create_movie(scene_urls,target_durations,voice_url,srt,music_url,payload.get("title","Animated Video Studio"),speeds)
        update_job(job_id,"running","rendering","JSON2Video render submitted",{"json2video_project_id":project,"scene_project_ids":scene_ids,"narration_file":str(narration),"srt_file":str(srt_path),"vtt_file":str(vtt_path),"transcript":transcript.get("text","")})
        deadline=time.time()+1200
        while time.time()<deadline:
            data=j2v_status(project); movie=data.get("movie") or {}
            status=movie.get("status")
            if status=="done":
                url=movie.get("url")
                if not url: raise RuntimeError("JSON2Video marked render done but returned no MP4 URL")
                final=ROOT/"renders"/f"{job_id}.mp4"; download_url(url,final)
                qa=verify_final_video(final)
                record_json2video_usage(job_id,float(movie.get("duration") or last_word_end))
                update_job(job_id,"completed","qa_passed","Final MP4 downloaded and passed automated stream/codec/decode checks; visual review remains pending",{"final_mp4":str(final),"final_mp4_url":url,"srt_file":str(srt_path),"vtt_file":str(vtt_path),"json2video_project_id":project,"duration":movie.get("duration"),"resolution":{"width":movie.get("width"),"height":movie.get("height")},"automated_qa":qa,"visual_review":"PENDING","narration_script":str(ROOT/"assets"/f"{job_id}_narration.txt"),"research_sources":str(ROOT/"assets"/f"{job_id}_research_sources.json"),"storyboard":str(ROOT/"assets"/f"{job_id}_storyboard.json"),"visual_bible":str(ROOT/"assets"/f"{job_id}_visual_bible.json")})
                return
            if status in {"error","timeout"} or not movie:
                raise RuntimeError(f"JSON2Video render failed: {movie.get('message','No movie returned')}")
            time.sleep(7)
        raise TimeoutError(f"JSON2Video render {project} still running; poll /v1/jobs/{job_id} later")
    except Exception as e:
        update_job(job_id,"failed","failed",str(e)[:1000])


@app.get("/health")
def health(): return {"service":"animated-video-studio-provider-gateway","status":"ok","version":"1.0.0"}

@app.get("/v1/providers/status", dependencies=[Depends(auth)])
def providers_status():
    names={"magic_hour":"MAGIC_HOUR_API_KEY","elevenlabs":"ELEVENLABS_API_KEY","json2video":"JSON2VIDEO_API_KEY"}
    return {k:{"configured":bool(os.getenv(v)),"secret_name":v} for k,v in names.items()}

@app.post("/v1/providers/test", dependencies=[Depends(auth)])
def test_providers():
    results={}
    # Read-only checks only; these do not consume generation/render credits.
    for name, fn in [
        ("magic_hour",lambda:request_json("GET",f"{MAGIC}/account","Magic Hour",headers=magic_headers())),
        ("elevenlabs",lambda:request_json("GET",f"{ELEVEN}/user","ElevenLabs",headers=eleven_headers())),
        ("json2video",lambda:request_json("GET",f"{J2V}/movies","JSON2Video",headers={"x-api-key":secret("JSON2VIDEO_API_KEY")},params={"limit":1,"format":"simple"}))]:
        try:
            data=fn(); results[name]={"status":"connected","account_metadata_present":bool(data)}
        except Exception as e:
            results[name]={"status":"error","message":str(e)[:300]}
    return results

@app.post("/v1/magic-hour/scenes", dependencies=[Depends(auth)])
def create_scene(req: SceneRequest):
    pid=magic_create(req); return {"provider":"magic_hour","job_id":pid,"status":"submitted","model":"ltx-2.5","resolution":"480p","aspect_ratio":"9:16"}

@app.get("/v1/magic-hour/scenes/{project_id}", dependencies=[Depends(auth)])
def get_scene(project_id: str): return magic_status(project_id)

@app.post("/v1/elevenlabs/tts", dependencies=[Depends(auth)])
def create_tts(req: TTSRequest):
    path=eleven_tts(req.text,req.voice_id,req.model_id,req.language_code)
    return {"status":"completed","file":str(path),"format":"mp3_44100_128"}

@app.post("/v1/elevenlabs/transcribe", dependencies=[Depends(auth)])
def transcribe(file: UploadFile = File(...)):
    ext=Path(file.filename or "audio.mp3").suffix or ".mp3"; path=ROOT/"uploads"/f"transcribe_{uuid.uuid4().hex}{ext}"
    path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(file.file.read())
    data=eleven_transcribe(path); srt,vtt=captions_from_words(data["words"])
    srt_path=path.with_suffix(".srt"); vtt_path=path.with_suffix(".vtt")
    srt_path.write_text(srt,encoding="utf-8"); vtt_path.write_text(vtt,encoding="utf-8")
    return {"text":data.get("text"),"language_code":data.get("language_code"),"word_count":sum(1 for w in data["words"] if w.get("type")=="word"),"words":data["words"],"srt_file":str(srt_path),"vtt_file":str(vtt_path)}

@app.post("/v1/json2video/render", dependencies=[Depends(auth)])
def start_render(req: RenderRequest):
    paths=[ensure_studio_file(p) for p in req.scene_files]; voice=ensure_studio_file(req.narration_file); srt=ensure_studio_file(req.captions_srt_file)
    if len(paths)!=len(req.scene_durations): raise HTTPException(422,"scene_files and scene_durations lengths differ")
    for p in paths+[voice,srt]:
        if not p.is_file(): raise HTTPException(422,f"Required media file not found: {p.name}")
    urls=[j2v_upload(p,"studio-scenes") for p in paths]; voice_url=j2v_upload(voice,"studio-audio")
    music_url=j2v_upload(ensure_studio_file(req.music_file),"studio-audio") if req.music_file else None
    project=j2v_create_movie(urls,req.scene_durations,voice_url,srt.read_text(encoding="utf-8"),music_url,req.title)
    return {"provider":"json2video","project_id":project,"status":"submitted"}

@app.get("/v1/json2video/render/{project_id}", dependencies=[Depends(auth)])
def render_status(project_id: str): return j2v_status(project_id)

@app.post("/v1/production/run", dependencies=[Depends(auth)])
def start_production(req: ProductionRequest, background: BackgroundTasks):
    total=sum(s.duration_seconds for s in req.scenes)
    if total>60: raise HTTPException(422,"This workflow is capped at 60 seconds per JSON2Video render on the configured free-plan target")
    payload=req.model_dump()
    if payload.get("music_file"): ensure_studio_file(payload["music_file"])
    job_id=new_job(payload); background.add_task(run_production,job_id,payload)
    return {"job_id":job_id,"status":"queued","status_url":f"/v1/jobs/{job_id}"}

@app.get("/v1/jobs/{job_id}", dependencies=[Depends(auth)])
def job_status(job_id: str):
    with db() as con: row=con.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
    if not row: raise HTTPException(404,"Job not found")
    payload=json.loads(row["payload"]) if row["payload"] else {}
    return {"job_id":row["id"],"status":row["status"],"stage":row["stage"],"detail":row["detail"],"updated_at":row["updated"],"result":payload}

@app.get("/v1/files/{kind}/{job_id}", dependencies=[Depends(auth)])
def get_file(kind: str, job_id: str):
    mapping={"mp4":ROOT/"renders"/f"{job_id}.mp4","srt":ROOT/"assets"/f"{job_id}.srt","vtt":ROOT/"assets"/f"{job_id}.vtt","txt":ROOT/"assets"/f"{job_id}_narration.txt","sources":ROOT/"assets"/f"{job_id}_research_sources.json","storyboard":ROOT/"assets"/f"{job_id}_storyboard.json","visual-bible":ROOT/"assets"/f"{job_id}_visual_bible.json"}
    p=mapping.get(kind)
    if not p or not p.is_file(): raise HTTPException(404,"File not found or job not complete")
    mime={"mp4":"video/mp4","srt":"application/x-subrip","vtt":"text/vtt","txt":"text/plain","sources":"application/json","storyboard":"application/json","visual-bible":"application/json"}[kind]
    return FileResponse(p,media_type=mime,filename=f"{job_id}.{kind}")
