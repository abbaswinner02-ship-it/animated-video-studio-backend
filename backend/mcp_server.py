"""Remote Streamable-HTTP MCP tools for the Animated Video Studio gateway."""
from __future__ import annotations
import os, threading
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse
import uvicorn
from backend import app as core
from backend.security import BearerTokenMiddleware

mcp = FastMCP("Animated Video Studio", stateless_http=True)

@mcp.custom_route("/health", methods=["GET"])
async def health(_request: Request):
    """Public liveness probe; exposes no provider configuration or job data."""
    return JSONResponse({"status": "ok", "service": "animated-video-studio-mcp"})

@mcp.tool()
def test_provider_connections() -> dict:
    """Run read-only connection checks for Magic Hour, ElevenLabs and JSON2Video."""
    result={}
    checks=[("magic_hour",lambda:core.request_json("GET",f"{core.MAGIC}/account","Magic Hour",headers=core.magic_headers())),
            ("elevenlabs",lambda:core.request_json("GET",f"{core.ELEVEN}/user","ElevenLabs",headers=core.eleven_headers())),
            ("json2video",lambda:core.request_json("GET",f"{core.J2V}/movies","JSON2Video",headers={"x-api-key":core.secret("JSON2VIDEO_API_KEY")},params={"limit":1,"format":"simple"}))]
    for name,fn in checks:
        try: fn(); result[name]={"status":"connected"}
        except Exception as e: result[name]={"status":"error","message":str(e)[:250]}
    return result

@mcp.tool()
def magic_hour_generate_scene(scene_id: str, prompt: str, duration_seconds: int = 5, negative_prompt: str = "") -> dict:
    """Generate one real portrait 9:16 LTX-2.5 480p scene and return its provider job ID."""
    req=core.SceneRequest(scene_id=scene_id,prompt=prompt,duration_seconds=duration_seconds,negative_prompt=negative_prompt or None)
    pid=core.magic_create(req)
    return {"provider":"magic_hour","job_id":pid,"status":"submitted","model":"ltx-2.5","resolution":"480p","aspect_ratio":"9:16"}

@mcp.tool()
def magic_hour_get_scene(project_id: str) -> dict:
    """Retrieve the actual Magic Hour video project status and output metadata."""
    return core.magic_status(project_id)

@mcp.tool()
def elevenlabs_generate_narration(text: str, voice_id: str = "", model_id: str = "eleven_multilingual_v2", language_code: str = "") -> dict:
    """Generate real MP3 narration with ElevenLabs; the voice ID must be available to the configured account."""
    p=core.eleven_tts(text,voice_id or None,model_id,language_code or None)
    return {"status":"completed","audio_file":str(p),"format":"mp3_44100_128"}

@mcp.tool()
def elevenlabs_transcribe_audio(audio_file: str) -> dict:
    """Transcribe a generated audio file with Scribe and write word-aligned SRT/VTT files."""
    p=core.ensure_studio_file(audio_file)
    data=core.eleven_transcribe(p); srt,vtt=core.captions_from_words(data["words"])
    sp=p.with_suffix(".srt"); vp=p.with_suffix(".vtt")
    sp.write_text(srt,encoding="utf-8"); vp.write_text(vtt,encoding="utf-8")
    return {"text":data.get("text"),"language_code":data.get("language_code"),"words":data["words"],"srt_file":str(sp),"vtt_file":str(vp)}

@mcp.tool()
def json2video_upload_media(media_file: str, folder: str = "studio-assets") -> dict:
    """Upload a local generated MP4/MP3 asset to JSON2Video storage and return its public media URL."""
    p=core.ensure_studio_file(media_file)
    return {"file_url":core.j2v_upload(p,folder)}

@mcp.tool()
def json2video_start_render(scene_urls: list[str], scene_durations: list[float], narration_url: str, captions_srt: str, music_url: str = "", title: str = "Animated Video Studio") -> dict:
    """Submit a real JSON2Video movie render. Scene durations must total 60 seconds or less."""
    pid=core.j2v_create_movie(scene_urls,scene_durations,narration_url,captions_srt,music_url or None,title)
    return {"provider":"json2video","project_id":pid,"status":"submitted"}

@mcp.tool()
def json2video_get_render_status(project_id: str) -> dict:
    """Poll the actual JSON2Video render job and return its current state and MP4 URL when ready."""
    return core.j2v_status(project_id)

@mcp.tool()
def start_full_production(narration_text: str, scenes: list[dict], research_sources: list[dict] = [], storyboard: dict = {}, visual_bible: dict = {}, voice_id: str = "", model_id: str = "eleven_multilingual_v2", language_code: str = "", music_file: str = "", title: str = "Animated Video Studio") -> dict:
    """Run the complete Magic Hour → ElevenLabs TTS/Scribe → JSON2Video workflow asynchronously. Scenes require scene_id, prompt and duration_seconds; maximum total requested scene duration is 60 seconds."""
    req=core.ProductionRequest(narration_text=narration_text,scenes=scenes,research_sources=research_sources,storyboard=storyboard,visual_bible=visual_bible,voice_id=voice_id or None,model_id=model_id,language_code=language_code or None,music_file=music_file or None,title=title)
    total=sum(s.duration_seconds for s in req.scenes)
    if total>60: raise ValueError("Requested scene durations exceed 60 seconds")
    payload=req.model_dump(); job_id=core.new_job(payload)
    threading.Thread(target=core.run_production,args=(job_id,payload),daemon=True).start()
    return {"job_id":job_id,"status":"queued","status_tool":"get_production_status"}

@mcp.tool()
def get_production_status(job_id: str) -> dict:
    """Retrieve actual production stage, provider IDs and completed artifact paths for a studio job."""
    with core.db() as con: row=con.execute("SELECT * FROM jobs WHERE id=?",(job_id,)).fetchone()
    if not row: raise ValueError("Production job not found")
    import json
    return {"job_id":row["id"],"status":row["status"],"stage":row["stage"],"detail":row["detail"],"result":json.loads(row["payload"]) if row["payload"] else {}}

def create_asgi_app():
    """Build a protected Streamable-HTTP app with explicit public-host checks."""
    token = core.secret("STUDIO_API_TOKEN")
    hosts = [x.strip() for x in os.getenv("MCP_ALLOWED_HOSTS", "").split(",") if x.strip()]
    if not hosts:
        render_host = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
        if render_host:
            hosts = [render_host]
    if not hosts:
        raise RuntimeError(
            "Set MCP_ALLOWED_HOSTS to the exact public hostname (without https://), "
            "or deploy on Render where RENDER_EXTERNAL_HOSTNAME is supplied."
        )
    transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=[],
    )
    # MCP SDK 1.x reads transport security from FastMCP settings.
    mcp.settings.transport_security = transport_security
    app = mcp.streamable_http_app()
    return BearerTokenMiddleware(app, token)


if __name__ == "__main__":
    application = create_asgi_app()
    port = int(os.getenv("PORT", os.getenv("MCP_PORT", "8001")))
    uvicorn.run(
        application,
        host="0.0.0.0",
        port=port,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
