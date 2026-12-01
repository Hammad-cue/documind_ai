"""Make one voice clip per scene with edge-tts and record each clip's length in audio/durations.json."""
import asyncio, json, pathlib, re, subprocess, sys
import edge_tts
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from narration import SCENES

VOICE = sys.argv[1] if len(sys.argv) > 1 else 'en-US-AndrewNeural'
OUT = pathlib.Path(__file__).parent / 'out' / 'audio'
OUT.mkdir(parents=True, exist_ok=True)
try:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except ImportError:
    FFMPEG = None


def duration(path):
    if not FFMPEG:   # edge-tts writes constant 48 kbit/s MP3
        return path.stat().st_size * 8 / 48000
    err = subprocess.run([FFMPEG, '-i', str(path)], capture_output=True, text=True).stderr
    h, m, s = re.search(r'Duration: (\d+):(\d+):([\d.]+)', err).groups()
    return int(h) * 3600 + int(m) * 60 + float(s)


async def main():
    durations = {}
    for key, text in SCENES:
        mp3 = OUT / f'{key}.mp3'
        await edge_tts.Communicate(text, VOICE, rate='-4%').save(str(mp3))
        durations[key] = round(duration(mp3), 2)
        print(f'{key:12s} {durations[key]:6.1f} s')
    (OUT / 'durations.json').write_text(json.dumps(durations, indent=1))
    print('total', round(sum(durations.values()), 1), 's')

asyncio.run(main())
