// Minimal stub for @tauri-apps/api/core.
// Only the invoke export is referenced by runtime.ts; the rest can be omitted.
export async function invoke<T>(_cmd: string, _args?: unknown): Promise<T> {
  throw new Error("invoke() called in test context — stub this per-test if needed");
}
