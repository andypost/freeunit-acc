//! A check of the town: is a page small, and readable without pictures and
//! scripts.  POST a page, get the verdict as JSON.  See ../../README.md.

#[cfg(target_os = "wasi")]
mod component;
pub mod rules;
