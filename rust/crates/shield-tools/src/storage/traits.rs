//! MemoryBackend trait for all storage backends.

use shield_core::{ShieldError, RetrievalResult};
use serde_json::Value;

pub trait MemoryBackend: Send + Sync {
    fn backend_id(&self) -> &str;
    fn store(
        &self,
        content: &str,
        source: &str,
        metadata: Option<&Value>,
    ) -> Result<String, ShieldError>;
    fn retrieve(
        &self,
        query: &str,
        top_k: usize,
    ) -> Result<Vec<RetrievalResult>, ShieldError>;
    fn delete(&self, doc_id: &str) -> Result<bool, ShieldError>;
    fn clear(&self) -> Result<(), ShieldError>;
    fn count(&self) -> Result<usize, ShieldError>;
}
