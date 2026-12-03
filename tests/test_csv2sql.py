import sqlite3
from pathlib import Path

import pytest

from csv2sql.cli import main
from csv2sql.core import cargar, generar_sql, inferir_relaciones, leer_csv, tipo_sql
from csv2sql.infer import identificador, inferir_columna, nombres_unicos


def escribir(ruta: Path, texto: str, encoding: str = "utf-8") -> Path:
    ruta.write_bytes(texto.encode(encoding))
    return ruta


@pytest.fixture
def tienda(tmp_path):
    clientes = escribir(tmp_path / "clientes.csv",
                        "ID,Nombre Completo,Ciudad,Código DANE,Activo,Fecha Registro\n"
                        "1,Ana Pérez,Bogotá,11001,sí,2024-01-15\n"
                        "2,Luis O'Neil,Medellín,05001,no,15/02/2024\n"
                        "3,Marta Ruiz,,05001,si,2024-03-01\n")
    pedidos = escribir(tmp_path / "pedidos.csv",
                       "id;cliente_id;total;creado\n"
                       "10;1;125000.50;2024-04-01 10:30:00\n"
                       "11;2;99.9;2024-04-02 08:00:00\n"
                       "12;1;;2024-04-03 17:45:10\n")
    return clientes, pedidos


@pytest.mark.parametrize("valores, tipo", [
    (["1", "2", "300"], "integer"),
    (["1", "0", "1"], "integer"),
    (["3000000000"], "bigint"),
    (["1.5", "2", "-3.25"], "decimal"),
    (["si", "no", "SÍ"], "boolean"),
    (["2024-01-01", "31/12/2023"], "date"),
    (["2024-01-01 10:00:00", "2024-01-02"], "datetime"),
    (["05001", "11001"], "text"),
    (["abc", "1"], "text"),
])
def test_inferencia_de_tipos(valores, tipo):
    assert inferir_columna("c", "c", valores).tipo == tipo


def test_decimal_con_coma():
    c = inferir_columna("v", "v", ["1.234,56", "10,5", "7"], separador_decimal=",")
    assert (c.tipo, c.precision, c.escala) == ("decimal", 6, 2)
    assert inferir_columna("v", "v", ["1,5"]).tipo == "text"  # sin --decimal , no se adivina


def test_nulos_y_unicidad():
    c = inferir_columna("x", "x", ["1", "", "NULL", "2"])
    assert c.nullable and not c.unica and c.tipo == "integer"
    assert inferir_columna("x", "x", ["a", "b"]).unica
    assert inferir_columna("x", "x", ["", ""]).nullable


def test_booleana_nunca_es_unica():
    assert not inferir_columna("activo", "activo", ["si", "no"]).unica


def test_identificadores():
    assert identificador("Código DANE") == "codigo_dane"
    assert identificador("fechaRegistro") == "fecha_registro"
    assert identificador("2024 ventas") == "c_2024_ventas"
    assert nombres_unicos(["Nombre", "nombre", "NOMBRE"]) == ["nombre", "nombre_2", "nombre_3"]


def test_encoding_latin1_y_delimitador(tmp_path):
    f = escribir(tmp_path / "x.csv", "año|descripción\n2024|Educación\n", "cp1252")
    enc, filas = leer_csv(f)
    assert enc == ["año", "descripción"] and filas == [["2024", "Educación"]]


def test_esquema_relaciones_y_pk(tienda):
    tablas = cargar(list(tienda))
    inferir_relaciones(tablas)
    clientes, pedidos = tablas
    assert clientes.pk == "id" and pedidos.pk == "id"
    assert clientes.columna("codigo_dane").tipo == "text"
    assert clientes.columna("activo").tipo == "boolean"
    assert clientes.columna("ciudad").nullable
    assert pedidos.columna("cliente_id").referencia == ("clientes", "id")
    assert pedidos.columna("total").tipo == "decimal"
    assert tipo_sql(pedidos.columna("total"), "postgres") == "NUMERIC(8,2)"
    assert pedidos.columna("creado").tipo == "datetime"


def test_fk_no_se_infiere_si_hay_huerfanos(tmp_path, tienda):
    escribir(tmp_path / "pedidos.csv", "id,cliente_id\n1,1\n2,99\n")
    tablas = cargar(list(tienda))
    inferir_relaciones(tablas)
    assert tablas[1].columna("cliente_id").referencia is None


def test_sql_carga_en_sqlite_con_fk(tienda):
    tablas = cargar([tienda[1], tienda[0]])  # el orden de entrada no importa
    inferir_relaciones(tablas)
    sql = generar_sql(tablas, "sqlite", lote=2)
    assert sql.index('CREATE TABLE "clientes"') < sql.index('CREATE TABLE "pedidos"')
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(sql)
    assert conn.execute("SELECT count(*) FROM pedidos").fetchone()[0] == 3
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert conn.execute("SELECT nombre_completo FROM clientes WHERE id = 2").fetchone()[0] == "Luis O'Neil"
    assert conn.execute("SELECT fecha_registro FROM clientes WHERE id = 2").fetchone()[0] == "2024-02-15"
    assert conn.execute("SELECT codigo_dane FROM clientes WHERE id = 2").fetchone()[0] == "05001"
    assert conn.execute("SELECT activo FROM clientes WHERE id = 3").fetchone()[0] == 1
    assert conn.execute("SELECT total FROM pedidos WHERE id = 12").fetchone()[0] is None


def test_postgres_y_mysql(tienda):
    tablas = cargar(list(tienda))
    inferir_relaciones(tablas)
    pg = generar_sql(tablas, "postgres")
    assert '"activo" BOOLEAN NOT NULL' in pg and "TRUE" in pg
    assert 'FOREIGN KEY ("cliente_id") REFERENCES "clientes" ("id")' in pg
    assert 'CREATE INDEX "ix_pedidos_cliente_id"' in pg
    assert '"creado" TIMESTAMP NOT NULL' in pg
    my = generar_sql(tablas, "mysql", solo_esquema=True)
    assert "CREATE TABLE `clientes`" in my and "DATETIME" in my and "INSERT" not in my


def test_excel(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from datetime import date
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "Productos"
    hoja.append(["codigo", "precio", "vence"])
    hoja.append(["P01", 1500.0, date(2025, 1, 31)])
    hoja.append(["P02", 2500.5, date(2025, 2, 28)])
    ruta = tmp_path / "inventario.xlsx"
    libro.save(ruta)
    (t,) = cargar([ruta])
    assert t.nombre == "productos" and t.pk == "codigo"
    assert t.columna("precio").tipo == "decimal" and t.columna("vence").tipo == "date"


def test_cli(tienda, tmp_path, capsys):
    assert main([str(tienda[0]), str(tienda[1]), "--inspeccionar"]) == 0
    out = capsys.readouterr().out
    assert "FK -> clientes.id" in out and "encabezado: 'Código DANE'" in out
    salida = tmp_path / "seed.sql"
    assert main([str(p) for p in tienda] + ["-d", "sqlite", "-o", str(salida)]) == 0
    assert "2 tabla(s), 6 fila(s)" in capsys.readouterr().err
    sqlite3.connect(":memory:").executescript(salida.read_text(encoding="utf-8"))
    assert main([str(tienda[0]), "--tabla", "personas", "--pk", "Nombre Completo", "--solo-esquema"]) == 0
    out = capsys.readouterr().out
    assert 'CREATE TABLE "personas"' in out and 'PRIMARY KEY ("nombre_completo")' in out


def test_cli_errores(tmp_path, tienda, capsys):
    assert main([str(tmp_path / "no.csv")]) == 2
    assert main([str(tienda[0]), "--pk", "inexistente"]) == 2
    vacio = escribir(tmp_path / "vacio.csv", "\n\n")
    assert main([str(vacio)]) == 2
    assert main([str(tienda[0]), "--lote", "0"]) == 2
    assert "csv2sql:" in capsys.readouterr().err
