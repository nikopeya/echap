"""
Adaptateur de persistance universel pour ÉCHAP :
- SQLite en local par défaut
- PostgreSQL (Neon Lakebase) lorsque DATABASE_URL ou DATABASE_URL_UNPOOLED est configuré
- Support Neon Object Storage (S3 S3Client / boto3) pour les documents volumineux et exports
"""

import os
import threading
from typing import Any, Dict, List, Optional, Tuple

_db_backend = None
_schema_lock = threading.Lock()
_schema_initialized = False

# Cache boto3 S3 client
_s3_client = None


def get_database_backend() -> str:
    """Détermine si on utilise PostgreSQL (Neon) ou SQLite."""
    global _db_backend
    if _db_backend is None:
        db_url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_URL_UNPOOLED", "")
        if db_url.startswith("postgresql://") or db_url.startswith("postgres://"):
            _db_backend = "postgres"
        else:
            _db_backend = "sqlite"
    return _db_backend


def get_s3_storage_client():
    """Retourne un client S3 (boto3) configuré pour Neon Object Storage si disponible."""
    global _s3_client
    if _s3_client is not None:
        return _s3_client

    endpoint = os.environ.get("AWS_ENDPOINT_URL_S3")
    access_key = os.environ.get("AWS_ACCESS_KEY_ID")
    secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY")
    region = os.environ.get("AWS_REGION", "eu-central-1")

    if endpoint and access_key and secret_key:
        try:
            import boto3
            _s3_client = boto3.client(
                "s3",
                endpoint_url=endpoint,
                region_name=region,
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key
            )
            return _s3_client
        except Exception as e:
            print(f"[NEON S3 INIT WARNING] {e}")
            return None
    return None


class NeonRow:
    """Wrapper pour les lignes Postgres offrant l'accès par nom de colonne ou par index."""
    def __init__(self, dict_row):
        self._dict = dict(dict_row)
        self._values = list(dict_row.values())

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return self._dict[key]

    def get(self, key, default=None):
        return self._dict.get(key, default)

    def keys(self):
        return self._dict.keys()

    def values(self):
        return self._dict.values()

    def items(self):
        return self._dict.items()

    def __contains__(self, key):
        return key in self._dict

    def __iter__(self):
        return iter(self._dict)

    def __len__(self):
        return len(self._dict)

    def __repr__(self):
        return repr(self._dict)


class NeonCursor:
    """Cursor wrapper pour uniformiser le comportement SQLite et Postgres (psycopg2)."""
    def __init__(self, raw_cursor):
        self._cur = raw_cursor
        self.lastrowid = None

    def execute(self, query: str, params: Optional[Tuple[Any, ...]] = None):
        # Conversion des paramètres ? en %s pour PostgreSQL
        converted_query = query
        if "?" in converted_query:
            converted_query = converted_query.replace("?", "%s")

        # Support de lastrowid pour les INSERT Postgres
        is_insert = converted_query.strip().upper().startswith("INSERT INTO")
        has_returning = "RETURNING" in converted_query.upper()

        if is_insert and not has_returning:
            # On ajoute RETURNING id pour récupérer l'ID auto-généré
            converted_query = f"{converted_query.rstrip().rstrip(';')} RETURNING id"
            if params:
                self._cur.execute(converted_query, params)
            else:
                self._cur.execute(converted_query)
            try:
                row = self._cur.fetchone()
                if row:
                    self.lastrowid = row[0] if isinstance(row, tuple) else row.get("id")
            except Exception:
                pass
            return self

        if params:
            self._cur.execute(converted_query, params)
        else:
            self._cur.execute(converted_query)
        return self

    def fetchone(self):
        row = self._cur.fetchone()
        if row is None:
            return None
        if isinstance(row, dict) or hasattr(row, "keys"):
            return NeonRow(row)
        return row

    def fetchall(self):
        rows = self._cur.fetchall()
        return [NeonRow(r) if (isinstance(r, dict) or hasattr(r, "keys")) else r for r in rows]

    def close(self):
        try:
            self._cur.close()
        except Exception:
            pass


class NeonConnection:
    """Connection wrapper garantissant la parité d'API entre psycopg2 et sqlite3."""
    def __init__(self, raw_conn):
        self._conn = raw_conn

    def cursor(self):
        import psycopg2.extras
        raw_cur = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        return NeonCursor(raw_cur)

    def execute(self, query: str, params: Optional[Tuple[Any, ...]] = None):
        cur = self.cursor()
        cur.execute(query, params)
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        try:
            self._conn.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type is None:
            self._conn.commit()
        else:
            self._conn.rollback()
