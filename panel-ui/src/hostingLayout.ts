const segmentPattern = /^[a-z0-9][a-z0-9._-]{0,62}[a-z0-9]$|^[a-z0-9]$/;

export function validHostingRoot(root: string): boolean {
  if (!root || root.length > 240) return false;
  const segments = root.split('/');
  if (segments.length > 8) return false;
  return segments.every((s) => segmentPattern.test(s));
}

export function defaultHostingRoots(domains: string[], primary: string): Record<string, string> {
  const roots: Record<string, string> = {};
  for (const domain of domains) {
    roots[domain] = domain === primary ? 'public_html' : domain;
  }
  return roots;
}

export function validateHostingLayout(
  domains: string[],
  primary: string,
  roots: Record<string, string>
): 'invalid_primary' | 'invalid_root' | 'duplicate_root' | 'nested_root' | '' {
  if (!primary || !domains.includes(primary)) return 'invalid_primary';
  const values: string[] = [];
  for (const domain of domains) {
    const root = (roots[domain] ?? '').trim();
    if (!validHostingRoot(root)) return 'invalid_root';
    values.push(root);
  }
  values.sort();
  for (let i = 0; i < values.length; i++) {
    if (i + 1 < values.length && values[i + 1] === values[i]) return 'duplicate_root';
    const prefix = values[i] + '/';
    for (let j = i + 1; j < values.length; j++) {
      if (values[j].startsWith(prefix)) return 'nested_root';
      if (values[j] > prefix + '\uffff') break;
    }
  }
  return '';
}
