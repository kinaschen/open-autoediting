use std::sync::{
    atomic::{AtomicBool, AtomicU32, Ordering},
    Arc, Mutex,
};

#[derive(Clone, Default)]
pub struct PipelineProcessState {
    pid: Arc<AtomicU32>,
    active: Arc<Mutex<bool>>,
    finished: Arc<AtomicBool>,
    pub cancel_requested: Arc<AtomicBool>,
}

struct ActiveTask(PipelineProcessState);

impl Drop for ActiveTask {
    fn drop(&mut self) {
        // Clear the previous PID before allowing another task to claim the slot.
        let mut active = self.0.active.lock().unwrap_or_else(|e| e.into_inner());
        self.0.pid.store(0, Ordering::SeqCst);
        self.0.cancel_requested.store(false, Ordering::SeqCst);
        *active = false;
    }
}

impl PipelineProcessState {
    fn acquire(&self) -> Result<ActiveTask, String> {
        let mut active = self.active.lock().unwrap_or_else(|e| e.into_inner());
        if *active {
            return Err("已有视频任务正在运行。".to_owned());
        }
        self.finished.store(false, Ordering::SeqCst);
        *active = true;
        Ok(ActiveTask(self.clone()))
    }

    // Serialize cancellation with task handoff. A late cancel must not affect the next task.
    pub fn request_cancel(
        &self,
        stop: impl FnOnce(u32) -> Result<(), String>,
    ) -> Result<(), String> {
        let active = self.active.lock().unwrap_or_else(|e| e.into_inner());
        if !*active || self.finished.load(Ordering::SeqCst) {
            return Err("当前没有可取消的任务。".to_owned());
        }
        let pid = self.pid.load(Ordering::SeqCst);
        if pid != 0 {
            stop(pid)?;
        }
        self.cancel_requested.store(true, Ordering::SeqCst);
        Ok(())
    }

    pub fn register_child(&self, pid: u32) -> bool {
        let _active = self.active.lock().unwrap_or_else(|e| e.into_inner());
        self.pid.store(pid, Ordering::SeqCst);
        self.cancel_requested.load(Ordering::SeqCst)
    }

    pub fn child_finished(&self) {
        let _active = self.active.lock().unwrap_or_else(|e| e.into_inner());
        self.finished.store(true, Ordering::SeqCst);
        self.pid.store(0, Ordering::SeqCst);
    }

    pub async fn run_exclusive<T: Send + 'static>(
        &self,
        job: impl FnOnce(Self) -> Result<T, String> + Send + 'static,
    ) -> Result<T, String> {
        let guard = self.acquire()?;
        tauri::async_runtime::spawn_blocking(move || {
            let result = job(guard.0.clone());
            drop(guard);
            result
        })
        .await
        .map_err(|error| error.to_string())?
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn task_slot_resets_after_unwind() {
        let state = PipelineProcessState::default();
        let result = std::panic::catch_unwind(|| {
            let _guard = state.acquire().unwrap();
            assert!(state.acquire().is_err());
            state.pid.store(42, Ordering::SeqCst);
            state
                .request_cancel(|pid| {
                    assert_eq!(pid, 42);
                    Ok(())
                })
                .unwrap();
            panic!("worker stopped");
        });
        assert!(result.is_err());
        assert!(state.request_cancel(|_| Ok(())).is_err());
        let _next = state.acquire().unwrap();
        assert_eq!(state.pid.load(Ordering::SeqCst), 0);
        assert!(!state.cancel_requested.load(Ordering::SeqCst));
    }

    #[test]
    fn failed_stop_and_late_cancel_do_not_mark_task_cancelled() {
        let state = PipelineProcessState::default();
        let guard = state.acquire().unwrap();
        assert!(!state.register_child(42));
        assert!(state.request_cancel(|_| Err("failed".into())).is_err());
        state.child_finished();
        assert!(state.request_cancel(|_| panic!()).is_err());
        assert!(!state.cancel_requested.load(Ordering::SeqCst));
        drop(guard);
        let _next = state.acquire().unwrap();
        state.request_cancel(|_| panic!()).unwrap();
        assert!(state.register_child(43));
    }
}
