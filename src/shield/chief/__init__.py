"""The Chief of Staff's knowledge: official sources, curated rules checked
against them, and official news relevant to your documents.

- ``sources.toml``: the official pages and feeds (public; nothing about you
  is sent to read them).
- ``rules/*.toml``: rules written by hand from those pages, each with the
  exact wording that must still be on the page for the rule to count as
  verified. A model never writes or changes a rule.
- ``kb.py``: a local database of page snapshots, rule checks and news.
- ``refresh.py``: fetch, check, collect news (``shield chief refresh``).
- ``travel.py``: rules applied to your records (automatic visa
  revalidation for Canada and Mexico trips).
"""
