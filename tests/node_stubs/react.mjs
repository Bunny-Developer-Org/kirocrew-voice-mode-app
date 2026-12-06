// Minimal React stand-in for loading a hand-written module under node: effects run at once.
export function useEffect(fn) { fn() }
export function useState(v) { return [typeof v === 'function' ? v() : v, () => {}] }
export function useRef(v) { return { current: v } }
export function useCallback(fn) { return fn }
export function useSyncExternalStore(_s, get) { return get() }
export function useId() { return 'id' }
export function createElement() { return null }
export default { createElement, useEffect, useState, useRef, useCallback, useSyncExternalStore, useId }
