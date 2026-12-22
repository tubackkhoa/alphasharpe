/**
 * The product's name as a person reads it. A variant built on this app names
 * itself with `VITE_BRAND_NAME`; copy reaches it as `{{brand}}`, which
 * `src/i18n.ts` fills in for every string. Identifiers keep their own spelling
 * whatever the name is (`langalpha://` links, storage and cookie keys, the
 * `la:` bridge), since stored data and other programs depend on them.
 */
export const BRAND_NAME: string = import.meta.env.VITE_BRAND_NAME || 'LangAlpha';

/**
 * What the product calls the agent in Home, the one that answers across
 * workspaces and hands work to their analysts: the build's copy of the
 * server's `product.home_agent`. Copy reaches it as `{{homeAgent}}`.
 */
export const HOME_AGENT_NAME: string = import.meta.env.VITE_HOME_AGENT_NAME || 'Chief of Staff';

/** The name as names spell it: lowercase, its words joined by hyphens. */
const BRAND_SLUG = BRAND_NAME.toLowerCase()
  .replace(/[^a-z0-9]+/g, '-')
  .replace(/^-+|-+$/g, '');
const OWN_PREFIX = /^langalpha(?=[-_])/;

/**
 * A plugin's, skill's or server's name as a person reads it. The ones the app
 * ships may be named for the product (`langalpha-doc`), and
 * those names are identifiers: stored settings, the agent's prompts and paths
 * on every computer use them. So a product with its own name shows that name
 * in their place, and every request still sends the name as it is.
 */
export function shownName(name: string): string {
  if (!BRAND_SLUG || BRAND_SLUG === 'langalpha') return name;
  return name.replace(OWN_PREFIX, BRAND_SLUG);
}
