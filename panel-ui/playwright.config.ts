import {createHash, X509Certificate} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {defineConfig} from '@playwright/test';

const baseURL = process.env.PANEL_E2E_URL || 'https://127.0.0.1:8443';
const certificate = process.env.PANEL_E2E_CERT;
const args: string[] = [];
if (certificate) {
  const url = new URL(baseURL);
  const namedDomain = process.env.PANEL_E2E_DOMAIN;
  const named = !!namedDomain && url.hostname === namedDomain && /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+test$/.test(namedDomain) && namedDomain.length <= 253;
  if (url.protocol !== 'https:' || (!named && !['127.0.0.1', 'localhost'].includes(url.hostname)) || url.username || url.password) {
    throw new Error('Development certificate pinning is restricted to local HTTPS.');
  }
  if (named) args.push(`--host-resolver-rules=MAP ${url.hostname} 127.0.0.1`);
  // Allow only the installed development certificate's public key in Chromium.
  // The VM smoke tests independently verify its certificate and hostname with curl.
  const publicKey = new X509Certificate(readFileSync(certificate)).publicKey;
  const spki = publicKey.export({type: 'spki', format: 'der'});
  const pin = createHash('sha256').update(spki).digest('base64');
  args.push(`--ignore-certificate-errors-spki-list=${pin}`);
}

export default defineConfig({
  testDir: './e2e',
  use: {
    baseURL,
    browserName: 'chromium',
    ignoreHTTPSErrors: false,
    screenshot: 'off',
    trace: 'off',
    video: 'off',
    launchOptions: {args},
  },
  reporter: 'list',
});
