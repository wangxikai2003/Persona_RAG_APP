/**
 * Tab2（Structured Data）最近选中的数据库，写入 sessionStorage（由 MaidxTab 更新）。
 * Tab1 保存入库时仅作为下拉框的默认建议，用户必须在 Tab1 显式选择目标库。
 */
export const RECORD_TARGET_DATABASE_ID_KEY = 'persona_rag_tab2_record_target_v1';

export type Tab2RecordTarget = {
  databaseId: string;
  databaseName: string;
};

export function readTab2RecordTarget(): Tab2RecordTarget | null {
  try {
    const raw = sessionStorage.getItem(RECORD_TARGET_DATABASE_ID_KEY);
    if (!raw) return null;
    const j = JSON.parse(raw) as Partial<Tab2RecordTarget>;
    const databaseId = typeof j.databaseId === 'string' ? j.databaseId.trim() : '';
    if (!databaseId) return null;
    return {
      databaseId,
      databaseName: typeof j.databaseName === 'string' ? j.databaseName.trim() : '',
    };
  } catch {
    return null;
  }
}

export function writeTab2RecordTarget(target: Tab2RecordTarget | null): void {
  try {
    if (!target?.databaseId?.trim()) {
      sessionStorage.removeItem(RECORD_TARGET_DATABASE_ID_KEY);
      return;
    }
    sessionStorage.setItem(
      RECORD_TARGET_DATABASE_ID_KEY,
      JSON.stringify({
        databaseId: target.databaseId.trim(),
        databaseName: target.databaseName?.trim() ?? '',
      }),
    );
  } catch {
    /* ignore quota / private mode */
  }
}
