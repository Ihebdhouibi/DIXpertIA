import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Trash2 } from 'lucide-react';
import { useT } from '../i18n';
import { useConfirm, useToast } from './ui/feedback';
import { Field, FormAlert, Input, Select } from './ui/Field';
import Button from './ui/Button';
import Dialog from './ui/Dialog';
import { Table, THead, TBody, Th, Td, Tr, TableState } from './ui/Table';
import { createPublicHoliday, deletePublicHoliday, listPublicHolidays } from '../api';
import type { PublicHoliday } from '../types';
import { formatDate } from '../format';

export default function PublicHolidaysSection() {
  const t = useT();
  const toast = useToast();
  const confirm = useConfirm();
  const currentYear = new Date().getFullYear();
  const yearOptions = useMemo(
    () => Array.from({ length: 7 }, (_, i) => currentYear - 4 + i),
    [currentYear]
  );

  const [year, setYear] = useState(currentYear);
  const [rows, setRows] = useState<PublicHoliday[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const [addOpen, setAddOpen] = useState(false);
  const [addBusy, setAddBusy] = useState(false);
  const [addError, setAddError] = useState('');
  const [form, setForm] = useState({ day: '', labelFr: '', labelEn: '' });

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      setRows(await listPublicHolidays(year));
    } catch (e: unknown) {
      setError((e as Error)?.message || t('people.error.generic'));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [year]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (addBusy) return;
    setAddError('');
    setAddBusy(true);
    try {
      await createPublicHoliday(form);
      const addedYear = Number(form.day.slice(0, 4));
      setAddOpen(false);
      setForm({ day: '', labelFr: '', labelEn: '' });
      toast(t('people.holidays.created'));
      if (addedYear !== year) {
        setYear(addedYear);
      } else {
        await load();
      }
    } catch (err: unknown) {
      setAddError((err as Error)?.message || t('people.holidays.error'));
    } finally {
      setAddBusy(false);
    }
  };

  const remove = async (row: PublicHoliday) => {
    const ok = await confirm({
      title: t('people.holidays.delete'),
      message: t('people.holidays.deleteConfirm', { day: formatDate(row.day) }),
    });
    if (!ok) return;
    try {
      await deletePublicHoliday(row.id);
      toast(t('people.holidays.deleted'));
      await load();
    } catch (err: unknown) {
      toast((err as Error)?.message || t('people.holidays.error'), 'error');
    }
  };

  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold text-on-surface">
            {t('people.holidays.title')}
          </h3>
          <p className="text-sm text-on-surface-variant">
            {t('people.holidays.subtitle')}
          </p>
        </div>
        <Button size="sm" onClick={() => { setAddError(''); setAddOpen(true); }}>
          {t('people.holidays.add')}
        </Button>
      </div>

      <Field label={t('people.holidays.year')} className="max-w-[10rem]">
        {({ id }) => (
          <Select id={id} value={year} onChange={(e) => setYear(Number(e.target.value))}>
            {yearOptions.map((y) => (
              <option key={y} value={y}>{y}</option>
            ))}
          </Select>
        )}
      </Field>

      {error && <FormAlert>{error}</FormAlert>}

      <Table caption={t('people.holidays.title')}>
        <THead>
          <Th>{t('people.holidays.day')}</Th>
          <Th>{t('people.holidays.labelFr')}</Th>
          <Th>{t('people.holidays.labelEn')}</Th>
          <Th className="text-right">{t('people.col.actions')}</Th>
        </THead>
        <TBody>
          {loading ? (
            <TableState kind="loading" colSpan={4} title={t('people.holidays.loading')} />
          ) : rows.length === 0 ? (
            <TableState kind="empty" colSpan={4} title={t('people.holidays.empty', { year })} />
          ) : (
            rows.map((row) => (
              <Tr key={row.id}>
                <Td numeric>{formatDate(row.day)}</Td>
                <Td>{row.labelFr}</Td>
                <Td>{row.labelEn}</Td>
                <Td className="text-right">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => remove(row)}
                    aria-label={t('people.holidays.delete')}
                  >
                    <Trash2 className="w-4 h-4" />
                  </Button>
                </Td>
              </Tr>
            ))
          )}
        </TBody>
      </Table>

      <Dialog
        open={addOpen}
        onClose={() => setAddOpen(false)}
        title={t('people.holidays.add')}
        size="sm"
        footer={
          <>
            <Button variant="secondary" onClick={() => setAddOpen(false)}>
              {addBusy ? t('people.holidays.saving') : t('people.holidays.save')}
              {t('people.cancel')}
            </Button>
            <Button type="submit" form="add-holiday-form" disabled={addBusy}>
              {addBusy ? t('people.balanceHistory.saving') : t('people.holidays.save') }
            </Button>
          </>
        }
      >
        <form id="add-holiday-form" onSubmit={submit} className="flex flex-col gap-4">
          {addError && <FormAlert>{addError}</FormAlert>}
          <Field label={t('people.holidays.day')}>
            {({ id }) => (
              <Input
                id={id}
                type="date"
                value={form.day}
                onChange={(e) => setForm({ ...form, day: e.target.value })}
                required
              />
            )}
          </Field>
          <Field label={t('people.holidays.labelFr')}>
            {({ id }) => (
              <Input
                id={id}
                value={form.labelFr}
                onChange={(e) => setForm({ ...form, labelFr: e.target.value })}
                required
              />
            )}
          </Field>
          <Field label={t('people.holidays.labelEn')}>
            {({ id }) => (
              <Input
                id={id}
                value={form.labelEn}
                onChange={(e) => setForm({ ...form, labelEn: e.target.value })}
                required
              />
            )}
          </Field>
        </form>
      </Dialog>
    </section>
  );
}
