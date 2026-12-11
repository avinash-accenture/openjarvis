import pytest

import shield.lists.names as names
import shield.lists.store as store_mod


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    monkeypatch.setattr(names, "settings", lambda: names._Defaults())
    monkeypatch.setattr(store_mod, "_store", None)
    s = store_mod.ListsStore(tmp_path / "lists.db")
    s.ensure_lists(names._Defaults.stores, "Groceries")
    monkeypatch.setattr(store_mod, "get_store", lambda: s)
    import shield.lists as pkg

    monkeypatch.setattr(pkg, "get_store", lambda: s)
    yield s
    s.close()
