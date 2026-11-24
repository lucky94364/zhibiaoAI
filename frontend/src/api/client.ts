import type { Bag } from "./types";
export type { Capabilities } from "./types";
export type Health = { status: string; version: string; timestamp: string };
export const base = (import.meta.env.VITE_API_BASE_URL || "/api/v1").replace(
  /\/$/,
  "",
);
export const url = (path: string) => `${base}${path}`;
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details: Bag = {},
    public requestId = "",
  ) {
    super(message);
  }
}
/** Single request boundary: no automatic write retries or credentials in UI.
 * An explicit retry reuses the captured request/key. Changed intent gets a new key.
 */
export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const timeout = AbortSignal.timeout(options.method ? 90000 : 30000);
  const signal = options.signal
    ? AbortSignal.any([options.signal, timeout])
    : timeout;
  const response = await fetch(url(path), { ...options, signal });
  const data = await response.json().catch(() => ({}));
  if (!response.ok)
    throw new ApiError(
      response.status,
      data.error?.code || "HTTP_ERROR",
      data.error?.message || `服务请求失败（${response.status}）`,
      data.error?.details,
      data.request_id,
    );
  return data as T;
}
export const get = <T>(path: string, signal?: AbortSignal) =>
  api<T>(path, { signal });
export const intentKey = () => crypto.randomUUID();
export function write<T>(
  path: string,
  body: unknown,
  key: string,
  method = "POST",
): Promise<T> {
  const form = body instanceof FormData;
  return api<T>(path, {
    method,
    headers: {
      "Idempotency-Key": key,
      ...(form ? {} : { "Content-Type": "application/json" }),
    },
    body: form ? body : JSON.stringify(body),
  });
}
