import React from 'react';
import {
  AbsoluteFill, Audio, Easing, Img, OffthreadVideo, Sequence, interpolate, spring, staticFile,
  useCurrentFrame, useVideoConfig,
} from 'remotion';
import {loadFont as loadInter} from '@remotion/google-fonts/Inter';
import {loadFont as loadGrotesk} from '@remotion/google-fonts/SpaceGrotesk';
import data from './data.json';

const {fontFamily: INTER} = loadInter('normal', {weights: ['400', '500', '600'], subsets: ['latin']});
const {fontFamily: GROTESK} = loadGrotesk('normal', {weights: ['500', '700'], subsets: ['latin']});

const C = {
  bg1: '#0A0F1E', bg2: '#141C36', head: '#EEF1F8', body: '#B7C0D4', muted: '#7E89A6',
  accent: '#2F4BE0', accentLight: '#8EA0FF', track: '#1E2742', base: '#5D6890',
};
const FRAME = {x: 160, y: 32, w: 1600, h: 900};          // where the screen recording sits
const K = FRAME.w / data.page.w;                          // page px -> frame px
const ease = Easing.bezier(0.33, 0, 0.2, 1);

type Scene = (typeof data.scenes)[number];

const sceneAt = (t: number): Scene =>
  data.scenes.find((s) => t >= s.start && t < s.end) ?? data.scenes[data.scenes.length - 1];

/** Camera over the page: scale and the page point kept at the centre of the frame. */
function camera(t: number) {
  for (const z of data.zooms) {
    const inEnd = z.t + 0.6, outStart = inEnd + z.hold, end = outStart + 0.6;
    if (t < z.t || t > end) continue;
    const p = t < inEnd ? ease((t - z.t) / 0.6) : t < outStart ? 1 : 1 - ease((t - outStart) / 0.6);
    const target = Math.max(1.12, Math.min(1.9, Math.min((data.page.w * 0.82) / z.w, (data.page.h * 0.78) / z.h)));
    const s = 1 + (target - 1) * p;
    const clamp = (v: number, half: number, size: number) => Math.min(size - half / s, Math.max(half / s, v));
    const cx = clamp(960 + (z.x + z.w / 2 - 960) * p, 960, data.page.w);
    const cy = clamp(540 + (z.y + z.h / 2 - 540) * p, 540, data.page.h);
    return {s, cx, cy};
  }
  return {s: 1, cx: 960, cy: 540};
}

const Background: React.FC = () => (
  <AbsoluteFill style={{background: `radial-gradient(120% 90% at 20% 0%, ${C.bg2} 0%, ${C.bg1} 70%)`}} />
);

const Screen: React.FC<{t: number}> = ({t}) => {
  const {s, cx, cy} = camera(t);
  return (
    <div style={{position: 'absolute', left: FRAME.x, top: FRAME.y, width: FRAME.w, height: FRAME.h, borderRadius: 20,
      overflow: 'hidden', boxShadow: '0 30px 80px rgba(0,0,0,0.55), 0 0 0 1px rgba(255,255,255,0.07)'}}>
      <div style={{width: data.page.w, height: data.page.h, transformOrigin: '0 0',
        transform: `scale(${K}) translate(${960 - s * cx}px, ${540 - s * cy}px) scale(${s})`}}>
        <OffthreadVideo src={staticFile('screen.mp4')} style={{width: data.page.w, height: data.page.h}} muted />
      </div>
    </div>
  );
};

const Chip: React.FC<{t: number; fps: number}> = ({t, fps}) => {
  const sc = sceneAt(t);
  if (!sc.label) return null;
  const local = t - sc.start;
  const enter = spring({frame: Math.round(local * fps), fps, config: {damping: 200}, durationInFrames: 18});
  const leave = interpolate(local, [3.4, 3.9], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  return (
    <div style={{position: 'absolute', top: FRAME.y + 22, left: 0, right: 0, display: 'flex', justifyContent: 'center',
      opacity: enter * leave, transform: `translateY(${(1 - enter) * -16}px)`}}>
      <div style={{display: 'flex', alignItems: 'center', gap: 14, padding: '10px 22px 10px 12px', borderRadius: 999,
        background: 'rgba(10,15,30,0.86)', boxShadow: '0 10px 30px rgba(0,0,0,0.4), 0 0 0 1px rgba(142,160,255,0.25)'}}>
        <span style={{fontFamily: GROTESK, fontWeight: 700, fontSize: 22, color: '#fff', background: C.accent,
          borderRadius: 999, padding: '4px 12px'}}>{String(sc.n).padStart(2, '0')}</span>
        <span style={{fontFamily: INTER, fontWeight: 600, fontSize: 26, color: C.head}}>{sc.label}</span>
      </div>
    </div>
  );
};

const Captions: React.FC<{t: number}> = ({t}) => {
  const c = data.captions.find((x) => t >= x.start - 0.05 && t <= x.end + 0.3);
  if (!c) return null;
  const o = interpolate(t, [c.start - 0.05, c.start + 0.12, c.end + 0.15, c.end + 0.3], [0, 1, 1, 0],
    {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  return (
    <div style={{position: 'absolute', top: FRAME.y + FRAME.h, bottom: 0, left: 80, right: 80, display: 'flex',
      alignItems: 'center', justifyContent: 'center', opacity: o}}>
      <p style={{margin: 0, maxWidth: 1640, textAlign: 'center', fontFamily: INTER, fontWeight: 500, fontSize: 33,
        lineHeight: 1.32, color: C.head, textShadow: '0 2px 10px rgba(0,0,0,0.6)'}}>{c.text}</p>
    </div>
  );
};

const TitleCard: React.FC<{local: number; length: number; fps: number}> = ({local, length, fps}) => {
  const f = Math.round(local * fps);
  const rise = (d: number) => spring({frame: f - d, fps, config: {damping: 200}, durationInFrames: 24});
  const out = interpolate(local, [length - 0.5, length], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const shot = spring({frame: f - 14, fps, config: {damping: 200}, durationInFrames: 40});
  return (
    <AbsoluteFill style={{opacity: out}}>
      <Background />
      <AbsoluteFill style={{padding: 128, display: 'flex', flexDirection: 'column', justifyContent: 'space-between'}}>
        <p style={{margin: 0, fontFamily: INTER, fontWeight: 600, fontSize: 24, letterSpacing: 3, textTransform: 'uppercase',
          color: C.accentLight, opacity: rise(0)}}>COMSATS University Islamabad, Vehari Campus · Final Year Project 2026</p>
        <div style={{width: 720, opacity: rise(6), transform: `translateY(${(1 - rise(6)) * 30}px)`}}>
          <h1 style={{margin: 0, fontFamily: GROTESK, fontWeight: 700, fontSize: 124, letterSpacing: -3, color: C.head,
            lineHeight: 1}}>DocuMind AI</h1>
          <p style={{margin: '28px 0 0', fontFamily: GROTESK, fontWeight: 500, fontSize: 42, lineHeight: 1.3,
            color: C.body}}>Legal records intelligence for organizations</p>
        </div>
        <div style={{display: 'flex', gap: 64, fontFamily: INTER, fontSize: 26, color: C.body, opacity: rise(20)}}>
          <span><b style={{color: C.head, fontWeight: 600}}>Hammad Khawar</b> · SP23-BSE-006</span>
          <span><b style={{color: C.head, fontWeight: 600}}>M. Usman</b> · SP23-BSE-021</span>
          <span>Supervisor <b style={{color: C.head, fontWeight: 600}}>Dr. Umar Rashid</b></span>
        </div>
      </AbsoluteFill>
      <div style={{position: 'absolute', left: 900, top: 250, width: 930, height: 581, perspective: 1800}}>
        <Img src={staticFile('cover_app.png')} style={{width: 930, height: 581, borderRadius: 18, objectFit: 'cover',
          boxShadow: '0 50px 110px rgba(0,0,0,0.6), 0 0 0 1px rgba(255,255,255,0.08)', opacity: shot,
          transform: `translateX(${(1 - shot) * 120}px) rotateY(${-14 + shot * 6}deg)`}} />
      </div>
    </AbsoluteFill>
  );
};

const BARS = [
  {label: 'Right passage in the top five', note: 'CUAD contracts annotated by lawyers', a: ['First design', 82.8], b: ['Hybrid search', 93.0]},
  {label: 'Answers judged correct', note: 'every answer cited the lawyers’ passage', a: ['Before', 85], b: ['DocuMind', 90.5]},
  {label: 'Character errors, 80 handwritten pages', note: 'lower is better', a: ['Tesseract OCR', 49.4], b: ['Vision model', 13.3]},
] as const;

const OutroCard: React.FC<{local: number; length: number; fps: number}> = ({local, length, fps}) => {
  const f = Math.round(local * fps);
  const grow = (d: number) => spring({frame: f - d, fps, config: {damping: 200}, durationInFrames: 36});
  const fadeIn = interpolate(local, [0, 0.4], [0, 1], {extrapolateRight: 'clamp'});
  const endAt = length - 4.2;           // the last seconds: the name and thanks
  const results = interpolate(local, [endAt, endAt + 0.5], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const end = interpolate(local, [endAt + 0.3, endAt + 0.9], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const Bar: React.FC<{who: string; v: number; ours: boolean; d: number}> = ({who, v, ours, d}) => (
    <div style={{display: 'grid', gridTemplateColumns: '260px 1fr', gap: 24, alignItems: 'center'}}>
      <span style={{fontFamily: INTER, fontSize: 24, color: C.body}}>{who}</span>
      <div style={{height: 44, borderRadius: 10, background: C.track, overflow: 'hidden'}}>
        <div style={{height: 44, width: `${v * grow(d)}%`, borderRadius: 10, background: ours ? C.accent : C.base,
          display: 'flex', alignItems: 'center', justifyContent: 'flex-end', paddingRight: 14, boxSizing: 'border-box'}}>
          <span style={{fontFamily: GROTESK, fontWeight: 700, fontSize: 24, color: '#fff', opacity: grow(d + 10)}}>
            {v.toFixed(1)}%</span>
        </div>
      </div>
    </div>
  );
  return (
    <AbsoluteFill style={{opacity: fadeIn}}>
      <Background />
      <AbsoluteFill style={{padding: '110px 160px', display: 'flex', flexDirection: 'column', gap: 40, opacity: results}}>
        <div>
          <p style={{margin: 0, fontFamily: INTER, fontWeight: 600, fontSize: 24, letterSpacing: 3, textTransform: 'uppercase',
            color: C.accentLight}}>Evaluation on public datasets</p>
          <h2 style={{margin: '14px 0 0', fontFamily: GROTESK, fontWeight: 700, fontSize: 68, color: C.head}}>Measured against a baseline</h2>
        </div>
        {BARS.map((m, i) => (
          <div key={m.label} style={{display: 'flex', flexDirection: 'column', gap: 10}}>
            <p style={{margin: 0, fontFamily: GROTESK, fontWeight: 500, fontSize: 30, color: C.head}}>
              {m.label} <span style={{fontFamily: INTER, fontSize: 24, color: C.muted}}>· {m.note}</span></p>
            <Bar who={m.a[0]} v={m.a[1]} ours={false} d={12 + i * 40} />
            <Bar who={m.b[0]} v={m.b[1]} ours d={24 + i * 40} />
          </div>
        ))}
        <p style={{margin: 0, fontFamily: INTER, fontSize: 28, color: C.body, opacity: grow(150)}}>
          <b style={{color: C.head}}>70</b> automated tests · <b style={{color: C.head}}>16</b> system tests ·{' '}
          <b style={{color: C.head}}>9</b> security checks</p>
      </AbsoluteFill>
      <AbsoluteFill style={{display: 'flex', alignItems: 'center', justifyContent: 'center', flexDirection: 'column',
        gap: 24, opacity: end}}>
        <h1 style={{margin: 0, fontFamily: GROTESK, fontWeight: 700, fontSize: 132, letterSpacing: -3, color: C.head}}>DocuMind AI</h1>
        <p style={{margin: 0, fontFamily: INTER, fontSize: 30, color: C.body}}>
          Hammad Khawar · M. Usman · Supervisor Dr. Umar Rashid</p>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

export const Demo: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  const sc = sceneAt(t);
  const title = data.scenes[0], outro = data.scenes[data.scenes.length - 1];
  return (
    <AbsoluteFill style={{backgroundColor: C.bg1}}>
      <Background />
      {t >= title.end - 0.6 && t < outro.start + 0.5 && <Screen t={t} />}
      <Chip t={t} fps={fps} />
      {sc.key === 'title' && <TitleCard local={t - title.start} length={title.end - title.start} fps={fps} />}
      {t >= outro.start && <OutroCard local={t - outro.start} length={outro.end - outro.start} fps={fps} />}
      {sc.key !== 'title' && <Captions t={t} />}
      {data.scenes.map((s) => (
        <Sequence key={s.key} from={Math.round((s.voice + data.audioDelay) * fps)}>
          <Audio src={staticFile(`audio/${s.key}.mp3`)} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};
