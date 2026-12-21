import { api } from '@/api/client';

/** The pack's routes, `/api/v1/desk/*` (`packs/desk/routes.py` on the server). */
const BASE = '/api/v1/desk';

export type Side = 'long' | 'short';
export type PlanStatus = 'open' | 'closed' | 'superseded';

/** One setup as `TrackPlan` recorded it; `r_multiples` is the server's, per target. */
export interface DeskSetup {
  label: string;
  side: Side;
  entry_low: number;
  entry_high: number | null;
  trigger: string | null;
  stop: number;
  targets: number[];
  window: string | null;
  kill_if: string | null;
  counter_trend: boolean;
  r_multiples?: number[];
}

export interface DeskEvent {
  when: string;
  title: string;
  action: string | null;
}

export interface DeskPlan {
  plan_id: string;
  workspace_id: string | null;
  thread_id: string | null;
  instrument: string;
  /** The symbol live prices are read by; null when no symbol quotes the plan's venue. */
  quote_symbol: string | null;
  venue: string;
  /** The price on the venue when the plan was written; null for plans recorded before it was kept. */
  reference_price: number | null;
  headline: string;
  bias: string;
  /** `YYYY-MM-DD`, the last day the plan holds. */
  valid_until: string;
  setups: DeskSetup[];
  rules: string[];
  events: DeskEvent[];
  file_path: string | null;
  status: PlanStatus;
  created_at: string;
}

export async function listPlans(status: PlanStatus = 'open'): Promise<DeskPlan[]> {
  const { data } = await api.get(`${BASE}/plans`, { params: { status } });
  return (data as { plans: DeskPlan[] }).plans;
}

export async function setPlanStatus(planId: string, status: 'open' | 'closed'): Promise<DeskPlan> {
  const { data } = await api.patch(`${BASE}/plans/${encodeURIComponent(planId)}`, { status });
  return data as DeskPlan;
}

export async function deletePlan(planId: string): Promise<void> {
  await api.delete(`${BASE}/plans/${encodeURIComponent(planId)}`);
}

/** A live price, as the snapshot route returns it. */
export interface DeskPrice {
  symbol: string;
  price: number | null;
  change_percent: number | null;
}

/**
 * Live prices for the plans' symbols, in one read of the market-data
 * snapshots route. A symbol the feed does not know is simply absent.
 */
export async function fetchPrices(symbols: readonly string[]): Promise<Record<string, DeskPrice>> {
  if (!symbols.length) return {};
  const { data } = await api.get('/api/v1/market-data/snapshots/stocks', { params: { symbols: symbols.join(',') } });
  const rows = ((data as { snapshots?: DeskPrice[] })?.snapshots ?? []).filter((r) => r && typeof r.symbol === 'string');
  return Object.fromEntries(rows.map((r) => [r.symbol.toUpperCase(), r]));
}

export interface ForecastOption {
  label: string;
  probability: number;
}

export type LinkStatus = 'preserved' | 'reversed' | 'contradicted' | 'unverified';

/** What today's evidence said about one remembered link, as the agent recorded it. */
export interface LinkCheck {
  link: string;
  status: LinkStatus;
  evidence: string;
}

/** A probability forecast of a recurring event; scored once `status` is `resolved`. */
export interface DeskForecast {
  forecast_id: string;
  workspace_id: string | null;
  thread_id: string | null;
  series: string;
  instrument: string | null;
  question: string;
  options: ForecastOption[];
  link_checks: LinkCheck[];
  size_support: string;
  rationale: string | null;
  /** `YYYY-MM-DD`, the day the outcome is published. */
  resolves_on: string;
  status: 'open' | 'resolved';
  outcome: string | null;
  actual: string | null;
  /** Mean squared error over the options, 0 best; null until resolved. */
  brier: number | null;
  /** What an even spread over the same options scores. */
  even_brier: number;
  hit: boolean | null;
  resolved_at: string | null;
  created_at: string;
}

export interface MapFactor {
  id: string;
  name: string;
  watch: string;
}

export interface MapLink {
  id: string;
  cause: string;
  effect: string;
  relation: 'raises' | 'lowers';
  mechanism: string;
  holds_when: string;
  fails_when: string;
  source: string;
}

/** What one resolved event taught: its factors and the links between them, with no outcome in it. */
export interface ReasoningMap {
  map_id: string;
  series: string;
  event: string;
  event_date: string;
  factors: MapFactor[];
  links: MapLink[];
  lesson: string | null;
  reopen: string;
  created_at: string;
}

export interface ForecastRecord {
  resolved: number;
  open: number;
  hits: number;
  brier: number | null;
  even_brier: number | null;
}

export interface DeskForecasts {
  record: ForecastRecord;
  forecasts: DeskForecast[];
  maps: ReasoningMap[];
}

export async function listForecasts(): Promise<DeskForecasts> {
  const { data } = await api.get(`${BASE}/forecasts`);
  return data as DeskForecasts;
}

export async function deleteForecast(forecastId: string): Promise<void> {
  await api.delete(`${BASE}/forecasts/${encodeURIComponent(forecastId)}`);
}

export async function deleteMap(mapId: string): Promise<void> {
  await api.delete(`${BASE}/maps/${encodeURIComponent(mapId)}`);
}

/** The central bank decisions and releases the calendar route classifies. */
export const EVENT_CATEGORIES = ['fomc', 'boe', 'ecb', 'boj', 'cpi', 'pce', 'nfp', 'adp'] as const;
export type EventCategory = (typeof EVENT_CATEGORIES)[number];

/** One row of finance's economic calendar (`/api/v1/calendar/economic`). */
export interface EconomicEvent {
  /** `YYYY-MM-DD HH:MM:SS` in UTC, as FMP writes it. */
  date: string;
  country: string;
  event: string;
  currency: string;
  previous: number | null;
  estimate: number | null;
  actual: number | null;
  impact: string | null;
  category: EventCategory | null;
  /** `schedule`: from the publisher's own calendar, with no values. */
  source: 'fmp' | 'schedule';
  /** The publisher gives the day but no clock time. */
  time_tba: boolean;
}

/** The classified events between two days, both `YYYY-MM-DD`; other rows are left on the server. */
export async function listEconomicEvents(from: string, to: string): Promise<EconomicEvent[]> {
  const { data } = await api.get('/api/v1/calendar/economic', {
    params: { from, to, events: EVENT_CATEGORIES.join(',') },
  });
  return (data as { data?: EconomicEvent[] })?.data ?? [];
}

/** How an official stands at this year's meetings; `rotating`: one of the ECB's largest five, four of whom vote each month. */
export type OfficialVote = 'yes' | 'alternate' | 'no' | 'rotating';
export type OfficialItemKind = 'speech' | 'announcement' | 'post';

export interface CentralBank {
  key: string;
  name: string;
  short: string;
  /** The bank's own X account, without the @. */
  x: string;
  speeches: string;
  /** The bank's page the roster was compiled from. */
  roster: string;
  followed: boolean;
}

export interface CentralBankOfficial {
  key: string;
  name: string;
  bank: string;
  role: string;
  /** Null when the roster does not cover this year. */
  vote: OfficialVote | null;
  speeches: string | null;
  site: string | null;
  profile: string | null;
  /** Followed by name; a followed bank covers its officials. */
  followed: boolean;
}

export interface OfficialRoster {
  compiled: string;
  year: number;
  banks: CentralBank[];
  officials: CentralBankOfficial[];
}

export interface OfficialItem {
  item_id: string;
  bank: string;
  /** Null for the bank's own announcement or post. */
  official_key: string | null;
  kind: OfficialItemKind;
  title: string;
  url: string;
  published_at: string;
  summary: string | null;
  found_at: string;
}

export async function listOfficials(): Promise<OfficialRoster> {
  const { data } = await api.get(`${BASE}/officials`);
  return data as OfficialRoster;
}

/** Follow or unfollow an official, or a whole bank, by key. */
export async function setFollow(key: string, follow: boolean): Promise<void> {
  const url = `${BASE}/officials/follows/${encodeURIComponent(key)}`;
  if (follow) await api.put(url);
  else await api.delete(url);
}

export async function listOfficialItems(): Promise<OfficialItem[]> {
  const { data } = await api.get(`${BASE}/officials/items`);
  return (data as { items: OfficialItem[] }).items;
}
