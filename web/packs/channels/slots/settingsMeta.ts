import { Send } from 'lucide-react';
import type { SettingsMetaPart } from '@/packs/slots/settings';

const settingsMeta: SettingsMetaPart = {
  sections: {
    channels: {
      labelKey: 'settings:section.channels',
      descKey: 'settings:definition.channels',
      icon: Send,
      group: 'agent',
      place: { after: 'integrations' },
    },
  },
};

export default settingsMeta;
