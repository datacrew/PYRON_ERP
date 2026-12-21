"""Unveränderlichkeit auf Datenbankebene (PostgreSQL), P6 B3 – geprüft von ``manage.py erp_pruefen``.

* ``mcp_protokoll_unveraenderlich``: Einträge des MCP-Protokolls können nur angelegt, weder geändert noch gelöscht
  werden (auch nicht über SQL oder das Django-Admin).
* ``mcp_zugang_widerruf_endgueltig``: MCP-Zugänge sind nie löschbar; ein widerrufener Zugang ist unveränderlich
  (kein Reaktivieren, kein neues Token, keine geänderten Freigaben) – ein Widerruf ist endgültig.
"""
from django.db import migrations

SQL_AN = r"""
CREATE OR REPLACE FUNCTION mcp_protokoll_unveraenderlich() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'MCP-Protokoll ist unveränderlich (% verboten)', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS mcp_protokoll_unveraenderlich ON mcp_mcpprotokoll;
CREATE TRIGGER mcp_protokoll_unveraenderlich BEFORE UPDATE OR DELETE ON mcp_mcpprotokoll
  FOR EACH ROW EXECUTE FUNCTION mcp_protokoll_unveraenderlich();

CREATE OR REPLACE FUNCTION mcp_zugang_widerruf_endgueltig() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'MCP-Zugänge werden nicht gelöscht, sondern widerrufen';
  END IF;
  IF OLD.widerrufen_am IS NOT NULL THEN
    RAISE EXCEPTION 'MCP-Zugang % ist widerrufen und damit unveränderlich', OLD.name;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS mcp_zugang_widerruf_endgueltig ON mcp_mcpzugang;
CREATE TRIGGER mcp_zugang_widerruf_endgueltig BEFORE UPDATE OR DELETE ON mcp_mcpzugang
  FOR EACH ROW EXECUTE FUNCTION mcp_zugang_widerruf_endgueltig();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS mcp_protokoll_unveraenderlich ON mcp_mcpprotokoll;
DROP FUNCTION IF EXISTS mcp_protokoll_unveraenderlich();
DROP TRIGGER IF EXISTS mcp_zugang_widerruf_endgueltig ON mcp_mcpzugang;
DROP FUNCTION IF EXISTS mcp_zugang_widerruf_endgueltig();
"""


def _ausfuehren(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


class Migration(migrations.Migration):
    dependencies = [("mcp", "0001_initial")]
    operations = [migrations.RunPython(_ausfuehren(SQL_AN), _ausfuehren(SQL_AUS))]
