"""Restricted reader provisioning and privilege checks. No model-generated SQL here."""

from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from .config import UserError

# Reject unexpected inherited privileges, including privileges granted to PUBLIC.
ROLE_CHECK = """
select not (r.rolsuper or r.rolcreatedb or r.rolcreaterole or r.rolreplication
            or r.rolbypassrls) and r.rolcanlogin
and pg_has_role(current_user,'technocraft_assistant_reader','MEMBER')
and not exists (
    select from pg_roles other where other.rolname not in
    (current_user,'technocraft_assistant_reader')
    and pg_has_role(current_user,other.oid,'MEMBER'))
and not exists (
    select from pg_class c join pg_namespace n on n.oid=c.relnamespace
    where n.nspname not in ('pg_catalog','information_schema')
    and n.nspname not like 'pg_toast%' and n.nspname not like 'pg_temp_%'
    and c.relkind in ('r','p','v','m','f') and (
        c.relowner=r.oid
        or has_table_privilege(current_user,c.oid,
                               'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
        or (n.nspname<>'assistant' and
            has_any_column_privilege(current_user,c.oid,'SELECT'))))
and not exists (select from pg_namespace n
                where n.nspname not like 'pg_temp_%'
                and has_schema_privilege(current_user,n.oid,'CREATE'))
and not exists (select from pg_database d where d.datdba=r.oid)
and has_table_privilege(current_user,'assistant.activity','SELECT')
and has_table_privilege(current_user,'assistant.anomalies','SELECT')
and has_table_privilege(current_user,'assistant.data_status','SELECT') as safe
from pg_roles r where r.rolname=current_user
"""


def provision_reader(store, settings):
    """Create a clean dedicated login, or validate an existing one without widening it."""
    if not settings.assistant_database_url:
        return
    params = conninfo_to_dict(settings.assistant_database_url)
    name, password = params.get("user", ""), params.get("password", "")
    if not name or not password or name.startswith("pg_"):
        raise UserError("ASSISTANT_DATABASE_URL requires a dedicated login and password")
    setup = conninfo_to_dict(settings.setup_database_url or settings.database_url)
    if name == setup.get("user") or params.get("dbname") != setup.get("dbname"):
        raise UserError("Assistant login must be separate and use the same database")
    with store.connection() as conn:
        exists = conn.execute("select 1 from pg_roles where rolname=%s", (name,)).fetchone()
        if not exists:
            conn.execute(
                sql.SQL(
                    "create role {} login password {} nosuperuser nocreatedb "
                    "nocreaterole noreplication nobypassrls"
                ).format(sql.Identifier(name), sql.Literal(password))
            )
            conn.execute(
                sql.SQL("grant technocraft_assistant_reader to {}").format(sql.Identifier(name))
            )
        conn.execute(sql.SQL("set local role {}").format(sql.Identifier(name)))
        if not conn.execute(ROLE_CHECK).fetchone()["safe"]:
            raise UserError("Assistant login has unsafe privileges; provision a clean reader login")
        conn.execute("reset role")
        conn.execute(
            sql.SQL("alter role {} set default_transaction_read_only=on").format(
                sql.Identifier(name)
            )
        )
