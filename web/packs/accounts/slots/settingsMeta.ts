import { CreditCard } from 'lucide-react';
import type { SettingsMetaPart } from '@/packs/slots/settings';

/**
 * The user's plan, where a deployment answers plans itself (the accounts
 * pack) rather than in a hosted account console: base's own Plan section
 * shows only beside that console.
 */
const settingsMeta: SettingsMetaPart = {
  sections: {
    accountPlan: {
      labelKey: 'settings:section.accountPlan',
      descKey: 'settings:definition.accountPlan',
      icon: CreditCard,
      group: 'account',
      place: { after: 'account' },
    },
  },
};

export default settingsMeta;
