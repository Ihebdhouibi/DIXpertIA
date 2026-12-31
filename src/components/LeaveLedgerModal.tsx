import { useEffect, useState, type FormEvent } from 'react';
import Dialog from './ui/Dialog';
import Button from './ui/Button';
import { useT} from '../i18n';
import {
  getEmployeeBalances,
  listLeaveMovements,
  createLeaveMovement,
} from '../api';
import type { LeaveBalance, LeaveMovement } from '../types';
import { Field, Select } from './ui/Field';
import { formatDate } from '../format';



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
  const yearOptions = Array.from({ length: 7 }, (_, i) => currentYear - 4 + i);

  const [year, setYear] = useState(currentYear);
  const [bal, setBal] = useState<LeaveBalance | null>(null);
  const [movements, setMovements] = useState<LeaveMovement[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const [form, setForm] = useState({
    year: currentYear,
    days: 1,
    reason: '',
    effectiveDate: '',
  });

  const KIND_LABEL = {
    ACCRUAL: 'people.balanceHistory.kindAccrual',
    CARRY_OVER: 'people.balanceHistory.kindCarryOver',
    ADJUSTMENT: 'people.balanceHistory.kindAdjustment',
    } as const;

  function kindLabel(kind: string, t: (k: any) => string): string {
    switch (kind) {
      case 'ACCRUAL':    return t('people.balanceHistory.kindAccrual');
      case 'CARRY_OVER': return t('people.balanceHistory.kindCarryOver');
      case 'ADJUSTMENT': return t('people.balanceHistory.kindAdjustment');
      default:           return kind;
    }
  }

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const res = await getEmployeeBalances(employeeId, year);
      setBal(res.balances.find((b) => b.type === 'paye') || null);
      const rows = await listLeaveMovements(employeeId, { year });
      setMovements(rows);
    } catch (e: any) {
      setError(e?.message || t('people.error.generic'));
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
    if (saving) return;
    setError('');
    setSaving(true);
    try {
        await createLeaveMovement(employeeId, {
        year: Number(form.year),
        days: Number(form.days),
        reason: form.reason,
        ...(form.effectiveDate ? { effectiveDate: form.effectiveDate } : {}),
        });
        setForm((f) => ({ ...f, reason: '' }));
        await load();
    } catch (e: any) {
        setError(e?.message || t('people.error.generic'));
    } finally {
        setSaving(false);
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
        <Field label={t('people.balanceHistory.year')} className="mb-4 max-w-[10rem]">
        {({ id }) => (
          <Select id={id} value={year} onChange={(e) => setYear(Number(e.target.value))}>
            {yearOptions.map((y) => (
              <option key={y} value={y}>{y}</option>
            ))}
          </Select>
        )}
        </Field>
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
                    <td className="p-2">{formatDate(m.effectiveDate)}</td>
                    <td className="p-2">{kindLabel(m.kind, t)}</td>
                    <td className={`p-2 text-right ${m.days < 0 ? 'text-error' : 'text-primary'}`}>
                      {m.days}
                    </td>
                    <td className="p-2 text-on-surface-variant">{m.reason || '—'}</td>
                    <td className="p-2 text-on-surface-variant">{m.validUntil ? formatDate(m.validUntil) : '—'}</td>                  </tr>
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

          <Field label={t('people.balanceHistory.year')}>
            {({ id }) => (
                <Select
                id={id}
                value={form.year}
                onChange={(e) => setForm({ ...form, year: Number(e.target.value) })}
                >
                {yearOptions.map((y) => (
                    <option key={y} value={y}>{y}</option>
                ))}
                </Select>
            )}
            </Field>

            <Field label={t('people.balanceHistory.days')}>
            {({ id }) => (
                <input
                id={id}
                type="number"
                step="0.5"
                value={form.days}
                onChange={(e) => setForm({ ...form, days: Number(e.target.value) })}
                className="w-full rounded-lg border border-outline-variant bg-surface-container px-2 py-1 text-on-surface"
                required
                />
            )}
            </Field>

            <Field label={t('people.balanceHistory.reason')}>
            {({ id }) => (
                <input
                id={id}
                value={form.reason}
                onChange={(e) => setForm({ ...form, reason: e.target.value })}
                className="w-full rounded-lg border border-outline-variant bg-surface-container px-2 py-1 text-on-surface"
                required
                />
            )}
            </Field>

            <Field label={t('people.balanceHistory.effectiveDate')}>
            {({ id }) => (
                <input
                id={id}
                type="date"
                value={form.effectiveDate}
                onChange={(e) => setForm({ ...form, effectiveDate: e.target.value })}
                className="w-full rounded-lg border border-outline-variant bg-surface-container px-2 py-1 text-on-surface"
                />
            )}
            </Field>

          <Button type="submit" disabled={loading || saving} className="w-full">
            {saving ? t('people.balanceHistory.saving') : t('people.balanceHistory.save')}
          </Button>
        </form>
      </div>
    </Dialog>
  );
}
