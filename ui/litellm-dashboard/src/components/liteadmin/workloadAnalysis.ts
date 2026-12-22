import {
  parseRequestInsightPage,
  type DateRange,
  type RequestInsight,
  type SessionDetail,
  type SessionInsight,
  type SessionPortfolio,
} from "./spendAnalysis";

export const WORKLOAD_SESSION_LIMIT = 3;
export const WORKLOAD_REQUEST_SCAN_LIMIT = 100;
export const WORKLOAD_REQUESTS_PER_SESSION = 3;
export const WORKLOAD_USER_MESSAGES_PER_REQUEST = 2;
export const WORKLOAD_EXCERPT_CHARACTERS = 500;
export const WORKLOAD_BUSINESS_SCOPE_CHARACTERS = 600;
const MAX_STORED_PAYLOAD_CHARACTERS = 4_000_000;
const MAX_STORED_VALUE_NODES = 50_000;
const MAX_STORED_CONTAINER_ITEMS = 10_000;
const MAX_MESSAGES_SCANNED = 50;
const MAX_TEXT_PARTS_PER_MESSAGE = 50;
const REDACTION_SENTINELS = ["redacted-by-litellm", "REDACTED_BY_LITELM"] as const;

export type WorkloadSampleReason = "highest_spend" | "earliest_sampled" | "latest_sampled";
export type WorkloadContentStatus = "recorded" | "not_recorded" | "no_user_message" | "unavailable";
export type UserMessageSelection = "only" | "longest" | "latest" | "longest_and_latest";

export interface WorkloadRequestSelectionItem {
  request: RequestInsight;
  reasons: readonly WorkloadSampleReason[];
}

export interface WorkloadRequestSelection {
  session_id: string;
  requests: readonly WorkloadRequestSelectionItem[];
  scanned: number;
  total: number | null;
  truncated: boolean;
}

export interface UserMessageExcerpt {
  selection: UserMessageSelection;
  text: string;
  original_characters: number;
  truncated: boolean;
}

export interface UserMessageExtraction {
  content_status: WorkloadContentStatus;
  user_message_count: number;
  omitted_user_messages: number;
  user_messages: readonly UserMessageExcerpt[];
}

export interface WorkloadSessionSummary {
  session_id: string;
  spend_usd: number | null;
  request_count: number | null;
  average_prompt_tokens: number | null;
  models: readonly string[];
}

export interface WorkloadRequestDetail {
  request_id: string;
  payload: unknown | null;
}

export interface WorkloadSessionEvidence {
  session: WorkloadSessionSummary;
  selection: WorkloadRequestSelection;
  details: readonly WorkloadRequestDetail[];
}

export interface WorkloadRequestSample extends RequestInsight {
  sample_reasons: readonly WorkloadSampleReason[];
  content_status: WorkloadContentStatus;
  user_message_count: number;
  omitted_user_messages: number;
  user_messages: readonly UserMessageExcerpt[];
}

export interface WorkloadSessionAnalysis {
  session_id: string;
  spend_usd: number | null;
  request_count: number | null;
  average_prompt_tokens: number | null;
  models: readonly string[];
  candidate_requests_scanned: number;
  candidate_requests_truncated: boolean;
  request_samples: readonly WorkloadRequestSample[];
}

export interface UserWorkloadAnalysis {
  user_id: string;
  period: DateRange;
  requested_session_id: string | null;
  requested_session_found: boolean | null;
  business_scope: string | null;
  scope_provided: boolean;
  sampling: {
    sessions_discovered: number | null;
    sessions_sampled: number;
    requests_sampled: number;
    requests_with_user_messages: number;
    requests_without_recorded_content: number;
    request_details_unavailable: number;
    session_results_truncated: boolean | null;
    request_scan_truncated_sessions: number;
  };
  sessions: readonly WorkloadSessionAnalysis[];
  limitations: readonly string[];
}

type UnknownRecord = Record<string, unknown>;
type ParsedStoredJson = { ok: true; value: unknown } | { ok: false };
interface ExtractedUserTexts {
  raw_count: number;
  texts: readonly string[];
  parse_failed: boolean;
}

const isRecord = (value: unknown): value is UnknownRecord =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const emptyUserTexts: ExtractedUserTexts = { raw_count: 0, texts: [], parse_failed: false };

const parseStoredJson = (value: unknown): ParsedStoredJson => {
  if (typeof value !== "string") return { ok: true, value };
  if (value.length > MAX_STORED_PAYLOAD_CHARACTERS) return { ok: false };
  try {
    return { ok: true, value: JSON.parse(value) as unknown };
  } catch {
    return { ok: false };
  }
};

function storedValueWithinBudget(value: unknown): boolean {
  const stack: unknown[] = [value];
  let remaining = MAX_STORED_PAYLOAD_CHARACTERS;
  let nodes = 0;
  while (stack.length > 0) {
    nodes += 1;
    if (nodes > MAX_STORED_VALUE_NODES) return false;
    const current = stack.pop();
    if (typeof current === "string") {
      remaining -= current.length;
      if (remaining < 0) return false;
      continue;
    }
    if (Array.isArray(current)) {
      if (current.length > MAX_STORED_CONTAINER_ITEMS) return false;
      for (const item of current) stack.push(item);
      continue;
    }
    if (!isRecord(current)) continue;
    const entries = Object.entries(current);
    if (entries.length > MAX_STORED_CONTAINER_ITEMS) return false;
    for (const [key, item] of entries) {
      remaining -= key.length;
      if (remaining < 0) return false;
      stack.push(item);
    }
  }
  return true;
}

const timestamp = (value: string | null | undefined): number => {
  if (!value) return 0;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : 0;
};

const rounded = (value: number | null | undefined, digits = 4): number | null => {
  if (value == null || !Number.isFinite(value)) return null;
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
};

function requestReasons(requests: readonly RequestInsight[]): ReadonlyMap<string, readonly WorkloadSampleReason[]> {
  const highest = requests
    .toSorted(
      (left, right) =>
        (right.spend_usd ?? 0) - (left.spend_usd ?? 0) ||
        timestamp(right.start_time) - timestamp(left.start_time) ||
        left.request_id.localeCompare(right.request_id),
    )
    .at(0);
  const earliest = requests
    .toSorted(
      (left, right) =>
        timestamp(left.start_time) - timestamp(right.start_time) || left.request_id.localeCompare(right.request_id),
    )
    .at(0);
  const latest = requests
    .toSorted(
      (left, right) =>
        timestamp(right.start_time) - timestamp(left.start_time) || left.request_id.localeCompare(right.request_id),
    )
    .at(0);
  const reasons = new Map<string, WorkloadSampleReason[]>();
  const add = (request: RequestInsight | undefined, reason: WorkloadSampleReason) => {
    if (!request) return;
    const current = reasons.get(request.request_id) ?? [];
    if (!current.includes(reason)) reasons.set(request.request_id, [...current, reason]);
  };
  add(highest, "highest_spend");
  add(earliest, "earliest_sampled");
  add(latest, "latest_sampled");
  return new Map(
    [...reasons.entries()]
      .slice(0, WORKLOAD_REQUESTS_PER_SESSION)
      .map(([requestId, selectedReasons]) => [requestId, selectedReasons] as const),
  );
}

function requestWithinPeriod(request: RequestInsight, period: DateRange): boolean {
  if (!request.start_time) return false;
  const parsed = Date.parse(request.start_time);
  if (!Number.isFinite(parsed)) return false;
  const date = new Date(parsed).toISOString().slice(0, 10);
  return date >= period.start_date && date <= period.end_date;
}

export function selectWorkloadRequests(value: unknown, sessionId: string, period: DateRange): WorkloadRequestSelection {
  const page = parseRequestInsightPage(value);
  const requestsById = new Map<string, RequestInsight>();
  for (const request of page.requests) {
    if (
      request.session_id === sessionId &&
      requestWithinPeriod(request, period) &&
      !requestsById.has(request.request_id)
    ) {
      requestsById.set(request.request_id, request);
    }
  }
  const requests = [...requestsById.values()];
  const selectedReasons = requestReasons(requests);
  const selected = requests
    .filter((request) => selectedReasons.has(request.request_id))
    .map((request) => ({ request, reasons: selectedReasons.get(request.request_id) ?? [] }))
    .toSorted((left, right) => timestamp(left.request.start_time) - timestamp(right.request.start_time));
  return {
    session_id: sessionId,
    requests: selected,
    scanned: requests.length,
    total: page.total,
    truncated: (page.total ?? requests.length) > requests.length || (page.total_pages ?? 1) > 1,
  };
}

function unwrapRequestBody(value: unknown, depth = 0): unknown {
  if (depth >= 3 || !isRecord(value)) return value;
  if ("messages" in value || "input" in value || !("body" in value)) return value;
  const body = parseStoredJson(value.body);
  return body.ok ? unwrapRequestBody(body.value, depth + 1) : value;
}

function isSafeTextCodePoint(code: number): boolean {
  if (code === 9 || code === 10 || code === 13) return true;
  return code >= 32 && code !== 127;
}

function stripUnsafeCharacters(value: string): string {
  let clean = "";
  for (const character of value) {
    const code = character.codePointAt(0) ?? 0;
    if (isSafeTextCodePoint(code)) clean += character;
  }
  return clean;
}

function cleanUserText(value: string): string {
  let clean = stripUnsafeCharacters(value);
  for (const sentinel of REDACTION_SENTINELS) clean = clean.split(sentinel).join(" ");
  return clean.trim();
}

function textPart(value: unknown): string {
  if (!isRecord(value) || typeof value.type !== "string" || !["text", "input_text"].includes(value.type)) return "";
  return typeof value.text === "string" ? value.text : "";
}

function contentText(content: unknown): string {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    return content.slice(0, MAX_TEXT_PARTS_PER_MESSAGE).map(textPart).filter(Boolean).join("\n");
  }
  return textPart(content);
}

function extractedUserTexts(rawTexts: readonly string[]): ExtractedUserTexts {
  const texts: string[] = [];
  let rawCount = 0;
  for (const raw of rawTexts) {
    if (raw.length === 0) continue;
    rawCount += 1;
    if (raw.length <= WORKLOAD_EXCERPT_CHARACTERS * 2 && cleanUserText(raw).length === 0) continue;
    if (REDACTION_SENTINELS.some((sentinel) => sentinel === raw.trim())) continue;
    texts.push(raw);
  }
  return { raw_count: rawCount, texts, parse_failed: false };
}

function messageItems(value: unknown): readonly unknown[] {
  if (Array.isArray(value)) return value;
  if (isRecord(value) && Array.isArray(value.messages)) return value.messages;
  return [];
}

function userTextsFromMessages(value: unknown): ExtractedUserTexts {
  const parsed = parseStoredJson(value);
  if (!parsed.ok || !storedValueWithinBudget(parsed.value)) return { ...emptyUserTexts, parse_failed: true };
  const items = messageItems(parsed.value);
  const rawTexts: string[] = [];
  for (const item of items.slice(-MAX_MESSAGES_SCANNED)) {
    if (!isRecord(item) || item.role !== "user") continue;
    const text = contentText(item.content);
    if (text.length > 0) rawTexts.push(text);
  }
  return extractedUserTexts(rawTexts);
}

function userTextsFromResponsesInput(value: unknown): ExtractedUserTexts {
  const parsed = parseStoredJson(value);
  if (!parsed.ok || !storedValueWithinBudget(parsed.value)) return { ...emptyUserTexts, parse_failed: true };
  if (typeof parsed.value === "string") return extractedUserTexts([parsed.value]);
  if (!Array.isArray(parsed.value)) return emptyUserTexts;
  const rawTexts: string[] = [];
  for (const item of parsed.value.slice(-MAX_MESSAGES_SCANNED)) {
    if (typeof item === "string") {
      rawTexts.push(item);
      continue;
    }
    if (!isRecord(item) || item.role !== "user") continue;
    const text = contentText(item.content);
    if (text.length > 0) rawTexts.push(text);
  }
  return extractedUserTexts(rawTexts);
}

function userTextsFromRequestPayload(value: unknown): ExtractedUserTexts {
  const parsed = parseStoredJson(value);
  if (!parsed.ok || !storedValueWithinBudget(parsed.value)) return { ...emptyUserTexts, parse_failed: true };
  const request = unwrapRequestBody(parsed.value);
  if (Array.isArray(request)) return userTextsFromMessages(request);
  if (!isRecord(request)) return emptyUserTexts;
  if ("messages" in request) return userTextsFromMessages(request.messages);
  if ("input" in request) return userTextsFromResponsesInput(request.input);
  return emptyUserTexts;
}

function hasStoredContent(value: unknown): boolean {
  const parsed = parseStoredJson(value);
  if (!parsed.ok || parsed.value == null) return false;
  if (typeof parsed.value === "string") {
    const trimmed = parsed.value.trim();
    return !["", "{}", "[]", "null", ...REDACTION_SENTINELS].includes(trimmed);
  }
  if (Array.isArray(parsed.value)) return parsed.value.length > 0;
  return isRecord(parsed.value) && Object.keys(parsed.value).length > 0;
}

function codePointLength(value: string): number {
  let length = 0;
  for (const _character of value) length += 1;
  return length;
}

function prefixWithinUnits(value: string, maxUnits: number): string {
  const prefix = value.slice(0, maxUnits);
  const last = prefix.charCodeAt(prefix.length - 1);
  return last >= 0xd800 && last <= 0xdbff ? prefix.slice(0, -1) : prefix;
}

function suffixWithinUnits(value: string, maxUnits: number): string {
  const suffix = value.slice(-maxUnits);
  const first = suffix.charCodeAt(0);
  return first >= 0xdc00 && first <= 0xdfff ? suffix.slice(1) : suffix;
}

function truncateExcerpt(value: string): Pick<UserMessageExcerpt, "text" | "original_characters" | "truncated"> {
  const originalCharacters = codePointLength(value);
  if (originalCharacters <= WORKLOAD_EXCERPT_CHARACTERS) {
    const normalized = cleanUserText(value);
    return { text: normalized, original_characters: originalCharacters, truncated: false };
  }
  const marker = "\n...[truncated]...\n";
  const available = WORKLOAD_EXCERPT_CHARACTERS - marker.length;
  const head = Math.ceil(available * 0.65);
  const tail = available - head;
  const headClean = prefixWithinUnits(cleanUserText(prefixWithinUnits(value, head + 32)), head);
  const tailClean = suffixWithinUnits(cleanUserText(suffixWithinUnits(value, tail + 32)), tail);
  return {
    text: headClean.length > 0 || tailClean.length > 0 ? `${headClean}${marker}${tailClean}` : "",
    original_characters: originalCharacters,
    truncated: true,
  };
}

function messageSelection(textCount: number, isLongest: boolean, isLatest: boolean): UserMessageSelection {
  if (textCount === 1) return "only";
  if (isLongest && isLatest) return "longest_and_latest";
  if (isLongest) return "longest";
  return "latest";
}

function selectUserMessages(texts: readonly string[]): readonly UserMessageExcerpt[] {
  if (texts.length === 0) return [];
  const latestIndex = texts.length - 1;
  const longestIndex = texts.reduce(
    (best, text, index) => (codePointLength(text) > codePointLength(texts[best]) ? index : best),
    0,
  );
  const indexes = [...new Set([longestIndex, latestIndex])].toSorted((left, right) => left - right);
  return indexes
    .map((index) => {
      const isLongest = index === longestIndex;
      const isLatest = index === latestIndex;
      const selection = messageSelection(texts.length, isLongest, isLatest);
      return { selection, ...truncateExcerpt(texts[index]) };
    })
    .filter(({ text }) => text.length > 0);
}

function hasStoredWorkloadContent(root: unknown, hasMessagesField: boolean, hasProxyRequestField: boolean): boolean {
  if (!isRecord(root)) return hasStoredContent(root);
  if (hasMessagesField && hasStoredContent(root.messages)) return true;
  if (hasProxyRequestField && hasStoredContent(root.proxy_server_request)) return true;
  return !hasMessagesField && !hasProxyRequestField && hasStoredContent(root);
}

export function extractUserMessageExcerpts(payload: unknown | null): UserMessageExtraction {
  if (payload === null) {
    return { content_status: "unavailable", user_message_count: 0, omitted_user_messages: 0, user_messages: [] };
  }
  const parsed = parseStoredJson(payload);
  if (!parsed.ok) {
    return { content_status: "unavailable", user_message_count: 0, omitted_user_messages: 0, user_messages: [] };
  }
  const root = parsed.value;
  if (root == null) {
    return { content_status: "not_recorded", user_message_count: 0, omitted_user_messages: 0, user_messages: [] };
  }
  const hasMessagesField = isRecord(root) && "messages" in root;
  const hasProxyRequestField = isRecord(root) && "proxy_server_request" in root;
  const candidates: readonly ExtractedUserTexts[] = [
    hasMessagesField ? userTextsFromMessages(root.messages) : emptyUserTexts,
    hasProxyRequestField ? userTextsFromRequestPayload(root.proxy_server_request) : emptyUserTexts,
    hasMessagesField || hasProxyRequestField ? emptyUserTexts : userTextsFromRequestPayload(root),
  ];
  const usable = candidates.find(({ texts: candidateTexts }) => candidateTexts.length > 0);
  const texts = usable?.texts ?? [];
  if (texts.length === 0) {
    if (candidates.some(({ parse_failed }) => parse_failed)) {
      return { content_status: "unavailable", user_message_count: 0, omitted_user_messages: 0, user_messages: [] };
    }
    if (candidates.some(({ raw_count }) => raw_count > 0)) {
      return { content_status: "not_recorded", user_message_count: 0, omitted_user_messages: 0, user_messages: [] };
    }
    const storedContent = hasStoredWorkloadContent(root, hasMessagesField, hasProxyRequestField);
    return {
      content_status: storedContent ? "no_user_message" : "not_recorded",
      user_message_count: 0,
      omitted_user_messages: 0,
      user_messages: [],
    };
  }
  const selected = selectUserMessages(texts);
  if (selected.length === 0) {
    return { content_status: "not_recorded", user_message_count: 0, omitted_user_messages: 0, user_messages: [] };
  }
  return {
    content_status: "recorded",
    user_message_count: texts.length,
    omitted_user_messages: Math.max(0, texts.length - selected.length),
    user_messages: selected,
  };
}

export function workloadSessionSummary(
  session: Pick<SessionInsight, "session_id" | "spend_usd" | "request_count" | "average_prompt_tokens" | "models">,
): WorkloadSessionSummary {
  return {
    session_id: session.session_id,
    spend_usd: rounded(session.spend_usd, 6),
    request_count: session.request_count,
    average_prompt_tokens: rounded(session.average_prompt_tokens),
    models: session.models,
  };
}

function mergedAveragePromptTokens(
  left: WorkloadSessionSummary,
  right: WorkloadSessionSummary,
  requestCount: number | null,
): number | null {
  if (requestCount == null || requestCount <= 0) return null;
  const leftAverage = left.average_prompt_tokens;
  const rightAverage = right.average_prompt_tokens;
  if (leftAverage == null || rightAverage == null) return null;
  const weighted = leftAverage * (left.request_count ?? 0) + rightAverage * (right.request_count ?? 0);
  return rounded(weighted / requestCount);
}

function mergeWorkloadSessions(left: WorkloadSessionSummary, right: WorkloadSessionSummary): WorkloadSessionSummary {
  const hasRequestCount = left.request_count != null || right.request_count != null;
  const hasSpend = left.spend_usd != null || right.spend_usd != null;
  const requestCount = hasRequestCount ? (left.request_count ?? 0) + (right.request_count ?? 0) : null;
  return {
    session_id: left.session_id,
    spend_usd: hasSpend ? rounded((left.spend_usd ?? 0) + (right.spend_usd ?? 0), 6) : null,
    request_count: requestCount,
    average_prompt_tokens: mergedAveragePromptTokens(left, right, requestCount),
    models: [...new Set([...left.models, ...right.models])].toSorted(),
  };
}

export function uniqueWorkloadSessions(
  sessions: readonly WorkloadSessionSummary[],
  limit = WORKLOAD_SESSION_LIMIT,
): readonly WorkloadSessionSummary[] {
  const unique = new Map<string, WorkloadSessionSummary>();
  for (const session of sessions) {
    const existing = unique.get(session.session_id);
    unique.set(session.session_id, existing ? mergeWorkloadSessions(existing, session) : session);
  }
  return [...unique.values()]
    .toSorted(
      (left, right) =>
        (right.spend_usd ?? 0) - (left.spend_usd ?? 0) ||
        (right.request_count ?? 0) - (left.request_count ?? 0) ||
        left.session_id.localeCompare(right.session_id),
    )
    .slice(0, limit);
}

export function workloadDetailWindow(startTime: string | null | undefined): {
  start_date: string;
  end_date: string;
} | null {
  if (!startTime) return null;
  const parsed = Date.parse(startTime);
  if (!Number.isFinite(parsed)) return null;
  const date = new Date(parsed).toISOString().slice(0, 10);
  return { start_date: `${date} 00:00:00`, end_date: `${date} 23:59:59` };
}

export function analyzeUserWorkload(input: {
  userId: string;
  period: DateRange;
  requestedSessionId: string | null;
  businessScope: string | null;
  portfolio: SessionPortfolio | null;
  sessionDetail: SessionDetail | null;
  evidence: readonly WorkloadSessionEvidence[];
}): UserWorkloadAnalysis {
  const sessions: WorkloadSessionAnalysis[] = input.evidence.map(({ session, selection, details }) => {
    const detailByRequestId = new Map(details.map((detail) => [detail.request_id, detail.payload] as const));
    const samples: WorkloadRequestSample[] = selection.requests.map(({ request, reasons }) => ({
      ...request,
      sample_reasons: reasons,
      ...extractUserMessageExcerpts(detailByRequestId.get(request.request_id) ?? null),
    }));
    return {
      ...session,
      candidate_requests_scanned: selection.scanned,
      candidate_requests_truncated: selection.truncated,
      request_samples: samples,
    };
  });
  const requestSamples = sessions.flatMap(({ request_samples }) => request_samples);
  const businessScope = input.businessScope?.trim() || null;
  const sessionResultsTruncated = input.requestedSessionId
    ? input.sessionDetail?.results_truncated ?? null
    : input.portfolio?.results_truncated ?? null;
  const sessionsDiscovered = input.requestedSessionId
    ? Number(Boolean(input.sessionDetail?.found))
    : input.portfolio?.total_sessions_reported ?? input.portfolio?.sessions_scanned ?? null;

  return {
    user_id: input.userId,
    period: input.period,
    requested_session_id: input.requestedSessionId,
    requested_session_found: input.requestedSessionId ? Boolean(input.sessionDetail?.found) : null,
    business_scope: businessScope,
    scope_provided: businessScope !== null,
    sampling: {
      sessions_discovered: sessionsDiscovered,
      sessions_sampled: sessions.length,
      requests_sampled: requestSamples.length,
      requests_with_user_messages: requestSamples.filter(({ content_status }) => content_status === "recorded").length,
      requests_without_recorded_content: requestSamples.filter(({ content_status }) =>
        ["not_recorded", "no_user_message"].includes(content_status),
      ).length,
      request_details_unavailable: requestSamples.filter(({ content_status }) => content_status === "unavailable")
        .length,
      session_results_truncated: sessionResultsTruncated,
      request_scan_truncated_sessions: sessions.filter(
        ({ candidate_requests_truncated }) => candidate_requests_truncated,
      ).length,
    },
    sessions,
    limitations: [
      "Only the highest-spend sessions and a small sample of their highest-cost requests are included, not every request in the period.",
      `Up to ${WORKLOAD_REQUEST_SCAN_LIMIT} highest-cost requests per sampled session are scanned before selecting at most ${WORKLOAD_REQUESTS_PER_SESSION}.`,
      "Only user-role message text is returned. System, developer, assistant, tool and response content are excluded.",
      `At most the last ${MAX_MESSAGES_SCANNED} messages per request and ${MAX_TEXT_PARTS_PER_MESSAGE} text parts per message are inspected.`,
      "Message excerpts preserve the start and end of the longest user message and the latest user message, with middle sections omitted when necessary.",
      "Stored messages can be missing when prompt or response storage was disabled for those requests.",
      "A session_id shared by multiple API keys is combined within the same user and date window. Non-LLM rows can be sampled but commonly have no user message.",
      businessScope
        ? "The business scope was supplied by the administrator. Compare observed work with it, cite evidence and state any uncertainty."
        : "No business scope was supplied, so explain the observed work and likely cost drivers without judging whether it was authorized.",
    ],
  };
}
