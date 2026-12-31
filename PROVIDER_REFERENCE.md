# Provider implementation reference

## Magic Hour

- Create: `POST https://api.magichour.ai/v1/text-to-video`
- Auth: `Authorization: Bearer <MAGIC_HOUR_API_KEY>`
- Body: `model=ltx-2.5`, `resolution=480p`, `aspect_ratio=9:16`, `audio=false`, `style.prompt`, `end_seconds`.
- Poll: `GET https://api.magichour.ai/v1/video-projects/{id}`; `queued`/`rendering` continue, `complete` allows download, `error`/`canceled` stop.
- Keep the project ID and use the returned `downloads` URL. The backend never invents a media URL.

## ElevenLabs

- TTS: `POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=mp3_44100_128`, `xi-api-key` header.
- Transcription: `POST https://api.elevenlabs.io/v1/speech-to-text`, multipart file, `model_id=scribe_v2`, `timestamps_granularity=word`.
- SRT/VTT cues are derived from returned `words[].start` and `words[].end`; no estimated timings are used.

## JSON2Video

- Request media upload URL: `POST https://api.json2video.com/v2/media/file` with filename, content type and size; immediately PUT bytes to returned presigned URL.
- Submit movie: `POST https://api.json2video.com/v2/movies`, `x-api-key` header.
- Poll: `GET https://api.json2video.com/v2/movies?project={id}&format=simple`; stop on `done`, `error`, `timeout`, or absent movie.
- The movie timeline uses ordered scene video elements, a global narration audio element, optional low-volume music and a single global subtitles element with supplied SRT content.
