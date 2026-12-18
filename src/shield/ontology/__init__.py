"""About me: the people, places and responsibilities in your life, on this
Mac only (``~/.shield/ontology.db``). See docs/personal/about-me.md."""

from shield.ontology.store import (
    Entity,
    OntologyError,
    OntologyStore,
    get_store,
    load_vocabulary,
)

__all__ = ["Entity", "OntologyError", "OntologyStore", "get_store", "load_vocabulary"]
