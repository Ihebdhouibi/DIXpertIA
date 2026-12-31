/**
 * The single place the frontend talks to the API (#65).
 *
 * Before this, five endpoints were called by hand and every other screen read
 * mock data out of `localStorage`. That meant business data was neither shared
 * between users nor durable: an invoice the admin created was invisible to the
 * accountant, "delete user" only changed the browser, and clearing site data
 * reset the company's books to a fixture.
 *
 * Everything goes through `request` so that authentication, error handling and
 * the 401 path are written once rather than per call site.
 */
import { getLocale, t, type Locale } from './i18n';
import { Client, Employee, Invoice, LeaveBalance, LeaveRequest, Payslip, PublicHoliday, PublicHolidayCreate, LeaveSettings, User } from './types';

import type {
  LeaveBalancesResponse,
  LeaveMovement,
  LeaveMovementCreate,
  LeaveRequestInput,
} from './types';

// balance for a specific employee (admin screen)
export function getEmployeeBalances(employeeId: number, year: number) {
  const params = new URLSearchParams({
    year: String(year),
    employee_id: String(employeeId),
  });
  return request<LeaveBalancesResponse>(`/api/leaves/balances?${params}`);
}

export function listLeaveMovements(
  employeeId: number,
  params?: { year?: number; kind?: string }
) {
  const q = new URLSearchParams();
  if (params?.year) q.set('year', String(params.year));
  if (params?.kind) q.set('kind', params.kind);
  const qs = q.toString();
  return request<LeaveMovement[]>(
    `/api/employees/${employeeId}/leave-movements${qs ? `?${qs}` : ''}`
  );
}

export function createLeaveMovement(
  employeeId: number,
  body: LeaveMovementCreate
) {
  return request<LeaveMovement>(`/api/employees/${employeeId}/leave-movements`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function updateEmployee(
  employeeId: number,
  body: { leftOn?: string | null; annualEntitlementDays?: number; jobTitle?: string }
) {
  return request<Employee>(`/api/employees/${employeeId}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

/** The localStorage key of the session token, shared by every tab of the browser. */
export const TOKEN_KEY = 'token';

/**
 * The token kept in the browser, or undefined when storage is blocked
 * (private mode, blocked site data).
 */
export function storedToken(): string | null | undefined {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return undefined;
  }
}

// The token of the session THIS tab shows (#238). localStorage is shared by
// every tab, but each tab's screen belongs to one user: when another tab
// signs out or signs in as someone else, the stored token changes under this
// tab. Requests carry this tab's own token, never another tab's.
let tabToken: string | null = storedToken() ?? null;

export function getToken(): string | null {
  return tabToken;
}

export function setToken(token: string | null) {
  tabToken = token;
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    // Storage blocked: the session lives in this tab's memory until a reload.
  }
}

/** Make the token another tab stored this tab's own, before asking who it belongs to. */
export function adoptStoredToken() {
  const stored = storedToken();
  if (stored !== undefined) tabToken = stored;
}

/** Called when another tab changed the session, so the app can follow it (#238). */
let onSessionChanged: () => void = () => {};
export function setSessionChangedHandler(handler: () => void) {
  onSessionChanged = handler;
}

/** Thrown for any non-2xx response, carrying what the API said went wrong. */
export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = 'ApiError';
  }
}

/** Called when the API rejects our token, so the app can return to the login screen. */
let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(handler: () => void) {
  onUnauthorized = handler;
}

/** Sends an authenticated request and turns a refusal into an ApiError. */
async function send(path: string, init: RequestInit = {}): Promise<Response> {
  const token = getToken();
  // Another tab signed out, or in as someone else, and this tab has not
  // caught up yet (#238): sending would act for a user this screen does not
  // show, or with no session at all. The app follows the change instead.
  const stored = storedToken();
  if (token && stored !== undefined && stored !== token) {
    onSessionChanged();
    throw new ApiError(401, t('common.sessionChangedElsewhere'));
  }
  const res = await fetch(path, {
    ...init,
    headers: {
      // The language showing (#135): the API answers its errors, dates and
      // notifications in it. Not the browser's own languages, which can differ
      // from the one chosen with the toggle.
      'Accept-Language': getLocale(),
      ...(init.body ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init.headers || {}),
    },
  });

  // Only a request that carried a token can have an expired session. A 401
  // without one is a refusal of its own, e.g. a wrong password at sign-in,
  // which used to read "Your session has expired" (#116).
  if (res.status === 401 && token) {
    // The token is gone or expired. Clearing it stops every subsequent call
    // retrying with a credential the server has already refused - but only
    // this tab's (#238): if another tab stored a newer token while this
    // request was in flight (a password change revokes the older sessions),
    // removing the shared one would sign that tab out. The app then follows
    // the newer session instead of ending it.
    const stored = storedToken();
    const replaced = !!stored && stored !== token;
    if (replaced) tabToken = null;
    else setToken(null);
    onUnauthorized();
    throw new ApiError(401, t(replaced ? 'common.sessionChangedElsewhere' : 'common.sessionExpired'));
  }

  if (!res.ok) {
    throw new ApiError(res.status, await readError(res));
  }
  return res;
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  onResponse?: (res: Response) => void,
): Promise<T> {
  const res = await send(path, init);
  onResponse?.(res);

  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/**
 * A paginated list and its unpaginated total. The API reports the total in an
 * X-Total-Count header rather than wrapping the body (#61), so a plain
 * request() cannot see it.
 */
export interface Page<T> {
  rows: T[];
  total: number;
}

async function requestPage<T>(path: string): Promise<Page<T>> {
  let total = 0;
  const rows = await request<T[]>(path, {}, (res) => {
    total = Number(res.headers.get('X-Total-Count') ?? 0);
  });
  return { rows, total: Number.isFinite(total) && total > 0 ? total : rows.length };
}

/**
 * Pull a readable message out of an error response.
 *
 * FastAPI returns `detail` as a string for an HTTPException but as a list of
 * field errors for a 422, and the body is not always JSON. Rendering the raw
 * object gives the user "[object Object]", so each shape is handled.
 */
async function readError(res: Response): Promise<string> {
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((d: { loc?: (string | number)[]; msg?: string }) => {
          const field = d.loc?.filter(p => p !== 'body').join('.');
          return field ? `${field}: ${d.msg}` : d.msg;
        })
        .filter(Boolean)
        .join('; ');
    }
    return t('common.requestFailed', { status: res.status });
  } catch {
    return t('common.requestFailed', { status: res.status });
  }
}

// --- Authentication ---------------------------------------------------------

/** One invoice line as the API takes it: the database's own column names. */
export interface InvoiceLineInput {
  designation: string;
  quantite: number;
  prix_unitaire: number;
  taux_tva: number;
  /** Optional, printed under the designation (#194). */
  detail?: string;
  /** Optional unit of the quantity, e.g. "days" (#194). */
  unite?: string;
}

/** Body of POST /api/invoices (#128). */
export interface InvoiceCreate {
  client_id: number;
  date_echeance: string;
  items: InvoiceLineInput[];
}

/** Body of PATCH /api/invoices/{id} (#125). */
export interface InvoiceUpdate {
  date_echeance: string;
  items: InvoiceLineInput[];
}

/**
 * /api/login's answer (#44): a session, or the next step of the sign-in.
 * With a second factor, `mfaRequired` and a short-lived `challengeToken` for
 * mfa.verify(); for a role that must enrol first, `mfaEnrolmentRequired` and an
 * `enrolToken` for mfa.enrolSetup() / enrolConfirm(). Neither is a session.
 */
export interface LoginResult {
  access_token: string | null;
  token_type: string;
  user: User | null;
  mfaRequired?: boolean;
  challengeToken?: string | null;
  mfaEnrolmentRequired?: boolean;
  enrolToken?: string | null;
}

/** Two-factor set-up: the secret, once, as a QR code and as text (#44). */
export interface MfaSetup {
  secret: string;
  otpauthUri: string;
  /** An SVG data URI, drawn by the server: no QR library in the browser. */
  qrCode: string;
}

/** Recovery codes, shown once; with a fresh session when enabling signed the older ones out. */
export interface MfaRecoveryCodes {
  recoveryCodes: string[];
  access_token?: string | null;
  user?: User | null;
}

export interface MfaStatus {
  /** Whether this server has two-factor configured at all. */
  available: boolean;
  enabled: boolean;
  /** The account's role requires it: it cannot be turned off. */
  required: boolean;
  recoveryCodesLeft: number;
}

export const auth = {
  login: async (email: string, password: string) => {
    try {
      return await request<LoginResult>('/api/login', {
        method: 'POST',
        body: JSON.stringify({ email, password }),
      });
    } catch (error) {
      // Said the same way whichever of the two was wrong, as the server does.
      if (error instanceof ApiError && error.status === 401) {
        throw new ApiError(401, t('auth.invalidCredentials'));
      }
      throw error;
    }
  },

  /**
   * The signed-in user, resolved from the token.
   *
   * The session is restored with this rather than from a stored copy of the
   * user, so the client never decides its own role.
   */
  me: () => request<User>('/api/me'),
  /**
   * Change one's own password (#220). Signs every other session out; the
   * answer carries a fresh token for this browser, which replaces the old one.
   */
  changePassword: async (currentPassword: string, newPassword: string) => {
    const { access_token } = await request<{ access_token: string }>('/api/me/password', {
      method: 'POST',
      body: JSON.stringify({ currentPassword, newPassword }),
    });
    setToken(access_token);
  },
  /** Save the account's language, so its e-mails and other devices follow (#135). */
  setLocale: (locale: Locale) =>
    request<User>('/api/me/locale', { method: 'PUT', body: JSON.stringify({ locale }) }),
};

// --- Two-factor authentication (#44) ------------------------------------------
//
// The sign-in's second step (verify, enrolSetup, enrolConfirm) carries its own
// short-lived token, since there is no session yet; the rest act on the
// signed-in account. Enabling and disabling sign every other session out: the
// answer's fresh token replaces this browser's.

function keepSession(result: { access_token?: string | null }) {
  if (result.access_token) setToken(result.access_token);
}

export const mfa = {
  status: () => request<MfaStatus>('/api/mfa'),
  setup: () => request<MfaSetup>('/api/mfa/setup', { method: 'POST' }),
  confirm: async (code: string) => {
    const result = await request<MfaRecoveryCodes>('/api/mfa/confirm', {
      method: 'POST', body: JSON.stringify({ code }),
    });
    keepSession(result);
    return result;
  },
  renewRecoveryCodes: (code: string) =>
    request<MfaRecoveryCodes>('/api/mfa/recovery-codes', { method: 'POST', body: JSON.stringify({ code }) }),
  disable: async (password: string) => {
    keepSession(await request<{ access_token: string }>('/api/mfa/disable', {
      method: 'POST', body: JSON.stringify({ password }),
    }));
  },
  /** The admin, for someone's lost phone. */
  reset: (userId: string) =>
    request<void>(`/api/users/${encodeURIComponent(userId)}/mfa/reset`, { method: 'POST' }),

  verify: (challengeToken: string, answer: { code?: string; recoveryCode?: string }) =>
    request<LoginResult>('/api/mfa/verify', { method: 'POST', body: JSON.stringify({ challengeToken, ...answer }) }),
  enrolSetup: (enrolToken: string) =>
    request<MfaSetup>('/api/mfa/enrol/setup', { method: 'POST', body: JSON.stringify({ enrolToken }) }),
  enrolConfirm: (enrolToken: string, code: string) =>
    request<MfaRecoveryCodes>('/api/mfa/enrol/confirm', {
      method: 'POST', body: JSON.stringify({ enrolToken, code }),
    }),
};

// --- Business entities ------------------------------------------------------
//
// Each list takes the limit/offset the API caps (#61). The defaults here are
// the first page; screens that need more pass their own.

/** One step in an invoice's life, from the audit trail (#115). */
export interface InvoiceHistoryEvent {
  id: string;
  occurredAt: string;
  action: string;
  /** The step in words, written by the server. */
  label: string;
  actorName: string;
  actorRole?: string | null;
}

export const invoices = {
  list: (params: Record<string, string | number> = {}) =>
    request<Invoice[]>(`/api/invoices?${new URLSearchParams(
      Object.entries(params).map(([k, v]) => [k, String(v)]),
    )}`),
  /** One page for the invoice workspace, with the server's total (#113). */
  page: (params: Record<string, string | number | boolean | undefined>) =>
    requestPage<Invoice>(`/api/invoices?${new URLSearchParams(
      Object.entries(params)
        .filter(([, v]) => v !== undefined && v !== '')
        .map(([k, v]) => [k, String(v)]),
    )}`),
  /** Move an invoice through the accountant's workflow (#96). */
  setProcessingStatus: (id: string | number, processingStatus: string) =>
    request<Invoice>(`/api/invoices/${id}/processing-status`, {
      method: 'PATCH',
      body: JSON.stringify({ processing_status: processingStatus }),
    }),
  get: (id: number) => request<Invoice>(`/api/invoices/${id}`),
  /** Every recorded step of one invoice, newest first (#115). Admin and accountant. */
  history: (id: string | number) => request<InvoiceHistoryEvent[]>(`/api/invoices/${id}/history`),
  // #265: admin validates and numbers, then sends
  validate: (id: string) =>
    request<Invoice>(`/api/invoices/${id}/validate`, { method: 'POST' }),

  send: (id: string) =>
    request<Invoice>(`/api/invoices/${id}/send`, { method: 'POST' }),

  // #265: accountant flags an issued invoice
  flag: (id: string, comment: string) =>
    request<Invoice>(`/api/invoices/${id}/flag`, {
      method: 'POST',
      body: JSON.stringify({ comment }),
    }),

  // #265: admin handles the open flag
  handleFlag: (id: string) =>
    request<Invoice>(`/api/invoices/${id}/handle-flag`, { method: 'POST' }),
  /** Paid in full on `paidOn` (YYYY-MM-DD), by the admin or the accountant (#126). */
  pay: (id: string | number, paidOn: string) =>
    request<Invoice>(`/api/invoices/${id}/pay`, { method: 'POST', body: JSON.stringify({ paid_on: paidOn }) }),
  /** Cancelled by the admin, with a reason (#126). */
  cancel: (id: string | number, reason: string) =>
    request<Invoice>(`/api/invoices/${id}/cancel`, { method: 'POST', body: JSON.stringify({ reason }) }),
  /**
   * The invoice PDF the server generates (#86), as a Blob. `inline` asks for a
   * copy to display rather than save; the invoice detail embeds it (#127).
   */
  pdf: async (id: string | number, inline = false) =>
    (await send(`/api/invoices/${id}/download${inline ? '?inline=true' : ''}`)).blob(),
  /** Correct a draft: replace its lines and its due date (#125). Admin only. */
  update: (id: string | number, body: InvoiceUpdate) =>
    request<Invoice>(`/api/invoices/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  /**
   * Create a draft invoice (#128). The Idempotency-Key makes a repeated
   * request - a double click, a retry after a timeout - return the invoice
   * already created instead of taking a second legal number.
   */
  create: (body: InvoiceCreate, idempotencyKey: string) =>
    request<Invoice>('/api/invoices', {
      method: 'POST',
      body: JSON.stringify(body),
      headers: { 'Idempotency-Key': idempotencyKey },
    }),
};

/** What the client form sends (#192); the server trims and validates it. */
export interface ClientInput {
  nom: string;
  email: string;
  telephone: string;
  adresse: string;
  locale: 'fr' | 'en';
  export: boolean;
  devise: 'TND' | 'EUR' | 'USD' | 'GBP';
  identifiant_fiscal: string;
  entreprise: boolean;
}

export const clients = {
  list: () => request<Client[]>('/api/clients?limit=200'),
  create: (body: ClientInput) =>
    request<Client>('/api/clients', { method: 'POST', body: JSON.stringify(body) }),
  /** Correct a client; only the fields sent change (#192). */
  update: (id: number, body: Partial<ClientInput>) =>
    request<Client>(`/api/clients/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
};

export const leaveRequests = {
  list: () => request<LeaveRequest[]>('/api/leave-requests'),
  create: (body: LeaveRequestInput) =>
    request<LeaveRequest>('/api/leave-requests', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

    preview: (params: { start: string; end: string; startHalf?: boolean; endHalf?: boolean }) => {
    const q = new URLSearchParams({
      start: params.start,
      end: params.end,
      startHalf: String(Boolean(params.startHalf)),
      endHalf: String(Boolean(params.endHalf)),
    });
    return request<{ days: number }>(`/api/leaves/preview?${q}`);
  },
  approve: (id: string) =>
    request<LeaveRequest>(`/api/leave-requests/${id}/approve`, { method: 'POST' }),
  reject: (id: string, reason?: string) =>
    request<LeaveRequest>(`/api/leave-requests/${id}/reject`, {
      method: 'POST',
      body: JSON.stringify({ reason: reason ?? '' }),
    }),
};

/** The caller's leave balance per type, in working days (#121). */
export const leaveBalances = {
  get: (year?: number) =>
    request<{ year: number; balances: LeaveBalance[] }>(
      `/api/leaves/balances${year ? `?year=${year}` : ''}`,
    ),
};

export const payslips = {
  list: () => request<Payslip[]>('/api/payslips'),
  /**
   * The payslip PDF the server generates (#22), as a Blob, with the file name
   * the server chose (Payslip_<YYYY-MM>_<name>.pdf).
   */
  pdf: async (id: string | number) => {
    const res = await send(`/api/payslips/${encodeURIComponent(String(id))}/pdf`);
    const name = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') ?? '')?.[1];
    return { blob: await res.blob(), filename: name ?? `Payslip_${id}.pdf` };
  },
};

/** One status on the dashboard: how many invoices, and for how much (TTC). */
/** An amount in one currency (#195): never added to another currency's. */
export interface CurrencyAmount {
  currency: string;
  amount: number;
}


export function listPublicHolidays(year?: number) {
  const qs = year ? `?year=${year}` : '';
  return request<PublicHoliday[]>(`/api/public-holidays${qs}`);
}

export function createPublicHoliday(body: PublicHolidayCreate) {
  return request<PublicHoliday>('/api/public-holidays', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function deletePublicHoliday(id: number) {
  return request<void>(`/api/public-holidays/${id}`, { method: 'DELETE' });
}

export function getLeaveSettings() {
  return request<LeaveSettings>('/api/leave-settings');
}

export function updateLeaveSettings(body: LeaveSettings) {
  return request<LeaveSettings>('/api/leave-settings', {
    method: 'PUT',
    body: JSON.stringify(body),
  });
}

export interface StatusFigure {
  status: string;
  count: number;
  /** The TND part only; `amounts` has every currency (#195). */
  amount: number;
  amounts?: CurrencyAmount[];
}

/**
 * The dashboard's figures, computed by the server over every row (#120).
 * A null block is not zero: the caller has no access to it - `invoices` for an
 * employee, `team` for anyone but the admin.
 */
/** Invoices one way (#40), and their total TTC. */
export interface DirectionTotal {
  count: number;
  /** The TND part only; `amounts` has every currency (#195). */
  amount: number;
  amounts?: CurrencyAmount[];
}

export interface DashboardSummary {
  month: string | null;
  invoices: {
    count: number;
    /** Never added together: one is income, the other expenses. */
    clients: DirectionTotal;
    suppliers: DirectionTotal;
    byStatus: StatusFigure[];
    byProcessing: StatusFigure[];
  } | null;
  leave: { pending: number };
  team: { active: number; total: number } | null;
}

export const dashboard = {
  summary: () => request<DashboardSummary>('/api/dashboard/summary'),
};

export const employees = {
  list: () => request<Employee[]>('/api/employees'),
};

/**
 * What POST /api/users answers (#62). No password: the owner chooses one
 * through the activation link, and `activationEmailSent` says whether it left.
 */
export interface UserCreated {
  id: string;
  email: string;
  activationEmailSent: boolean;
}

export type UserUpdate = Partial<Pick<User, 'firstName' | 'lastName' | 'role' | 'isActive'>>;

const userPath = (id: string) => `/api/users/${encodeURIComponent(id)}`;

export const users = {
  list: () => request<User[]>('/api/users'),
  create: (body: { email: string; firstName: string; lastName: string; role: User['role'] }) =>
    request<UserCreated>('/api/users', { method: 'POST', body: JSON.stringify(body) }),
  update: (id: string, body: UserUpdate) =>
    request<User>(userPath(id), { method: 'PATCH', body: JSON.stringify(body) }),
  /** Blocks the account and every session it holds. There is no delete. */
  deactivate: (id: string) => request<User>(`${userPath(id)}/deactivate`, { method: 'POST' }),
  resendActivation: (id: string) =>
    request<{ id: string; activationEmailSent: boolean }>(`${userPath(id)}/activation`, { method: 'POST' }),
};

/** A notification as the server keeps it (#116); the shape the bell already used. */
export interface ServerNotification {
  id: string;
  kind: string;
  message: string;
  type: 'info' | 'success' | 'warning' | 'error';
  read: boolean;
  /** Milliseconds since the epoch. */
  timestamp: number;
  link?: string | null;
  refType?: string | null;
  refId?: string | null;
}

/** The caller's notifications and how many are unread, read from the response headers. */
export interface NotificationPage {
  rows: ServerNotification[];
  total: number;
  unread: number;
}

/** What the website's contact form sends (#98). `website` is the honeypot: always empty from a person. */
export interface ContactSubmission {
  name: string;
  email: string;
  topic: string;
  message: string;
  website: string;
}

/** An enquiry from the contact form, as the admin reads it (#98). */
export interface ContactRequest {
  id: string;
  createdAt: string;
  name: string;
  email: string;
  topic: string;
  message: string;
  handledAt?: string | null;
  handledBy?: string | null;
}

/** The public contact form: no sign-in needed. */
export const contact = {
  send: (body: ContactSubmission) =>
    request<{ message: string }>('/api/contact', { method: 'POST', body: JSON.stringify(body) }),
};

/** The admin's inbox of enquiries (#98). */
export const contactRequests = {
  page: ({ handled, limit, offset }: { handled?: boolean; limit: number; offset: number }) =>
    requestPage<ContactRequest>(
      `/api/contact-requests?${new URLSearchParams({
        limit: String(limit),
        offset: String(offset),
        ...(handled === undefined ? {} : { handled: String(handled) }),
      })}`,
    ),
  handle: (id: string) => request<ContactRequest>(`/api/contact-requests/${id}/handle`, { method: 'POST' }),
};

/** A demo video as the admin manages it (#232, #233). */
export type DemoService = 'cloud' | 'security' | 'software';
export type DemoProvider = 'drive' | 'youtube' | 'vimeo';
export interface Demo {
  id: number;
  title_fr: string;
  title_en: string;
  description_fr: string;
  description_en: string;
  video_url: string;
  provider: DemoProvider;
  video_id: string;
  thumbnail_url: string | null;
  service: DemoService | null;
  position: number;
  published: boolean;
  created_at: string;
  updated_at: string;
  embed_url: string;
  /** Our own API's route for the stored preview; null when none could be fetched. */
  preview_image: string | null;
}
export interface DemoInput {
  title_fr: string;
  title_en: string;
  description_fr: string;
  description_en: string;
  video_url: string;
  /** "" removes the image. */
  thumbnail_url: string;
  service: DemoService | null;
  published: boolean;
}

/** The demo videos shown on the website (#233): admin only. */
export const demos = {
  list: () => request<Demo[]>('/api/demos'),
  create: (body: DemoInput) => request<Demo>('/api/demos', { method: 'POST', body: JSON.stringify(body) }),
  update: (id: number, body: Partial<DemoInput>) =>
    request<Demo>(`/api/demos/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  remove: (id: number) => request<void>(`/api/demos/${id}`, { method: 'DELETE' }),
  /** The full order, first shown first: every demo, each once. */
  reorder: (ids: number[]) => request<Demo[]>('/api/demos/order', { method: 'PUT', body: JSON.stringify({ ids }) }),
  /**
   * The stored preview image, as a blob: the route needs the admin's token,
   * which an <img src> cannot send, and the page never loads images from the
   * video host (img-src 'self').
   */
  preview: async (path: string) => (await send(path)).blob(),
};

/** A published demo as the website shows it (#234): both languages, so FR/EN needs no reload. */
export interface PublicDemo {
  id: number;
  title_fr: string;
  title_en: string;
  description_fr: string;
  description_en: string;
  provider: DemoProvider;
  service: DemoService | null;
  /** The player, loaded only when the visitor presses Play. */
  embed_url: string;
  /** On our own domain, or null: the card then shows its branded fallback. */
  preview_image: string | null;
}

let publishedDemos: Promise<PublicDemo[]> | null = null;

/**
 * The website's published demos, fetched once per visit (#234): going back to
 * the homepage does not ask again. The public routes share a rate limit with
 * sign-in and the contact form (#246), so the page spends as little of it as
 * it can. A failure is forgotten, so a later visit of the homepage retries.
 */
export const publicDemos = {
  list: (): Promise<PublicDemo[]> => {
    publishedDemos ??= request<PublicDemo[]>('/api/public/demos').catch((err) => {
      publishedDemos = null;
      throw err;
    });
    return publishedDemos;
  },
};

export const notifications = {
  /** The caller's own notifications, unread first (#116). */
  list: async (limit = 50): Promise<NotificationPage> => {
    let total = 0;
    let unread = 0;
    const rows = await request<ServerNotification[]>(`/api/notifications?limit=${limit}`, {}, (res) => {
      total = Number(res.headers.get('X-Total-Count') ?? 0);
      unread = Number(res.headers.get('X-Unread-Count') ?? 0);
    });
    return { rows, total, unread };
  },
  read: (id: string) => request<ServerNotification>(`/api/notifications/${id}/read`, { method: 'POST' }),
  readAll: () => request<{ updated: number }>('/api/notifications/read-all', { method: 'POST' }),
  dismiss: (id: string) => request<void>(`/api/notifications/${id}/dismiss`, { method: 'POST' }),
  dismissAll: () => request<{ dismissed: number }>('/api/notifications/dismiss-all', { method: 'POST' }),
};
