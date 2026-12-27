// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0
// Modified for Studio on 2026-12-23. The copyright above covers Unsloth's contributions only.

//! One `FileAccess` per agent tree, so no read sees a half-done write; `CallOrder` makes a batch follow call order.

use parking_lot::Mutex;
use std::sync::Arc;

#[derive(Clone, Default)]
pub struct FileAccess(Arc<tokio::sync::RwLock<()>>);

impl FileAccess {
    pub async fn read(&self) -> tokio::sync::RwLockReadGuard<'_, ()> {
        self.0.read().await
    }

    pub async fn write(&self) -> FileWrites {
        FileWrites(Arc::new(Arc::clone(&self.0).write_owned().await))
    }
}

#[derive(Clone)]
pub struct CallOrder {
    state: Arc<OrderState>,
}

struct OrderState {
    finished: Mutex<Vec<bool>>,
    changed: tokio::sync::Notify,
}

impl CallOrder {
    #[must_use]
    pub fn new(calls: usize) -> Self {
        Self {
            state: Arc::new(OrderState {
                finished: Mutex::new(vec![false; calls]),
                changed: tokio::sync::Notify::new(),
            }),
        }
    }

    /// The caller holds it until the call finishes; a call that touches no files drops it at once.
    #[must_use]
    pub fn turn(&self, position: usize) -> CallTurn {
        CallTurn {
            order: self.clone(),
            position,
        }
    }
}

/// Dropping it lets later calls of the batch take file access.
pub struct CallTurn {
    order: CallOrder,
    position: usize,
}

impl CallTurn {
    #[must_use]
    pub fn waiter(&self) -> CallOrderWait {
        CallOrderWait {
            order: self.order.clone(),
            position: self.position,
        }
    }
}

impl Drop for CallTurn {
    fn drop(&mut self) {
        let state = &self.order.state;
        if let Some(finished) = state.finished.lock().get_mut(self.position) {
            *finished = true;
        }
        state.changed.notify_waiters();
    }
}

#[derive(Clone)]
pub struct CallOrderWait {
    order: CallOrder,
    position: usize,
}

impl CallOrderWait {
    async fn wait(&self) {
        let state = &self.order.state;
        loop {
            // Registered before the check, so a release in between still wakes it.
            let changed = state.changed.notified();
            if state.finished.lock()[..self.position]
                .iter()
                .all(|finished| *finished)
            {
                return;
            }
            changed.await;
        }
    }
}

/// No write in the agent tree lands between its read and its render.
pub(crate) async fn read_files(ctx: &crate::ToolContext) -> tokio::sync::RwLockReadGuard<'_, ()> {
    wait_for_call_turn(ctx).await;
    ctx.tool_runtime.file_access().read().await
}

/// Exclusive so that an edit is written against the same text it was resolved in.
pub(crate) async fn write_files(ctx: &crate::ToolContext) -> FileWrites {
    wait_for_call_turn(ctx).await;
    ctx.tool_runtime.file_access().write().await
}

pub struct FileWrites(Arc<tokio::sync::OwnedRwLockWriteGuard<()>>);

impl FileWrites {
    /// The write keeps this access and `mimir_write` until it finishes, even if the calling future is dropped.
    pub(crate) async fn write(
        &self,
        path: std::path::PathBuf,
        text: String,
        mimir_write: crate::file_context::MimirFileWriteGuard,
    ) -> std::io::Result<()> {
        let access = Arc::clone(&self.0);
        tokio::task::spawn_blocking(move || {
            let _held = (access, mimir_write);
            if let Some(parent) = path
                .parent()
                .filter(|parent| !parent.as_os_str().is_empty())
            {
                std::fs::create_dir_all(parent)?;
            }
            std::fs::write(&path, text)
        })
        .await
        .map_err(std::io::Error::other)?
    }
}

/// Waits until every earlier call of the batch has finished; calls outside a batch proceed at once.
pub(crate) async fn wait_for_call_turn(ctx: &crate::ToolContext) {
    if let Some(wait) = ctx.extensions.get::<CallOrderWait>() {
        wait.wait().await;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn file_access_follows_call_order() {
        let order = CallOrder::new(3);
        let (first, second, third) = (order.turn(0), order.turn(1), order.turn(2));
        first.waiter().wait().await;
        let third_wait = third.waiter();
        drop(second);
        let finished = Arc::new(std::sync::atomic::AtomicBool::new(false));
        let later = tokio::spawn({
            let finished = finished.clone();
            async move {
                third_wait.wait().await;
                finished.store(true, std::sync::atomic::Ordering::SeqCst);
            }
        });
        for _ in 0..8 {
            tokio::task::yield_now().await;
        }
        assert!(
            !finished.load(std::sync::atomic::Ordering::SeqCst),
            "the first call still holds its turn"
        );
        drop(first);
        later.await.unwrap();
        assert!(finished.load(std::sync::atomic::Ordering::SeqCst));
        drop(third);
    }

    #[tokio::test]
    async fn a_read_waits_for_a_write_of_another_agent_in_the_tree() {
        use crate::Tool as _;

        let temp = tempfile::tempdir().unwrap();
        std::fs::write(temp.path().join("sample.txt"), "text\n").unwrap();
        let ctx = crate::test_support::tool_context(temp.path().to_path_buf());
        let mut child = ctx.clone();
        child.tool_runtime =
            crate::ToolRuntimeState::new().with_file_access(ctx.tool_runtime.file_access().clone());
        let held = write_files(&child).await;
        let read = crate::file_read::ReadFileTool
            .execute(serde_json::json!({"paths": ["sample.txt"]}), &ctx);
        tokio::pin!(read);
        assert!(
            tokio::time::timeout(std::time::Duration::from_millis(50), &mut read)
                .await
                .is_err(),
            "the read waits for the child's write"
        );
        drop(held);
        let result = tokio::time::timeout(std::time::Duration::from_secs(5), read)
            .await
            .expect("the read proceeds once the write ends");
        assert!(!result.is_error, "{}", result.content);
    }

    #[cfg(unix)]
    #[tokio::test]
    async fn a_dropped_write_keeps_file_access_until_it_finishes() {
        let temp = tempfile::tempdir().unwrap();
        let ctx = crate::test_support::tool_context(temp.path().to_path_buf());
        let pipe = temp.path().join("pipe");
        let made = std::process::Command::new("mkfifo").arg(&pipe).status();
        assert!(made.unwrap().success());
        let access = write_files(&ctx).await;
        let guard = ctx.tool_runtime.begin_mimir_file_write(&pipe);
        let write = access.write(pipe.clone(), "text".into(), guard);
        let gave_up = tokio::time::timeout(std::time::Duration::from_millis(50), write)
            .await
            .is_err();
        drop(access);
        let held = ctx.tool_runtime.file_access().0.try_read().is_err();
        let reader = std::thread::spawn(move || std::fs::read_to_string(pipe).unwrap());
        let reopened = tokio::time::timeout(std::time::Duration::from_secs(5), read_files(&ctx))
            .await
            .is_ok();
        assert_eq!(reader.join().unwrap(), "text");
        assert!(gave_up);
        assert!(held, "the unfinished write holds file access");
        assert!(reopened, "access returns once the write finishes");
    }
}
