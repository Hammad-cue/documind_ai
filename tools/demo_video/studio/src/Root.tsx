import React from 'react';
import {Composition} from 'remotion';
import {Demo} from './Demo';
import data from './data.json';

export const RemotionRoot: React.FC = () => (
  <Composition id="Demo" component={Demo} durationInFrames={data.durationInFrames} fps={data.fps} width={1920} height={1080} />
);
