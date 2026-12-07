import React, { useEffect, useState } from 'react';
import { formatDateTime } from '../format';
import { useT, type MessageKey } from '../i18n';
import type { Invoice } from '../types';
import { ReviewBadge } from './StatusBadge';
import Button from './ui/Button';
import Dialog from './ui/Dialog';
import { Field, FormAlert, Textarea } from './ui/Field';

const ACTION_LABEL: Record<string, MessageKey> = {
  submitted: 'invoices.review.submitted',
  approved: 'invoices.review.approved',
  rejected: 'invoices.review.rejected',
  flagged: 'invoices.review.flagged',
};

const when = (iso: string) => (iso ? formatDateTime(iso, { year: false }) : '');

export function InvoiceReviewPanel({ invoice }: { invoice: Invoice }) {
  const t = useT();
  const lastFlag = [...invoice.reviews].reverse().find((r) => r.action === 'flagged');

  return (
    <section className="rounded-xl border border-outline-variant bg-surface-container-lowest p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-on-surface">{t('invoices.review.title')}</h3>
        <ReviewBadge status={invoice.reviewStatus} />
      </div>

      {/* La bannière rouge quand le comptable signale une erreur */}
      {invoice.reviewStatus === 'Flagged' && lastFlag && (
        <div role="note" className="mb-4 rounded-lg border border-danger/25 bg-danger-container px-3 py-2.5 text-sm text-danger">
          <p className="font-semibold">{t('invoices.review.flaggedBy', { actor: lastFlag.actor || t('invoices.review.theAccountant') })}</p>
          <p className="mt-1 whitespace-pre-line text-on-surface">{lastFlag.comment}</p>
        </div>
      )}

      {invoice.reviews.length === 0 ? (
        <p className="text-sm text-on-surface-variant">
          {invoice.numero ? t('invoices.review.numberedBefore') : t('invoices.review.notSubmitted')}
        </p>
      ) : (
        <ol className="flex flex-col gap-3 border-l border-outline-variant pl-4">
          {invoice.reviews.map((r, i) => (
            <li key={i} className="text-sm">
              <p className="font-semibold text-on-surface">
                 {ACTION_LABEL[r.action] ? t(ACTION_LABEL[r.action]) : r.action}
              </p>
              <p className="font-mono text-[11px] text-on-surface-variant">
                {when(r.at)}
                {r.actor ? ` · ${r.actor}` : ''}
              </p>
              {r.comment && <p className="mt-1 whitespace-pre-line text-on-surface-variant">{r.comment}</p>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

interface FlagInvoiceDialogProps {
  invoice: Invoice | null;
  onClose: () => void;
  onFlag: (invoice: Invoice, comment: string) => Promise<void>;
}

export function FlagInvoiceDialog({ invoice, onClose, onFlag }: FlagInvoiceDialogProps) {
  const t = useT();
  const [comment, setComment] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (invoice) {
      setComment('');
      setError(null);
    }
  }, [invoice]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!invoice) return;
    if (!comment.trim()) {
      setError(t('invoices.flag.required'));
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onFlag(invoice, comment.trim());
    } catch (err) {
      setError(err instanceof Error ? err.message : t('invoices.flag.failed'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog
      open={invoice !== null}
      onClose={() => { if (!saving) onClose(); }}
      title={t('invoices.flag.title', { ref: invoice?.reference ?? '' })}
      description={t('invoices.flag.description')}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            {t('invoices.cancel')}
          </Button>
          <Button variant="danger" type="submit" form="flag-invoice-form" loading={saving}>
            {t('invoices.flag.action')}
          </Button>
        </>
      }
    >
      <form id="flag-invoice-form" onSubmit={submit} className="flex flex-col gap-4" noValidate>
        {error && <FormAlert>{error}</FormAlert>}
        <Field label={t('invoices.flag.field')}>
          {({ id }) => (
            <Textarea
              id={id}
              rows={4}
              required
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder={t('invoices.flag.placeholder')}
            />
          )}
        </Field>
      </form>
    </Dialog>
  );
}
