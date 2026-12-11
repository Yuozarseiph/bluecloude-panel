import { useEffect, useState, type FormEvent } from 'react';
import { Field, Feedback, RolePicker, primaryClass, secondaryClass } from './Controls';
import { defaultHostingRoots, validateHostingLayout } from './hostingLayout';
import type { Identity } from './identity';
import t from './locales/en.json';

type Account = { user_id: number; login: string; enabled: boolean; used_sites: number };
type Owner = { domain: string; user_id: number; login: string };
type LayoutResponse = {
  user_id: number;
  linux_name: string;
  home: string;
  primary_domain: string;
  relative_roots: Record<string, string>;
};

export function HostingLayoutPanel({
  session,
  accounts,
  owners,
  revision,
}: {
  session: Identity;
  accounts: Account[];
  owners: Owner[];
  revision: number;
}) {
  const eligible = accounts.filter((a) => a.enabled && owners.some((o) => o.user_id === a.user_id));
  const [selectedUser, setSelectedUser] = useState('');
  const [primary, setPrimary] = useState('');
  const [roots, setRoots] = useState<Record<string, string>>({});
  const [homePath, setHomePath] = useState('');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState({ error: '', notice: '' });

  const activeUser = eligible.some((a) => String(a.user_id) === selectedUser) ? selectedUser : '';
  const ownedDomains = activeUser
    ? owners
        .filter((o) => String(o.user_id) === activeUser)
        .map((o) => o.domain)
        .sort()
    : [];

  useEffect(() => {
    if (!activeUser || ownedDomains.length === 0) {
      setPrimary('');
      setRoots({});
      setHomePath('');
      setFeedback({ error: '', notice: '' });
      return;
    }
    const c = new AbortController();
    setLoading(true);
    setFeedback({ error: '', notice: '' });
    fetch(`/api/v1/admin/hosting/layout?user_id=${encodeURIComponent(activeUser)}`, {
      credentials: 'same-origin',
      cache: 'no-store',
      signal: c.signal,
    })
      .then(async (r) => {
        if (r.status === 404) {
          const fallbackPrimary = ownedDomains[0];
          setPrimary(fallbackPrimary);
          setRoots(defaultHostingRoots(ownedDomains, fallbackPrimary));
          setHomePath(`/home/bcacct-${activeUser}`);
          return;
        }
        if (!r.ok) throw Error();
        const layout = (await r.json()) as LayoutResponse;
        if (c.signal.aborted) return;
        const p = ownedDomains.includes(layout.primary_domain) ? layout.primary_domain : ownedDomains[0];
        const merged = defaultHostingRoots(ownedDomains, p);
        for (const d of ownedDomains) {
          if (layout.relative_roots?.[d]) merged[d] = layout.relative_roots[d];
        }
        setPrimary(p);
        setRoots(merged);
        setHomePath(layout.home || `/home/bcacct-${activeUser}`);
      })
      .catch(() => {
        if (!c.signal.aborted) setFeedback({ error: t.hosting_load_error, notice: '' });
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [activeUser, revision, ownedDomains.join(',')]);

  function onPrimaryChange(next: string) {
    setPrimary(next);
    setRoots(defaultHostingRoots(ownedDomains, next));
    setFeedback({ error: '', notice: '' });
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!activeUser || saving || loading) return;
    setFeedback({ error: '', notice: '' });
    const issue = validateHostingLayout(ownedDomains, primary, roots);
    if (issue) {
      const msg =
        issue === 'invalid_primary'
          ? t.hosting_layout_invalid_primary
          : issue === 'duplicate_root'
          ? t.hosting_layout_duplicate_root
          : issue === 'nested_root'
          ? t.hosting_layout_nested_root
          : t.hosting_layout_invalid_root;
      setFeedback({ error: msg, notice: '' });
      return;
    }
    setSaving(true);
    try {
      const r = await fetch('/api/v1/admin/hosting/layout', {
        method: 'POST',
        credentials: 'same-origin',
        cache: 'no-store',
        signal: AbortSignal.timeout(10000),
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': session.csrf_token,
        },
        body: JSON.stringify({
          user_id: Number(activeUser),
          primary_domain: primary,
          relative_roots: Object.fromEntries(ownedDomains.map((d) => [d, (roots[d] ?? '').trim()])),
        }),
      });
      if (!r.ok) {
        const body = (await r.json().catch(() => ({}))) as { status?: string };
        const err =
          r.status === 403 || r.status === 401
            ? t.management_access_denied
            : body.status === 'account_conflict'
            ? t.hosting_disabled
            : t.hosting_save_error;
        setFeedback({ error: err, notice: '' });
        return;
      }
      const saved = (await r.json()) as LayoutResponse;
      setPrimary(saved.primary_domain);
      setRoots(saved.relative_roots);
      setHomePath(saved.home);
      setFeedback({ error: '', notice: t.hosting_layout_saved });
    } catch {
      setFeedback({ error: t.hosting_save_error, notice: '' });
    } finally {
      setSaving(false);
    }
  }

  const accountOptions = [
    { value: '', label: t.hosting_layout_choose_account },
    ...eligible.map((a) => ({ value: String(a.user_id), label: `${a.login} (${a.used_sites})` })),
  ];
  const primaryOptions = ownedDomains.map((d) => ({ value: d, label: d }));

  return (
    <section className="mt-6 rounded-xl border border-border bg-surface p-5">
      <h2 className="font-semibold">{t.hosting_layout_title}</h2>
      <p className="mt-1 text-sm text-muted">{t.hosting_layout_scope}</p>
      {eligible.length === 0 ? (
        <p className="mt-4 text-sm text-muted">{t.hosting_layout_empty}</p>
      ) : (
        <form noValidate onSubmit={save} className="mt-4 space-y-4">
          <div className="grid gap-4 xl:grid-cols-2">
            <RolePicker
              label={t.hosting_layout_account}
              value={activeUser}
              options={accountOptions}
              onChange={setSelectedUser}
              disabled={saving}
            />
            {activeUser && primaryOptions.length > 0 && (
              <RolePicker
                label={t.hosting_layout_primary}
                value={primary}
                options={primaryOptions}
                onChange={onPrimaryChange}
                disabled={saving || loading}
              />
            )}
          </div>
          {loading && (
            <p role="status" className="text-sm text-muted">
              {t.hosting_layout_loading}
            </p>
          )}
          {activeUser && !loading && ownedDomains.length > 0 && (
            <>
              <div className="grid gap-4 xl:grid-cols-2">
                {ownedDomains.map((d) => (
                  <Field
                    key={d}
                    label={`${d} (${homePath}/)`}
                    value={roots[d] ?? ''}
                    onChange={(v) => {
                      setRoots((prev) => ({ ...prev, [d]: v }));
                      setFeedback({ error: '', notice: '' });
                    }}
                    help={t.hosting_layout_root_help}
                    disabled={saving}
                  />
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <button className={primaryClass} disabled={saving || loading}>
                  {t.hosting_layout_save}
                </button>
                <button
                  type="button"
                  className={secondaryClass}
                  disabled={saving || loading}
                  onClick={() => {
                    setRoots(defaultHostingRoots(ownedDomains, primary));
                    setFeedback({ error: '', notice: '' });
                  }}
                >
                  {t.hosting_layout_reset}
                </button>
              </div>
            </>
          )}
          <Feedback {...feedback} />
        </form>
      )}
    </section>
  );
}
