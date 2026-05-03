import { ApiContractError } from '../types';

export function formatContractError(err: unknown): string {
  if (err instanceof ApiContractError) {
    const rid = err.requestId ? ` · request_id=${err.requestId}` : '';
    return `${err.code}: ${err.message}${rid}`;
  }
  return err instanceof Error ? err.message : String(err);
}
