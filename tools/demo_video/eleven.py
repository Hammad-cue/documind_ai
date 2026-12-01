"""Small ElevenLabs client for the demo video. Reads ELEVENLABS_API_KEY from the project's .env (never printed).

  eleven.py credits                 show credits used / left this month
  eleven.py voices [language]       list your voices and shared voices for a language (e.g. hi)
"""
import json, pathlib, sys, urllib.parse, urllib.request

PROJECT = pathlib.Path(__file__).resolve().parents[2]
API = 'https://api.elevenlabs.io/v1'


def key():
    for line in (PROJECT / '.env').read_text(encoding='utf-8').splitlines():
        name, _, value = line.partition('=')
        if name.strip() == 'ELEVENLABS_API_KEY' and value.strip():
            return value.strip().strip('"\'')
    sys.exit('ELEVENLABS_API_KEY is not set in .env')


def call(path, body=None, params=None, raw=False):
    url = f'{API}{path}' + (f'?{urllib.parse.urlencode(params)}' if params else '')
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'xi-api-key': key(), 'Content-Type': 'application/json',
                                          'Accept': 'audio/mpeg' if raw else 'application/json'})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    return data if raw else json.loads(data)


def credits():
    s = call('/user/subscription')
    return s['character_count'], s['character_limit']


def speak(text, voice_id, out_path, model='eleven_multilingual_v2', settings=None, previous=None, following=None):
    """One clip of speech. Costs about one credit per character of `text` (context text is free)."""
    body = {'text': text, 'model_id': model,
            'voice_settings': settings or {'stability': 0.5, 'similarity_boost': 0.75, 'style': 0.15, 'use_speaker_boost': True}}
    if previous:
        body['previous_text'] = previous
    if following:
        body['next_text'] = following
    audio = call(f'/text-to-speech/{voice_id}', body, params={'output_format': 'mp3_44100_128'}, raw=True)
    pathlib.Path(out_path).write_bytes(audio)


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'credits'
    if cmd == 'credits':
        used, limit = credits()
        print(f'credits used {used:,} of {limit:,} this month; {limit - used:,} left')
    elif cmd == 'voices':
        lang = sys.argv[2] if len(sys.argv) > 2 else 'hi'
        mine = call('/voices')['voices']
        print('YOUR VOICES')
        for v in mine:
            l = v.get('labels') or {}
            print(f"  {v['voice_id']}  {v['name'][:28]:28s} {l.get('gender', ''):7s} {l.get('accent', ''):14s} {v.get('category', '')}")
        shared = call('/shared-voices', params={'language': lang, 'page_size': 30, 'sort': 'usage_character_count_1y'})['voices']
        print(f'SHARED VOICES ({lang})')
        for v in shared:
            print(f"  {v['voice_id']}  {v['name'][:28]:28s} {v.get('gender', ''):7s} {v.get('accent', ''):12s} "
                  f"{v.get('use_case', ''):16s} {(v.get('description') or '')[:60]}")
