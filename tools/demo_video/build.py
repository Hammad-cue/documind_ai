"""Join the captured frames and the voice clips into one MP4, and write matching subtitles (.srt).

The frames come with browser timestamps; each is shown until the next one arrives, then the stream is
resampled to a constant 30 fps. Each voice clip starts at its scene's logged start time.
Usage: build.py <output.mp4>
"""
import json, pathlib, re, subprocess, sys
import imageio_ffmpeg
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from narration import SCENES

HERE = pathlib.Path(__file__).parent / 'out'   # timeline, frames and audio from record.py / tts.py
OUT = pathlib.Path(sys.argv[1])
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
tl = json.loads((HERE / 'timeline.json').read_text())
t0 = tl['t_start']
frames = tl['frames']
total = tl['total']

# 1. frame list for the concat demuxer: every frame lasts until the next one
lines = []
first_ts = frames[0][0]
lead = max(0.0, first_ts - t0)        # time before the first frame: hold the first frame
for i, (ts, name) in enumerate(frames):
    nxt = frames[i + 1][0] if i + 1 < len(frames) else t0 + total
    dur = max(nxt - ts, 0.001) + (lead if i == 0 else 0)
    lines.append(f"file 'frames/{name}'\nduration {dur:.4f}")
lines.append(f"file 'frames/{frames[-1][1]}'")   # the demuxer ignores the last duration otherwise
(HERE / 'frames.txt').write_text('\n'.join(lines) + '\n')

# 2. audio: each clip delayed to its scene start, mixed into one track
scenes = {s['key']: s for s in tl['scenes']}
inputs, filters = [], []
for i, (key, _) in enumerate(SCENES):
    inputs += ['-i', str(HERE / 'audio' / f'{key}.mp3')]
    ms = int((scenes[key]['start'] + 0.35) * 1000)
    filters.append(f'[{i + 1}:a]adelay={ms}|{ms}[a{i}]')
mix = ''.join(f'[a{i}]' for i in range(len(SCENES)))
filters.append(f'{mix}amix=inputs={len(SCENES)}:normalize=0,apad[aout]')

cmd = [FFMPEG, '-y', '-f', 'concat', '-safe', '0', '-i', str(HERE / 'frames.txt'), *inputs,
       '-filter_complex', ';'.join(filters) + ';[0:v]fps=30,format=yuv420p,fade=t=in:st=0:d=0.6,'
       f'fade=t=out:st={total - 1.2:.2f}:d=1.2[vout]',
       '-map', '[vout]', '-map', '[aout]', '-t', f'{total:.2f}',
       '-c:v', 'libx264', '-preset', 'slow', '-crf', '20', '-tune', 'stillimage',
       '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', str(OUT)]
r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
if r.returncode:
    print(r.stderr[-3000:])
    sys.exit(1)

# 3. subtitles: each scene's narration split into sentences, timed by length
def stamp(s):
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f'{int(h):02d}:{int(m):02d}:{int(sec):02d},{int((sec % 1) * 1000):03d}'

durations = json.loads((HERE / 'audio/durations.json').read_text())
srt, n = [], 1
for key, text in SCENES:
    start = scenes[key]['start'] + 0.35
    parts = [p.strip() for p in re.split(r'(?<=[.?!:])\s+', text) if p.strip()]
    chars = sum(len(p) for p in parts)
    t = start
    for p in parts:
        d = durations[key] * len(p) / chars
        srt.append(f'{n}\n{stamp(t)} --> {stamp(t + d - 0.05)}\n{p}\n')
        n += 1
        t += d
OUT.with_suffix('.srt').write_text('\n'.join(srt), encoding='utf-8')
print('wrote', OUT, f'{OUT.stat().st_size / 1e6:.1f} MB', f'{total:.1f} s')
