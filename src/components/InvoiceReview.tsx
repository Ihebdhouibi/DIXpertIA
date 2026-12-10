import React, { useEffect, useState } from 'react';
import { invoices as invoicesApi, type InvoiceHistoryEvent } from '../api';
import { formatDateTime } from '../format';
import { useT, type MessageKey } from '../i18n';
import type { Invoice } from '../types';
import { ReviewBadge } from './StatusBadge';
import Button from './ui/Button';
import Dialog from './ui/Dialog';
import { Field, FormAlert, Textarea } from './ui/Field';

/**
 * Invoice review (#265): the admin validates and numbers, the accountant
 * reviews after issue. This panel shows the history (audit_events) and the
 * flag dialog for the accountant.
 */

const HISTORY_LABEL: Record<string, MessageKey> = {
  'invoice.created': 'invoices.review.created',
  'invoice.updated': 'invoices.review.updated',
  'invoice.validated': 'invoices.review.validated',
  'invoice.sent': 'invoices.review.sent',
  'invoice.flagged': 'invoices.review.flagged',
  'invoice.flag_handled': 'invoices.review.flagHandled',
};

const when = (iso: string) => (iso ? formatDateTime(iso, { year: false }) : '');

export function InvoiceReviewPanel({ invoice }: { invoice: Invoice }) {
  const t = useT();
  const [events, setEvents] = useState<InvoiceHistoryEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Reload on any change to the invoice
  useEffect(() => {
    let live = true;
    setError(null);
    invoicesApi
      .history(invoice.id)
      .then((rows) => live && setEvents(rows))
      .catch((e) => live && setError(e instanceof Error ? e.message : 'error'));
    return () => { live = false; };
  }, [invoice.id, invoice.status, invoice.reviewStatus, invoice.hasOpenFlag]);

  return (
    <section className="rounded-xl border border-outline-variant bg-surface-container-lowest p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-on-surface">{t('invoices.review.title')}</h3>
        <ReviewBadge status={invoice.reviewStatus} />
      </div>

      {invoice.hasOpenFlag && (
        <div role="note" className="mb-4 rounded-lg border border-danger/25 bg-danger-container px-3 py-2.5 text-sm text-danger">
          <p className="font-semibold">{t('invoices.review.flagOpen')}</p>
          <p className="mt-1 text-on-surface">{t('invoices.review.flagOpenHint')}</p>
        </div>
      )}

      {error ? (
        <p role="alert" className="text-sm text-danger">{error}</p>
      ) : events === null ? (
        <p className="text-sm text-on-surface-variant">{t('invoices.review.loading')}</p>
      ) : events.length === 0 ? (
        <p className="text-sm text-on-surface-variant">{t('invoices.review.empty')}</p>
      ) : (
        <ol className="flex flex-col gap-3 border-l border-outline-variant pl-4">
          {events.map((e) => (
            <li key={e.id} className="text-sm">
              <p className="font-semibold text-on-surface">
                {HISTORY_LABEL[e.action] ? t(HISTORY_LABEL[e.action]) : e.label}
              </p>
              <p className="font-mono text-[11px] text-on-surface-variant">
                {when(e.occurredAt)} · {e.actorName}
                {e.actorRole ? ` (${e.actorRole})` : ''}
              </p>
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

/** The accountant flags an issued invoice, with a mandatory comment. */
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
