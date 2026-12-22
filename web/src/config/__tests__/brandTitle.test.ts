// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';
import { withSocial, withTitle } from '../../../scripts/vite-plugins/brand';

// The plugin's one value import from Vite, which reads browser globals as it loads.
vi.mock('vite', () => ({ searchForWorkspaceRoot: (root: string) => root }));

const HTML = '<head><title>LangAlpha</title></head>';

describe("the page's title from the product name", () => {
  it('is the page as it is without a name', () => {
    expect(withTitle(HTML, undefined)).toBe(HTML);
    expect(withTitle(HTML, '')).toBe(HTML);
  });

  it('takes the name as written, a dollar sign included', () => {
    // A replacement string reads `$&` and `$'` as parts of the match.
    expect(withTitle(HTML, 'Acme $& Co')).toBe('<head><title>Acme $&amp; Co</title></head>');
    expect(withTitle(HTML, "A$'B$$")).toBe("<head><title>A$'B$$</title></head>");
  });

  it('escapes markup in the name', () => {
    expect(withTitle(HTML, 'R&D <Lab>')).toBe('<head><title>R&amp;D &lt;Lab&gt;</title></head>');
  });
});

describe("the page's link preview", () => {
  const card = { origin: 'https://acme.test/app', description: 'Says "hi" & more', alt: 'A card' };
  const html = withSocial(HTML, 'Acme', card, 'abc123');

  it('names the picture by a full address that changes with its content', () => {
    expect(html).toContain('<meta property="og:image" content="https://acme.test/social.png?v=abc123" />');
    expect(html).toContain('<meta name="twitter:card" content="summary_large_image" />');
  });

  it('escapes the words and leaves the title in place', () => {
    expect(html).toContain('<meta property="og:description" content="Says &quot;hi&quot; &amp; more" />');
    expect(html).toContain('<title>LangAlpha</title>');
  });

  it('names no address for the page, which every route shares', () => {
    expect(html).not.toContain('og:url');
  });
});
