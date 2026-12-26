// raw-color-ok: modal uses the existing dark dialog palette; converting to
// theme tokens is tracked in #274 (leave UI follow-up)

import { useEffect, useState, type FormEvent } from "react";

type Balance = {
  type: string;
  entitlement: number;
  approvedDays: number;
  pendingDays: number;
  availableDays: number;
  carriedDays: number | null;
  expiredDays: number | null;
};

type Movement = {
  id: number;
  year: number;
  type: string;
  kind: string;
  days: number;
  effectiveDate: string;
  validUntil: string | null;
  reason: string | null;
  createdBy: string | null;
  createdAt: string;
};

// adjust this key to match your existing api.ts / auth code
const getToken = () =>
  localStorage.getItem("access_token") ||
  localStorage.getItem("token") ||
  "";

async function api(path: string, init?: RequestInit) {
  const res = await fetch(path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${getToken()}`,
      ...(init?.headers || {}),
    },
  });

  const text = await res.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }

  if (!res.ok) {
    throw new Error(data?.detail || data?.code || `HTTP ${res.status}`);
  }
  return data;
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
  const currentYear = new Date().getFullYear();
  const [year, setYear] = useState(currentYear);
  const [bal, setBal] = useState<Balance | null>(null);
  const [movements, setMovements] = useState<Movement[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const [form, setForm] = useState({
    year: currentYear,
    days: 1,
    reason: "",
    effectiveDate: "",
  });

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const balances = await api(
        `/api/leaves/balances?year=${year}&employee_id=${employeeId}`
      );
      setBal(
        balances.balances.find((b: Balance) => b.type === "paye") || null
      );

      const rows = await api(
        `/api/employees/${employeeId}/leave-movements?year=${year}`
      );
      setMovements(rows);
    } catch (e: any) {
      setError(e.message);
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
    setError("");
    try {
      await api(`/api/employees/${employeeId}/leave-movements`, {
        method: "POST",
        body: JSON.stringify({
          year: Number(form.year),
          days: Number(form.days),
          reason: form.reason,
          ...(form.effectiveDate
            ? { effectiveDate: form.effectiveDate }
            : {}),
        }),
      });

      await load();
      setForm({ ...form, reason: "" });
    } catch (e: any) {
      setError(e.message);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="w-full max-w-5xl rounded-2xl border border-outline-variant bg-surface-container p-6 text-on-surface">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="text-xl font-bold">
              Leave balance — {employeeName}
            </h2>
            <p className="text-sm text-on-surface-variant">
               Ledger history &amp; manual adjustments
            </p>
          </div>

          <button
            onClick={onClose}
            className="text-on-surface-variant hover:text-on-surface"
            aria-label="Close"
          >
            ✕
          </button>
        </div>

        <div className="mb-4 flex items-center gap-3">
          <label className="text-sm">Year</label>
          <input
            type="number"
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
            className="w-24 rounded-lg border border-outline-variant bg-black/30 px-2 py-1"
          />
        </div>

        {error && (
          <div className="mb-3 rounded-lg border border-error bg-error-container p-2 text-sm text-on-error-container">
            {error}
          </div>
        )}

        {bal && (
          <div className="mb-5 grid grid-cols-2 gap-2 md:grid-cols-6">
            {[
              ["Entitlement", bal.entitlement],
              ["Available", bal.availableDays],
              ["Approved", bal.approvedDays],
              ["Pending", bal.pendingDays],
              ["Carried", bal.carriedDays ?? "—"],
              ["Expired", bal.expiredDays ?? "—"],
            ].map(([label, value]) => (
              <div
                key={label as string}
                className="rounded-lg border border-outline-variant bg-surface-container-high p-3"
              >
                <div className="text-[10px] uppercase tracking-wider text-on-surface-variant">
                  {label}
                </div>
                <div className="text-lg font-semibold">{value as any}</div>
              </div>
            ))}
          </div>
        )}

        <div className="grid gap-5 md:grid-cols-3">
          <div className="md:col-span-2">
            <h3 className="mb-2 font-semibold">Movements</h3>
            <div className="max-h-72 overflow-auto rounded-lg border border-outline-variant">
              <table className="w-full text-sm">
                <thead className="bg-surface-container-high text-on-surface-variant">
                  <tr>
                    <th className="p-2 text-left">Date</th>
                    <th className="p-2 text-left">Kind</th>
                    <th className="p-2 text-right">Days</th>
                    <th className="p-2 text-left">Reason</th>
                    <th className="p-2 text-left">Valid until</th>
                  </tr>
                </thead>
                <tbody>
                  {movements.map((m) => (
                    <tr key={m.id} className="border-t border-outline-variant/60">
                      <td className="p-2">{m.effectiveDate}</td>
                      <td className="p-2">{m.kind}</td>
                      <td
                        className={`p-2 text-right ${
                          m.days < 0 ? "text-error" : "text-success"
                        }`}
                      >
                        {m.days}
                      </td>
                      <td className="p-2 text-on-surface/70">
                        {m.reason || "—"}
                      </td>
                      <td className="p-2 text-on-surface/70">
                        {m.validUntil || "—"}
                      </td>
                    </tr>
                  ))}

                  {movements.length === 0 && (
                    <tr>
                      <td
                        colSpan={5}
                        className="p-4 text-center text-on-surface-variant"
                      >
                        No movements for {year}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <form
            onSubmit={submit}
            className="rounded-lg border border-outline-variant bg-surface-container-high p-4"
          >
            <h3 className="mb-3 font-semibold">Adjust balance</h3>

            <label className="mb-1 block text-xs text-on-surface-variant">Year</label>
            <input
              type="number"
              value={form.year}
              onChange={(e) =>
                setForm({ ...form, year: Number(e.target.value) })
              }
              className="mb-2 w-full rounded-lg border border-outline-variant bg-black/30 px-2 py-1"
            />

            <label className="mb-1 block text-xs text-on-surface-variant">
              Days (+ credit / − debit)
            </label>
            <input
              type="number"
              step="0.5"
              value={form.days}
              onChange={(e) =>
                setForm({ ...form, days: Number(e.target.value) })
              }
              className="mb-2 w-full rounded-lg border border-outline-variant bg-black/30 px-2 py-1"
              required
            />

            <label className="mb-1 block text-xs text-on-surface-variant">
              Reason (required)
            </label>
            <input
              value={form.reason}
              onChange={(e) =>
                setForm({ ...form, reason: e.target.value })
              }
              className="mb-2 w-full rounded-lg border border-outline-variant bg-black/30 px-2 py-1"
              required
            />

            <label className="mb-1 block text-xs text-on-surface-variant">
              Effective date (optional)
            </label>
            <input
              type="date"
              value={form.effectiveDate}
              onChange={(e) =>
                setForm({ ...form, effectiveDate: e.target.value })
              }
              className="mb-3 w-full rounded-lg border border-outline-variant bg-black/30 px-2 py-1"
            />

            <button
              className="w-full rounded-lg bg-primary py-2 font-semibold text-on-primary disabled:opacity-50"
              disabled={loading}
            >
              {loading ? "Saving…" : "Save adjustment"}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
