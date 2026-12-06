// An OLDER voice-store.mjs shape with no setHostRefresh: what a page loaded before 2888aac still holds.
export let started = 0
export function setQueryClient() {}
export function isActive() { return false }
export function getState() { return { sessionKey: '' } }
export function ensureSession() {}
export function stop() {}
export async function startFromChip() { started += 1 }
