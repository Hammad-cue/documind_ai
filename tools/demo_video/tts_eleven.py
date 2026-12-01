"""Voice the Hindustani narration with ElevenLabs, one clip per scene, with sentence timings for the captions.

A scene whose text has not changed since its last run is NOT sent again (credits are only spent on new or
changed scenes). Output: out/audio_hi/<scene>.mp3, out/audio_hi/timing.json
  tts_eleven.py            voice new or changed scenes
  tts_eleven.py --dry      only show what would be sent and what it costs
"""
import base64, hashlib, json, pathlib, re, subprocess, sys
import imageio_ffmpeg
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import eleven
from narration_hi import SCENES

VOICE = 'FZkK3TvQ0pjyDmT8fzIW'          # Bunty - Punchy, Crisp (chosen by ear)
MODEL = 'eleven_v3'
SETTINGS = {'stability': 0.5, 'similarity_boost': 0.75, 'style': 0.0, 'use_speaker_boost': True}
TAG = '[excited] '                       # sets the delivery; not spoken
OUT = pathlib.Path(__file__).parent / 'out' / 'audio_hi'
OUT.mkdir(parents=True, exist_ok=True)
TIMING = OUT / 'timing.json'


def duration(path):
    err = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-i', str(path)], capture_output=True, text=True).stderr
    h, m, s = re.search(r'Duration: (\d+):(\d+):([\d.]+)', err).groups()
    return int(h) * 3600 + int(m) * 60 + float(s)


def sentence_times(sentences, alignment, total):
    """Start and end of each sentence, from the character timings; by text position if a sentence isn't found."""
    chars = alignment.get('characters') or []
    starts, ends = alignment.get('character_start_times_seconds') or [], alignment.get('character_end_times_seconds') or []
    spoken = ''.join(chars)
    out, pos, full = [], 0, ' '.join(sentences)
    for i, s in enumerate(sentences):
        at = spoken.find(s, pos)
        if at >= 0 and ends:
            out.append([round(starts[at], 3), round(ends[min(at + len(s), len(ends)) - 1], 3)])
            pos = at + len(s)
        else:
            a = full.find(s)
            out.append([round(total * a / len(full), 3), round(total * (a + len(s)) / len(full), 3)])
    return out


def main(dry):
    timing = json.loads(TIMING.read_text(encoding='utf-8')) if TIMING.exists() else {}
    todo = []
    for key, pairs in SCENES:
        text = ' '.join(d for d, _ in pairs)
        digest = hashlib.sha1(f'{VOICE}|{MODEL}|{TAG}|{text}'.encode()).hexdigest()
        if timing.get(key, {}).get('hash') == digest and (OUT / f'{key}.mp3').exists():
            continue
        todo.append((key, pairs, text, digest))
    cost = sum(len(TAG + t) for _, _, t, _ in todo)
    print(f'{len(todo)} scene(s) to voice, about {cost:,} credits')
    if dry or not todo:
        return
    for key, pairs, text, digest in todo:
        reply = eleven.call(f'/text-to-speech/{VOICE}/with-timestamps',
                            {'text': TAG + text, 'model_id': MODEL, 'voice_settings': SETTINGS},
                            params={'output_format': 'mp3_44100_128'})
        mp3 = OUT / f'{key}.mp3'
        mp3.write_bytes(base64.b64decode(reply['audio_base64']))
        total = duration(mp3)
        times = sentence_times([d for d, _ in pairs], reply.get('alignment') or {}, total)
        timing[key] = {'hash': digest, 'duration': round(total, 2),
                       'captions': [{'start': a, 'end': b, 'text': r} for (a, b), (_, r) in zip(times, pairs)]}
        TIMING.write_text(json.dumps(timing, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'{key:12s} {total:5.1f} s')
    used, limit = eleven.credits()
    print(f'total {sum(v["duration"] for v in timing.values()):.1f} s; credits used {used:,} of {limit:,}')


main('--dry' in sys.argv)
