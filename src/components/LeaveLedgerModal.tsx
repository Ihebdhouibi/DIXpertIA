// raw-color-ok: modal uses the existing dark dialog palette; converting to
// theme tokens is tracked in #274 (leave UI follow-up)

import { useEffect, useState, type FormEvent } from 'react';
import Dialog from './ui/Dialog';
import Button from './ui/Button';
import { getLocale, useT } from '../i18n';
import {
  getEmployeeBalances,
  listLeaveMovements,
  createLeaveMovement,
} from '../api';
import type { LeaveBalance, LeaveMovement } from '../types';

function fmtDate(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat(getLocale(), {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
  }).format(d);
}

export default function LeaveLedgerModal({
  employeeId,
  employeeName,
  onClose,
}: {
  employeeId: number;
  employeeName: string;
  onClose: () => void;
}) {
  const t = useT();
  const currentYear = new Date().getFullYear();

  const [year, setYear] = useState(currentYear);
  const [bal, setBal] = useState<LeaveBalance | null>(null);
  const [movements, setMovements] = useState<LeaveMovement[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const [form, setForm] = useState({
    year: currentYear,
    days: 1,
    reason: '',
    effectiveDate: '',
  });

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const res = await getEmployeeBalances(employeeId, year);
      setBal(res.balances.find((b) => b.type === 'paye') || null);
      const rows = await listLeaveMovements(employeeId, { year });
      setMovements(rows);
    } catch (e: any) {
      setError(e?.message || 'Error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [employeeId, year]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    try {
      await createLeaveMovement(employeeId, {
        year: Number(form.year),
        days: Number(form.days),
        reason: form.reason,
        ...(form.effectiveDate ? { effectiveDate: form.effectiveDate } : {}),
      });
      await load();
      setForm((f) => ({ ...f, reason: '' }));
    } catch (e: any) {
      setError(e?.message || 'Error');
    }
  };

  const card = (label: string, value: number | null | undefined) => (
    <div
      key={label}
      className="rounded-lg border border-outline-variant bg-surface-container-high p-3"
    >
      <div className="text-[10px] uppercase tracking-wider text-on-surface-variant">
        {label}
      </div>
      <div className="text-lg font-semibold text-on-surface">
        {value == null ? '—' : value}
      </div>
    </div>
  );

  return (
    <Dialog
      open
      onClose={onClose}
      title={t('people.balanceHistory.title', { name: employeeName })}
      description={t('people.balanceHistory.subtitle')}
      size="xl"
    >
      <div className="mb-4 flex items-center gap-3">
        <label className="text-sm text-on-surface-variant">
          {t('people.balanceHistory.year')}
        </label>
        <input
          type="number"
          value={year}
          onChange={(e) => setYear(Number(e.target.value))}
          className="w-24 rounded-lg border border-outline-variant bg-surface-container px-2 py-1 text-on-surface"
        />
      </div>

      {error && (
        <div className="mb-3 rounded-lg border border-error bg-error-container p-2 text-sm text-on-error-container">
          {error}
        </div>
      )}

      {bal && (
        <div className="mb-5 grid grid-cols-2 gap-2 md:grid-cols-6">
          {card(t('people.balanceHistory.entitlement'), bal.entitlement)}
          {card(t('people.balanceHistory.available'), bal.availableDays)}
          {card(t('people.balanceHistory.approved'), bal.approvedDays)}
          {card(t('people.balanceHistory.pending'), bal.pendingDays)}
          {card(t('people.balanceHistory.carried'), bal.carriedDays)}
          {card(t('people.balanceHistory.expired'), bal.expiredDays)}
        </div>
      )}

      <div className="grid gap-5 md:grid-cols-3">
        <div className="md:col-span-2">
          <h3 className="mb-2 font-semibold text-on-surface">
            {t('people.balanceHistory.movements')}
          </h3>
          <div className="max-h-72 overflow-auto rounded-lg border border-outline-variant">
            <table className="w-full text-sm text-on-surface">
              <thead className="bg-surface-container-high text-on-surface-variant">
                <tr>
                  <th className="p-2 text-left">{t('people.balanceHistory.colDate')}</th>
                  <th className="p-2 text-left">{t('people.balanceHistory.colKind')}</th>
                  <th className="p-2 text-right">{t('people.balanceHistory.colDays')}</th>
                  <th className="p-2 text-left">{t('people.col.reason')}</th>
                  <th className="p-2 text-left">{t('people.balanceHistory.colValidUntil')}</th>
                </tr>
              </thead>
              <tbody>
                {movements.map((m) => (
                  <tr key={m.id} className="border-t border-outline-variant">
                    <td className="p-2">{fmtDate(m.effectiveDate)}</td>
                    <td className="p-2">{m.kind}</td>
                    <td className={`p-2 text-right ${m.days < 0 ? 'text-error' : 'text-primary'}`}>
                      {m.days}
                    </td>
                    <td className="p-2 text-on-surface-variant">{m.reason || '—'}</td>
                    <td className="p-2 text-on-surface-variant">{fmtDate(m.validUntil)}</td>
                  </tr>
                ))}
                {movements.length === 0 && (
                  <tr>
                    <td colSpan={5} className="p-4 text-center text-on-surface-variant">
                      {t('people.balanceHistory.noMovements', { year })}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        <form onSubmit={submit} className="rounded-lg border border-outline-variant bg-surface-container-high p-4">
          <h3 className="mb-3 font-semibold text-on-surface">
            {t('people.balanceHistory.adjust')}
          </h3>

          <label className="mb-1 block text-xs text-on-surface-variant">
            {t('people.balanceHistory.year')}
          </label>
          <input
            type="number"
            value={form.year}
            onChange={(e) => setForm({ ...form, year: Number(e.target.value) })}
            className="mb-2 w-full rounded-lg border border-outline-variant bg-surface-container px-2 py-1 text-on-surface"
          />

          <label className="mb-1 block text-xs text-on-surface-variant">
            {t('people.balanceHistory.days')}
          </label>
          <input
            type="number"
            step="0.5"
            value={form.days}
            onChange={(e) => setForm({ ...form, days: Number(e.target.value) })}
            className="mb-2 w-full rounded-lg border border-outline-variant bg-surface-container px-2 py-1 text-on-surface"
            required
          />

          <label className="mb-1 block text-xs text-on-surface-variant">
            {t('people.balanceHistory.reason')}
          </label>
          <input
            value={form.reason}
            onChange={(e) => setForm({ ...form, reason: e.target.value })}
            className="mb-2 w-full rounded-lg border border-outline-variant bg-surface-container px-2 py-1 text-on-surface"
            required
          />

          <label className="mb-1 block text-xs text-on-surface-variant">
            {t('people.balanceHistory.effectiveDate')}
          </label>
          <input
            type="date"
            value={form.effectiveDate}
            onChange={(e) => setForm({ ...form, effectiveDate: e.target.value })}
            className="mb-3 w-full rounded-lg border border-outline-variant bg-surface-container px-2 py-1 text-on-surface"
          />

          <Button type="submit" disabled={loading} className="w-full">
            {loading ? t('people.balanceHistory.saving') : t('people.balanceHistory.save')}
          </Button>
        </form>
      </div>
    </Dialog>
  );
}
