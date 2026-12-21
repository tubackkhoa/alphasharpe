import { CreditCard, Users } from 'lucide-react';
import type { SettingsMetaPart } from '@/packs/slots/settings';

/**
 * The user's plan, where a deployment answers plans itself (the accounts
 * pack) rather than in a hosted account console: base's own Plan section
 * shows only beside that console. And the user's organization, where an
 * invitation link lands and a manager invites people.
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
    organization: {
      labelKey: 'settings:section.organization',
      descKey: 'settings:definition.organization',
      icon: Users,
      group: 'account',
      place: { after: 'accountPlan' },
    },
  },
};

export default settingsMeta;
