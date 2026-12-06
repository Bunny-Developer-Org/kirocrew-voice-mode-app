// Minimal React stand-in for loading a hand-written module under node: effects run at once, and createElement
// returns a plain { type, props, children } tree so a check can read what a component renders (function
// components are NOT called; call them directly to render their body).
export function useEffect(fn) { fn() }
export function useState(v) { return [typeof v === 'function' ? v() : v, () => {}] }
export function useRef(v) { return { current: v } }
export function useCallback(fn) { return fn }
export function useSyncExternalStore(_s, get) { return get() }
export function useId() { return 'id' }
export function createElement(type, props, ...children) { return { type, props: props || {}, children: children.flat() } }
export default { createElement, useEffect, useState, useRef, useCallback, useSyncExternalStore, useId }
