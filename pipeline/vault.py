"""The person's vault, for the scripts in pipeline/ that work their summaries out from it.

  import vault                    (after putting pipeline/ on sys.path)
  con = vault.open()              read-only; None when there is no vault yet
  vault.has(con, 'cpap_str')      whether a table or view is there
  vault.home_clock(utc_seconds)   'YYYY-MM-DD HH:MM:SS' on the home clock

The vault is health.sqlite in the person's folder (VAULT_HOME), or the file VAULT_LOADING names: a load works on a copy and
only replaces the vault once every step has run. The summaries read what the vault holds and never the original files.
"""
import os, sqlite3, datetime as dt, zoneinfo
import originals

PATH = os.environ.get('VAULT_LOADING') or os.path.join(originals.ME, 'health.sqlite')
_zone = None


def open():
    if not os.path.exists(PATH): return None
    return sqlite3.connect(f'file:{PATH}?mode=ro', uri=True)


def has(con, name):
    return con is not None and con.execute("SELECT 1 FROM sqlite_master WHERE name=? AND type IN ('table','view')", (name,)).fetchone() is not None


def home_clock(utc):
    """A universal time in seconds, as the home clock reads it. The vault's own clock columns follow the person on trips;
    the summaries group by the home clock, as the exports write every time."""
    global _zone
    if _zone is None: _zone = zoneinfo.ZoneInfo(originals.SRC['home_time_zone'])
    return dt.datetime.fromtimestamp(utc, _zone).strftime('%Y-%m-%d %H:%M:%S')
