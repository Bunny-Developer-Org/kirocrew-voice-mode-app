// Release stamp, written by tools/stamp_build.py (do not edit by hand). Every ui module imports its siblings with
// `?v=<BUILD>`, so one page never mixes modules from two releases, and every client log line names the build.
export const VERSION = '0.1.0'
export const BUILD = '0.1.0-20261206.3'
export const UI_HASH = '2c383c6c9a1fb08e'

// One id per page load (shared by every module instance in this document): a reload shows up as a new id.
const g = typeof globalThis !== 'undefined' ? globalThis : {}
export const PAGE_ID = g.__voiceModePageId || (g.__voiceModePageId = Math.random().toString(36).slice(2, 10))
