"""Turn a recording into inputs for the Remotion edit (studio/).

Reads out/timeline.json (record.py) and out/audio_hi/timing.json (tts_eleven.py) and writes:
  studio/public/screen.mp4   the captured frames at a constant 30 fps (2880x1620, no audio)
  studio/public/audio/*.mp3  the voice clips
  studio/public/cover_app.png  the app screenshot for the title card (if present in out/)
  studio/src/data.json       scene times, captions, zoom targets and labels, in seconds from the start
"""
import json, pathlib, shutil, subprocess, sys
import imageio_ffmpeg
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from narration_hi import SCENES

HERE = pathlib.Path(__file__).parent
OUT = HERE / 'out'
STUDIO = HERE / 'studio'
FPS = 30
AUDIO_DELAY = 0.3          # the voice starts this long after its scene

LABELS = {   # the chip shown at the top of each scene (title and outro have their own cards)
    'landing': 'DocuMind AI', 'records': 'Records register', 'fact': 'Fact lookup', 'law': 'Asking the law',
    'compare': 'Comparing records', 'policy': 'Policy check', 'versions': 'What changed',
    'handwriting': 'Handwriting', 'review': 'Review queue', 'extras': 'Search and themes',
    'employee': 'Access control', 'hr': 'Access control', 'audit': 'Activity log',
}

tl = json.loads((OUT / 'timeline.json').read_text())
timing = json.loads((OUT / 'audio_hi' / 'timing.json').read_text(encoding='utf-8'))
t0, total, frames = tl['t_start'], tl['total'], tl['frames']

# 1. frames -> constant-rate video (each frame shown until the next one arrives)
lines, lead = [], max(0.0, frames[0][0] - t0)
for i, (ts, name) in enumerate(frames):
    nxt = frames[i + 1][0] if i + 1 < len(frames) else t0 + total
    lines.append(f"file 'frames/{name}'\nduration {max(nxt - ts, 0.001) + (lead if i == 0 else 0):.4f}")
lines.append(f"file 'frames/{frames[-1][1]}'")
(OUT / 'frames.txt').write_text('\n'.join(lines) + '\n')
(STUDIO / 'public' / 'audio').mkdir(parents=True, exist_ok=True)
subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0',
                '-i', 'frames.txt', '-vf', f'fps={FPS},format=yuv420p', '-t', f'{total:.2f}', '-c:v', 'libx264',
                '-preset', 'medium', '-crf', '14', '-movflags', '+faststart', str(STUDIO / 'public' / 'screen.mp4')],
               cwd=OUT, check=True)

# 2. voice clips and the cover image
for key, _ in SCENES:
    shutil.copy(OUT / 'audio_hi' / f'{key}.mp3', STUDIO / 'public' / 'audio' / f'{key}.mp3')
if (OUT / 'cover_app.png').exists():
    shutil.copy(OUT / 'cover_app.png', STUDIO / 'public' / 'cover_app.png')

# 3. the edit's data
scenes, captions, n = [], [], 0
for s in tl['scenes']:
    key = s['key']
    if key not in ('title', 'outro'):
        n += 1
    v = s.get('voice', s['start'])          # when this scene's voice starts (after a sign-in, for example)
    scenes.append({'key': key, 'start': s['start'], 'voice': v, 'end': s['end'], 'label': LABELS.get(key, ''), 'n': n})
    for c in timing[key]['captions']:
        captions.append({'start': round(v + AUDIO_DELAY + c['start'], 3),
                         'end': round(v + AUDIO_DELAY + c['end'], 3), 'text': c['text']})
data = {'fps': FPS, 'durationInFrames': int(total * FPS), 'audioDelay': AUDIO_DELAY,
        'scenes': scenes, 'captions': captions, 'zooms': tl.get('zooms', []), 'page': {'w': 1920, 'h': 1080}}
(STUDIO / 'src').mkdir(exist_ok=True)
(STUDIO / 'src' / 'data.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
print(f'screen.mp4 {total:.1f} s, {len(scenes)} scenes, {len(captions)} captions, {len(data["zooms"])} zooms')
