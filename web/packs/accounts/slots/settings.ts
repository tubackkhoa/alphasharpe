import type { SettingsPart } from '@/packs/slots/settings';
import { PlanPanel } from '@/pages/Settings/panels/PlanPanel';

const settings: SettingsPart = {
  panels: { accountPlan: PlanPanel },
};

export default settings;
