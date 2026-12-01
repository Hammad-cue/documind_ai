"""Say one short line in a few voices so a voice can be chosen by ear (about 150 credits per voice)."""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import eleven

LINE = ('DocuMind AI एक legal records system है। आप किसी भी contract से सवाल पूछिए, '
        'और जवाब के साथ वो page भी खुल जाता है जहाँ से जवाब आया है।')
VOICES = dict(a.split('=') for a in sys.argv[1:]) or {'viraj': '3AMU7jXQuQa3oRvRqUmb', 'raju': 'eyVoIoi3vo6sJoHOKgAc'}
MODEL = 'eleven_v3'
SETTINGS = {'stability': 0.5, 'similarity_boost': 0.75, 'style': 0.0, 'use_speaker_boost': True}   # v3 takes 0, 0.5 or 1 for stability
OUT = pathlib.Path(__file__).parent / 'out' / 'voice_test'
OUT.mkdir(parents=True, exist_ok=True)

TAG = '[excited] '          # a v3 audio tag: sets the delivery, is not spoken
SPEED = 1.12                # faster copy, pitch kept (ffmpeg atempo)

print('line length', len(TAG + LINE), 'characters')
for name, vid in VOICES.items():
    try:
        path = OUT / f'{name}_v3.mp3'
        eleven.speak(TAG + LINE, vid, path, model=MODEL, settings=SETTINGS)
        import subprocess, imageio_ffmpeg
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-loglevel', 'error', '-i', str(path),
                        '-filter:a', f'atempo={SPEED}', str(OUT / f'{name}_v3_fast.mp3')], check=True)
        print('ok', name)
    except Exception as exc:
        print('FAILED', name, str(exc)[:200])
used, limit = eleven.credits()
print(f'credits used {used:,} of {limit:,}')
