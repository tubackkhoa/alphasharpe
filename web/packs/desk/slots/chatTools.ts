import { BrainCircuit, Crosshair, Dices, Scale } from 'lucide-react';
import type { ChatToolsPart } from '@/packs/slots/chat';

const chatTools: ChatToolsPart = {
  tools: {
    TrackPlan: {
      displayName: 'Put the plan on the Desk',
      i18nKey: 'trackPlan',
      icon: Crosshair,
      inProgress: (args, tr) =>
        args?.instrument
          ? (tr?.('trackingPlan', { instrument: args.instrument }) ?? `putting the ${String(args.instrument)} plan on the Desk...`)
          : (tr?.('trackingAPlan') ?? 'putting the plan on the Desk...'),
      summary: (args) => (typeof args.instrument === 'string' ? args.instrument.toUpperCase() : null),
    },
    RecallEventMemory: {
      displayName: 'Recall what past events taught',
      i18nKey: 'recallEventMemory',
      icon: BrainCircuit,
      inProgress: (_args, tr) => tr?.('recallingEventMemory') ?? 'recalling what past events taught...',
      summary: (args) => (typeof args.series === 'string' ? args.series : null),
    },
    RecordForecast: {
      displayName: 'Record the forecast',
      i18nKey: 'recordForecast',
      icon: Dices,
      inProgress: (_args, tr) => tr?.('recordingForecast') ?? 'recording the forecast...',
      summary: (args) => (typeof args.series === 'string' ? args.series : null),
    },
    RecordOutcome: {
      displayName: 'Score the forecast and keep the lesson',
      i18nKey: 'recordOutcome',
      icon: Scale,
      inProgress: (_args, tr) => tr?.('recordingOutcome') ?? 'scoring the forecast...',
      summary: (args) => (typeof args.series === 'string' ? args.series : null),
    },
  },
};

export default chatTools;
