import pytest

from shield.personal_memory.store import MemoryStore


@pytest.fixture
def memory_store(tmp_path, monkeypatch):
    store = MemoryStore(tmp_path / "memory.db", audit_file=tmp_path / "memory.jsonl")
    monkeypatch.setattr("shield.personal_memory.store.get_store", lambda: store)
    monkeypatch.setattr("shield.personal_memory.get_store", lambda: store)
    yield store
    store.close()
