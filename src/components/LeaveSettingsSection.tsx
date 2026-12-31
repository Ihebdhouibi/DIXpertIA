import { useEffect, useState } from 'react';
import { useT } from '../i18n';
import { useToast } from './ui/feedback';
import { Field, FormAlert, Select } from './ui/Field';
import { getLeaveSettings, updateLeaveSettings } from '../api';
import type { LeaveSettings } from '../types';

export default function LeaveSettingsSection() {
  const t = useT();
  const toast = useToast();
  const [value, setValue] = useState<LeaveSettings['workingDays'] | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    getLeaveSettings()
      .then((s) => setValue(s.workingDays))
      .catch((e: unknown) => setError((e as Error)?.message || t('people.error.generic')));
    }, []);

  const save = async (next: LeaveSettings['workingDays']) => {
    if (saving || next === value) return;
    const previous = value;
    setValue(next);
    setSaving(true);
    setError('');
    try {
      await updateLeaveSettings({ workingDays: next });
      toast(t('people.leaveSettings.saved'));
    } catch (e: unknown) {
      setValue(previous);
      setError((e as Error)?.message || t('people.error.generic'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="flex flex-col gap-4">
      <div>
        <h3 className="text-lg font-semibold text-on-surface">
          {t('people.leaveSettings.title')}
        </h3>
        <p className="text-sm text-on-surface-variant">
          {t('people.leaveSettings.subtitle')}
        </p>
      </div>

      {error && <FormAlert>{error}</FormAlert>}

      <Field
        label={t('people.leaveSettings.workingWeek')}
        hint={t('people.leaveSettings.workingWeekHint')}
        className="max-w-xs"
      >
        {({ id }) => (
          <Select
            id={id}
            value={value ?? ''}
            disabled={saving || value === null}
            onChange={(e) => save(e.target.value as LeaveSettings['workingDays'])}
          >
            <option value="MON_FRI">{t('people.leaveSettings.monFri')}</option>
            <option value="MON_SAT">{t('people.leaveSettings.monSat')}</option>
          </Select>
        )}
      </Field>
    </section>
  );
}
