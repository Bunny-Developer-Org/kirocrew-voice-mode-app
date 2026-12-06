export function useAppApi() { return globalThis.__fakeApi }
export function useNavigate() { return (p) => { globalThis.__navigated = p } }
export function useNotify() { return (m) => { (globalThis.__notes ||= []).push(m) } }
export function useAppInfo() { return {} }
