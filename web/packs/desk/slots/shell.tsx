import { Crosshair } from 'lucide-react';
import { withCopy } from '@/i18n';
import type { ShellPart } from '@/packs/slots/shell';
import { deskKeys } from '../keys';

// The Desk: the trader's tracked plans against the live price. First in the
// rail, since it is where a trader starts the day.

const shell: ShellPart = {
  routes: [
    {
      section: 'desk',
      paths: ['/desk'],
      load: withCopy(() => import('../DeskPage'), ['desk', 'automation', 'settings']),
    },
  ],
  nav: [{ key: '/desk', icon: Crosshair, labelKey: 'sidebar.desk', match: 'exact-or-sub', place: 'start' }],
  feedEvents: {
    // A plan was recorded by the agent, or closed, reopened or deleted elsewhere.
    'desk.plans_changed': (_event, { queryClient }) => queryClient.invalidateQueries({ queryKey: deskKeys.all }),
    // A forecast was recorded or resolved by the agent, or a row deleted elsewhere.
    'desk.forecasts_changed': (_event, { queryClient }) =>
      queryClient.invalidateQueries({ queryKey: deskKeys.forecasts() }),
    // The agent recorded what an official said, or a follow changed elsewhere.
    'desk.officials_changed': (_event, { queryClient }) =>
      queryClient.invalidateQueries({ queryKey: deskKeys.officials() }),
    // A backtest was saved by the agent's code, or deleted elsewhere. Saved runs never change, so only the list is read again.
    'desk.backtests_changed': (_event, { queryClient }) =>
      queryClient.invalidateQueries({ queryKey: deskKeys.backtests(), exact: true }),
  },
};

export default shell;
