// Draws a brand folder's social.png from its social.html: node scripts/social-card.mjs <brand folder>
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from '@playwright/test';

const folder = path.resolve(process.argv[2]);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1200, height: 630 } });
await page.goto(pathToFileURL(path.join(folder, 'social.html')).href, { waitUntil: 'networkidle' });
await page.evaluate(() => globalThis.document.fonts.ready);
await page.screenshot({ path: path.join(folder, 'social.png') });
await browser.close();
