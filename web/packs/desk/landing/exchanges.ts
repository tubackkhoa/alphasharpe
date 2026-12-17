/**
 * The world's 30 largest stock exchanges by the market cap of their domestic
 * listings (USD trillions, approximate: WFE monthly statistics for the leaders,
 * public estimates for the rest). `calendar` names the trading calendar the
 * exchange keeps, which several exchanges share (Nasdaq and NYSE, Shanghai and
 * Shenzhen, BSE and NSE).
 */
export interface Exchange {
  mic: string;
  name: string;
  city: string;
  /** ISO 3166 alpha-2. */
  country: string;
  calendar: string;
  capUsdT: number;
}

export const EXCHANGES: readonly Exchange[] = [
  { mic: 'XNAS', name: 'Nasdaq', city: 'New York', country: 'US', calendar: 'XNYS', capUsdT: 42.7 },
  { mic: 'XNYS', name: 'New York Stock Exchange', city: 'New York', country: 'US', calendar: 'XNYS', capUsdT: 33.2 },
  { mic: 'XSHG', name: 'Shanghai Stock Exchange', city: 'Shanghai', country: 'CN', calendar: 'XSHG', capUsdT: 10.6 },
  { mic: 'XTKS', name: 'Japan Exchange Group', city: 'Tokyo', country: 'JP', calendar: 'XTKS', capUsdT: 8.5 },
  { mic: 'XPAR', name: 'Euronext', city: 'Paris', country: 'EU', calendar: 'XPAR', capUsdT: 7.9 },
  { mic: 'XSHE', name: 'Shenzhen Stock Exchange', city: 'Shenzhen', country: 'CN', calendar: 'XSHG', capUsdT: 5.5 },
  { mic: 'XHKG', name: 'Hong Kong Exchanges', city: 'Hong Kong', country: 'HK', calendar: 'XHKG', capUsdT: 5.4 },
  { mic: 'XBOM', name: 'BSE', city: 'Mumbai', country: 'IN', calendar: 'XBOM', capUsdT: 5.0 },
  { mic: 'XNSE', name: 'National Stock Exchange of India', city: 'Mumbai', country: 'IN', calendar: 'XBOM', capUsdT: 4.9 },
  { mic: 'XTSE', name: 'TMX Group', city: 'Toronto', country: 'CA', calendar: 'XTSE', capUsdT: 4.0 },
  { mic: 'XKRX', name: 'Korea Exchange', city: 'Seoul', country: 'KR', calendar: 'XKRX', capUsdT: 3.4 },
  { mic: 'XTAI', name: 'Taiwan Stock Exchange', city: 'Taipei', country: 'TW', calendar: 'XTAI', capUsdT: 3.3 },
  { mic: 'XLON', name: 'London Stock Exchange', city: 'London', country: 'GB', calendar: 'XLON', capUsdT: 3.3 },
  { mic: 'XSAU', name: 'Saudi Exchange', city: 'Riyadh', country: 'SA', calendar: 'XSAU', capUsdT: 2.6 },
  { mic: 'XETR', name: 'Deutsche Börse', city: 'Frankfurt', country: 'DE', calendar: 'XETR', capUsdT: 2.6 },
  { mic: 'XSWX', name: 'SIX Swiss Exchange', city: 'Zurich', country: 'CH', calendar: 'XSWX', capUsdT: 2.1 },
  { mic: 'XSTO', name: 'Nasdaq Nordic & Baltic', city: 'Stockholm', country: 'SE', calendar: 'XSTO', capUsdT: 2.0 },
  { mic: 'XASX', name: 'ASX', city: 'Sydney', country: 'AU', calendar: 'XASX', capUsdT: 1.9 },
  { mic: 'XJSE', name: 'Johannesburg Stock Exchange', city: 'Johannesburg', country: 'ZA', calendar: 'XJSE', capUsdT: 1.4 },
  { mic: 'XMAD', name: 'BME Spanish Exchanges', city: 'Madrid', country: 'ES', calendar: 'XMAD', capUsdT: 0.95 },
  { mic: 'BVMF', name: 'B3', city: 'São Paulo', country: 'BR', calendar: 'BVMF', capUsdT: 0.92 },
  { mic: 'XADS', name: 'Abu Dhabi Securities Exchange', city: 'Abu Dhabi', country: 'AE', calendar: 'XADS', capUsdT: 0.85 },
  { mic: 'XIDX', name: 'Indonesia Stock Exchange', city: 'Jakarta', country: 'ID', calendar: 'XIDX', capUsdT: 0.82 },
  { mic: 'XSES', name: 'Singapore Exchange', city: 'Singapore', country: 'SG', calendar: 'XSES', capUsdT: 0.7 },
  { mic: 'XMEX', name: 'Bolsa Mexicana de Valores', city: 'Mexico City', country: 'MX', calendar: 'XMEX', capUsdT: 0.5 },
  { mic: 'XKLS', name: 'Bursa Malaysia', city: 'Kuala Lumpur', country: 'MY', calendar: 'XKLS', capUsdT: 0.45 },
  { mic: 'XBKK', name: 'Stock Exchange of Thailand', city: 'Bangkok', country: 'TH', calendar: 'XBKK', capUsdT: 0.44 },
  { mic: 'XTAE', name: 'Tel Aviv Stock Exchange', city: 'Tel Aviv', country: 'IL', calendar: 'XTAE', capUsdT: 0.4 },
  { mic: 'XIST', name: 'Borsa Istanbul', city: 'Istanbul', country: 'TR', calendar: 'XIST', capUsdT: 0.38 },
  { mic: 'XWAR', name: 'Warsaw Stock Exchange', city: 'Warsaw', country: 'PL', calendar: 'XWAR', capUsdT: 0.35 },
];
