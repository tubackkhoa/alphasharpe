import { Trans, useTranslation } from 'react-i18next';
import { BookOpenText, Code2, Route } from 'lucide-react';
import { useNow } from '@/hooks/useNow';
import ExchangeBoard from './ExchangeBoard';
import './landing.css';

const PILLARS = [
  { key: 'research', Icon: BookOpenText },
  { key: 'analysis', Icon: Code2 },
  { key: 'trading', Icon: Route },
] as const;

/** The sign-in page's visual: the pitch, then the world's exchanges as they trade. */
export default function Landing() {
  const { t } = useTranslation();
  const now = useNow(1000);

  return (
    <div className="as-landing__visual">
      <header className="as-landing__hero">
        <p className="as-landing__eyebrow">
          <span className="as-landing__live" aria-hidden="true" />
          {t('landing.eyebrow')}
        </p>
        <h2 className="as-landing__title">
          <Trans i18nKey="landing.title" components={{ 1: <span className="as-landing__title-accent" /> }} />
        </h2>
        <p className="as-landing__subtitle">{t('landing.subtitle')}</p>
        <ul className="as-landing__pillars">
          {PILLARS.map(({ key, Icon }) => (
            <li key={key} className="as-landing__pillar">
              <Icon className="as-landing__pillar-icon" aria-hidden="true" />
              <span className="as-landing__pillar-title">{t(`landing.pillars.${key}.title`)}</span>
              <span className="as-landing__pillar-body">{t(`landing.pillars.${key}.body`)}</span>
            </li>
          ))}
        </ul>
      </header>
      <ExchangeBoard now={now} />
    </div>
  );
}
