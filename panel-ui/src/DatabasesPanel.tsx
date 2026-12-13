import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ConfirmDialog, Feedback, Field, RolePicker, primaryClass, secondaryClass } from './Controls';
import type { Identity } from './identity';
import t from './locales/en.json';

type Account = { user_id: number; login: string; enabled: boolean; max_databases: number; used_databases: number };
type DatabaseRow = { db_name: string; user_id: number; login: string; db_user: string; state: string; created_at: number; size_bytes?: number };

function formatDBSize(bytes?: number): string {
  if (bytes === undefined || bytes < 0) return t.db_size_unavailable;
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}
type CreatedCredentials = { db_name: string; db_user: string; host: string; password: string };

const suffixPattern = /^[a-z0-9][a-z0-9_]{0,19}$/;

export function DatabasesPanel({
  session,
  admin,
  accounts,
  revision,
  onChanged,
}: {
  session: Identity;
  admin: boolean;
  accounts: Account[];
  revision: number;
  onChanged: () => void;
}) {
  const [rows, setRows] = useState<DatabaseRow[]>([]);
  const [pma, setPma] = useState<{ available: boolean; url: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [selectedUser, setSelectedUser] = useState('');
  const [suffix, setSuffix] = useState('');
  const [suffixIssue, setSuffixIssue] = useState('');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState({ error: '', notice: '' });
  const [created, setCreated] = useState<CreatedCredentials | null>(null);
  const [deleteTarget, setDeleteTarget] = useState('');
  const [rotateTarget, setRotateTarget] = useState('');
  const [importTarget, setImportTarget] = useState('');
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [localRev, setLocalRev] = useState(0);

  const enabledAccounts = accounts.filter((a) => a.enabled);
  const activeUser = admin
    ? enabledAccounts.some((a) => String(a.user_id) === selectedUser)
      ? selectedUser
      : ''
    : String(session.user_id);

  const basePath = admin ? '/api/v1/admin/hosting/databases' : '/api/v1/account/databases';

  useEffect(() => {
    const c = new AbortController();
    setLoading(true);
    setLoadError('');
    fetch(basePath, { credentials: 'same-origin', cache: 'no-store', signal: c.signal })
      .then((r) => {
        if (!r.ok) throw Error();
        return r.json() as Promise<{ databases: DatabaseRow[]; phpmyadmin?: { available: boolean; url: string } }>;
      })
      .then((v) => {
        if (!c.signal.aborted) {
          setRows(Array.isArray(v.databases) ? v.databases : []);
          setPma(v.phpmyadmin ?? null);
        }
      })
      .catch(() => {
        if (!c.signal.aborted) setLoadError(t.db_load_error);
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [basePath, revision, localRev]);

  async function createDB(e: FormEvent) {
    e.preventDefault();
    if (busy || !activeUser) return;
    setSuffixIssue('');
    setFeedback({ error: '', notice: '' });
    const clean = suffix.trim();
    if (!suffixPattern.test(clean) || `bc_${activeUser}_${clean}`.length > 32) {
      setSuffixIssue(t.db_suffix_help);
      return;
    }
    setBusy(true);
    try {
      const r = await fetch(`${basePath}/create`, {
        method: 'POST',
        credentials: 'same-origin',
        cache: 'no-store',
        signal: AbortSignal.timeout(30000),
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': session.csrf_token,
        },
        body: JSON.stringify(admin ? { user_id: Number(activeUser), suffix: clean } : { suffix: clean }),
      });
      if (!r.ok) {
        const body = (await r.json().catch(() => ({}))) as { status?: string };
        const err =
          body.status === 'hosting_quota'
            ? t.db_quota_error
            : body.status === 'account_conflict'
            ? t.db_conflict_error
            : body.status === 'mariadb_unavailable'
            ? t.db_unavailable_error
            : r.status === 403 || r.status === 401
            ? t.management_access_denied
            : t.hosting_save_error;
        setFeedback({ error: err, notice: '' });
        return;
      }
      const creds = (await r.json()) as CreatedCredentials;
      setCreated(creds);
      setSuffix('');
      setLocalRev((n) => n + 1);
      onChanged();
    } catch {
      setFeedback({ error: t.db_unavailable_error, notice: '' });
    } finally {
      setBusy(false);
    }
  }

  async function confirmRotate() {
    const target = rotateTarget;
    setRotateTarget('');
    if (!target || busy) return;
    setBusy(true);
    setFeedback({ error: '', notice: '' });
    try {
      const r = await fetch(`${basePath}/rotate`, {
        method: 'POST',
        credentials: 'same-origin',
        cache: 'no-store',
        signal: AbortSignal.timeout(30000),
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf_token },
        body: JSON.stringify({ db_name: target }),
      });
      if (!r.ok) {
        setFeedback({ error: t.db_unavailable_error, notice: '' });
        return;
      }
      const creds = (await r.json()) as CreatedCredentials;
      setCreated(creds);
      setFeedback({ error: '', notice: t.db_rotated_notice });
    } catch {
      setFeedback({ error: t.db_unavailable_error, notice: '' });
    } finally {
      setBusy(false);
    }
  }

  async function exportDB(dbName: string) {
    if (busy) return;
    setBusy(true);
    setFeedback({ error: '', notice: '' });
    try {
      const r = await fetch(`${basePath}/export`, {
        method: 'POST',
        credentials: 'same-origin',
        cache: 'no-store',
        signal: AbortSignal.timeout(65000),
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf_token },
        body: JSON.stringify({ db_name: dbName }),
      });
      if (!r.ok) {
        setFeedback({ error: t.db_export_error, notice: '' });
        return;
      }
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${dbName}.sql`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setFeedback({ error: t.db_export_error, notice: '' });
    } finally {
      setBusy(false);
    }
  }

  function startImport(dbName: string) {
    setImportTarget(dbName);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
      fileInputRef.current.click();
    }
  }

  async function handleImportFile(file: File | undefined) {
    const target = importTarget;
    setImportTarget('');
    if (!file || !target || busy) return;
    if (file.size === 0 || file.size > 16 * 1024 * 1024) {
      setFeedback({ error: t.db_import_too_large, notice: '' });
      return;
    }
    setBusy(true);
    setFeedback({ error: '', notice: '' });
    try {
      const buf = new Uint8Array(await file.arrayBuffer());
      let bin = '';
      for (let i = 0; i < buf.length; i++) bin += String.fromCharCode(buf[i]);
      const r = await fetch(`${basePath}/import`, {
        method: 'POST',
        credentials: 'same-origin',
        cache: 'no-store',
        signal: AbortSignal.timeout(65000),
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf_token },
        body: JSON.stringify({ db_name: target, sql_base64: btoa(bin) }),
      });
      if (!r.ok) {
        setFeedback({ error: t.db_import_error, notice: '' });
        return;
      }
      setLocalRev((n) => n + 1);
      onChanged();
      setFeedback({ error: '', notice: t.db_import_success });
    } catch {
      setFeedback({ error: t.db_import_error, notice: '' });
    } finally {
      setBusy(false);
    }
  }

  async function confirmDelete() {
    const target = deleteTarget;
    setDeleteTarget('');
    if (!target || busy) return;
    setBusy(true);
    setFeedback({ error: '', notice: '' });
    try {
      const r = await fetch(`${basePath}/delete`, {
        method: 'POST',
        credentials: 'same-origin',
        cache: 'no-store',
        signal: AbortSignal.timeout(30000),
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': session.csrf_token,
        },
        body: JSON.stringify({ db_name: target }),
      });
      if (!r.ok) {
        const body = (await r.json().catch(() => ({}))) as { status?: string };
        setFeedback({
          error: body.status === 'mariadb_unavailable' ? t.db_unavailable_error : t.hosting_save_error,
          notice: '',
        });
        return;
      }
      if (created?.db_name === target) setCreated(null);
      setLocalRev((n) => n + 1);
      onChanged();
    } catch {
      setFeedback({ error: t.db_unavailable_error, notice: '' });
    } finally {
      setBusy(false);
    }
  }

  const accountOptions = [
    { value: '', label: t.hosting_layout_choose_account },
    ...enabledAccounts.map((a) => ({
      value: String(a.user_id),
      label: `${a.login} (${a.used_databases}/${a.max_databases})`,
    })),
  ];

  return (
    <section className="mt-6 rounded-xl border border-border bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-semibold">{t.db_title}</h2>
          <p className="mt-1 text-sm text-muted">{t.db_scope}</p>
        </div>
        {pma && (
          <div className="text-xs text-muted">
            {t.db_pma_label}:{' '}
            {pma.available ? (
              <a href={pma.url} target="_blank" rel="noopener noreferrer" className="underline text-ink">
                {t.db_pma_open}
              </a>
            ) : (
              <span>{t.db_pma_unavailable}</span>
            )}
          </div>
        )}
      </div>
      <div className="mt-4 grid gap-5 xl:grid-cols-2">
        <form noValidate onSubmit={createDB} className="space-y-4">
          {admin && (
            <RolePicker
              label={t.hosting_layout_account}
              value={activeUser}
              options={accountOptions}
              onChange={(v) => {
                setSelectedUser(v);
                setFeedback({ error: '', notice: '' });
              }}
              disabled={busy}
            />
          )}
          <Field
            label={activeUser ? `${t.db_suffix} (bc_${activeUser}_${suffix.trim() || 'name'})` : t.db_suffix}
            value={suffix}
            onChange={(v) => {
              setSuffix(v);
              setSuffixIssue('');
              setFeedback({ error: '', notice: '' });
            }}
            error={suffixIssue}
            help={t.db_suffix_help}
            disabled={busy || !activeUser}
          />
          <div>
            <button className={primaryClass} disabled={busy || loading || !activeUser}>
              {t.db_create}
            </button>
            <Feedback {...feedback} />
          </div>
          {created && (
            <div role="status" className="rounded-lg border border-border bg-bg p-4 text-sm space-y-1">
              <p className="font-semibold">{t.db_created_title}</p>
              <p>{t.db_name}: <code className="select-all">{created.db_name}</code></p>
              <p>{t.db_user}: <code className="select-all">{created.db_user}</code></p>
              <p>{t.db_host}: <code className="select-all">{created.host}</code></p>
              <p>{t.db_password}: <code className="select-all break-all">{created.password}</code></p>
              <div className="pt-2">
                <button type="button" className={secondaryClass} onClick={() => setCreated(null)}>
                  {t.db_dismiss}
                </button>
              </div>
            </div>
          )}
        </form>
        <div className="overflow-x-auto">
          <Feedback error={loadError} />
          {loading && <p role="status" className="text-sm text-muted">{t.sites_loading}</p>}
          {!loading && rows.length === 0 && <p className="text-sm text-muted">{t.db_empty}</p>}
          {rows.length > 0 && (
            <table className="w-full text-sm">
              <thead className="text-muted">
                <tr>
                  {[t.db_name, t.db_user, t.db_size, t.hosting_state, ...(admin ? [t.hosting_owner] : []), t.hosting_actions].map((h) => (
                    <th key={h} scope="col" className="p-3 text-start">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.db_name} className="border-t border-border">
                    <td className="p-3 break-all">{r.db_name}</td>
                    <td className="p-3 break-all text-muted">{r.db_user}</td>
                    <td className="p-3 text-muted">{formatDBSize(r.size_bytes)}</td>
                    <td className="p-3 text-muted">{r.state}</td>
                    {admin && <td className="p-3">{r.login}</td>}
                    <td className="p-3">
                      <div className="flex flex-wrap gap-2">
                        {r.state === 'active' && (
                          <>
                            <button type="button" className={secondaryClass} disabled={busy} onClick={() => setRotateTarget(r.db_name)}>{t.db_rotate}</button>
                            <button type="button" className={secondaryClass} disabled={busy} onClick={() => void exportDB(r.db_name)}>{t.db_export}</button>
                            <button type="button" className={secondaryClass} disabled={busy} onClick={() => startImport(r.db_name)}>{t.db_import}</button>
                          </>
                        )}
                        <button
                          type="button"
                          className={secondaryClass}
                          disabled={busy}
                          onClick={() => setDeleteTarget(r.db_name)}
                        >
                          {t.db_delete}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
      <input
        ref={fileInputRef}
        type="file"
        accept=".sql,text/plain,application/sql"
        className="hidden"
        onChange={(e) => void handleImportFile(e.target.files?.[0])}
      />
      {deleteTarget && (
        <ConfirmDialog
          title={t.db_delete}
          onConfirm={() => void confirmDelete()}
          onCancel={() => setDeleteTarget('')}
        >
          {t.db_delete_confirm} {deleteTarget}?
        </ConfirmDialog>
      )}
      {rotateTarget && (
        <ConfirmDialog
          title={t.db_rotate}
          onConfirm={() => void confirmRotate()}
          onCancel={() => setRotateTarget('')}
        >
          {t.db_rotate_confirm} {rotateTarget}?
        </ConfirmDialog>
      )}
    </section>
  );
}

export function DatabasesPage({ session }: { session: Identity }) {
  const admin = session.role === 'admin';
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');

  useEffect(() => {
    const c = new AbortController();
    setLoading(true);
    setLoadError('');
    fetch(admin ? '/api/v1/admin/hosting' : '/api/v1/account/sites', {
      credentials: 'same-origin',
      cache: 'no-store',
      signal: c.signal,
    })
      .then((r) => {
        if (!r.ok) throw Error();
        return r.json() as Promise<{ accounts?: Account[] }>;
      })
      .then((v) => {
        if (!c.signal.aborted) {
          setAccounts(Array.isArray(v.accounts) ? v.accounts : []);
        }
      })
      .catch(() => {
        if (!c.signal.aborted) setLoadError(t.hosting_load_error);
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [admin, revision, session.user_id]);

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">{t.databases}</h1>
          <p className="mt-2 text-sm text-muted">{t.databases_page_scope}</p>
        </div>
        <button type="button" className={secondaryClass} disabled={loading} onClick={() => setRevision((n) => n + 1)}>
          {t.sites_refresh}
        </button>
      </div>
      <div className="mt-4">
        <Feedback error={loadError} />
        {loading && <p role="status" className="text-sm text-muted">{t.sites_loading}</p>}
      </div>
      {!loading && !loadError && (!admin && accounts.length === 0 ? (
        <section className="mt-6 rounded-xl border border-border bg-surface p-5">
          <p className="text-sm text-muted">{t.hosting_no_account}</p>
        </section>
      ) : (
        <DatabasesPanel
          session={session}
          admin={admin}
          accounts={accounts}
          revision={revision}
          onChanged={() => setRevision((n) => n + 1)}
        />
      ))}
    </>
  );
}
