import type { SettingsPart } from '@/packs/slots/settings';
import { PlanPanel } from '@/pages/Settings/panels/PlanPanel';
import { OrganizationPanel } from '../OrganizationPanel';

const settings: SettingsPart = {
  panels: { accountPlan: PlanPanel, organization: OrganizationPanel },
};

export default settings;
