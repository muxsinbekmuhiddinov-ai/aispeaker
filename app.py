import asyncio
import io
import os
import struct
import subprocess
import tempfile
import wave

import edge_tts
from flask import Flask, Response, request
from google import genai
from google.genai import types

app = Flask(__name__)
ai_client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY", ""))


def raw8_to_wav(raw_bytes: bytes, sample_rate: int = 8000) -> bytes:
    if not raw_bytes:
        raw_bytes = b"\x80" * 800
    avg = sum(raw_bytes) / len(raw_bytes)
    centered = [b - avg for b in raw_bytes]
    peak = max(abs(x) for x in centered) or 1.0
    scale = 26000.0 / peak

    samples = [max(-32767, min(32767, int(x * scale))) for x in centered]
    pcm16 = struct.pack(f"<{len(samples)}h", *samples)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16)
    return buf.getvalue()


async def tts_to_mp3(text: str, out_path: str):
    communicate = edge_tts.Communicate(text, voice="uz-UZ-MadinaNeural")
    await communicate.save(out_path)


def text_to_pcm16(text: str) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
        mp3_path = tmp.name
    try:
        asyncio.run(tts_to_mp3(text, mp3_path))
        cmd = [
            "ffmpeg", "-y", "-i", mp3_path,
            "-af", "volume=0.5",
            "-f", "s16le", "-acodec", "pcm_s16le",
            "-ac", "1", "-ar", "16000", "pipe:1",
        ]
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
        return result.stdout
    finally:
        if os.path.exists(mp3_path):
            os.remove(mp3_path)


@app.route("/", methods=["GET"])
def health():
    return "AI Speaker is running!"


@app.route("/ask", methods=["POST"])
def ask():
    wav_bytes = raw8_to_wav(request.get_data())
    response = ai_client.models.generate_content(
        model="gemini-2.5-flash-lite",
        contents=[
            "Foydalanuvchi ovozli savol berdi. Faqat o'zbek tilida (lotin alifbosida), "
            "qisqa (1-2 gap), tushunarli qilib, yulduzcha, ro'yxat va emojilarsiz javob ber.",
            types.Part.from_bytes(data=wav_bytes, mime_type="audio/wav"),
        ],
    )
    answer = (response.text or "Savolni eshita olmadim, iltimos qaytadan ayting.").strip()
    print("Ответ ИИ:", answer)
    return Response(text_to_pcm16(answer), mimetype="application/octet-stream")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
