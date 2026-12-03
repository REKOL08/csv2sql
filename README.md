# csv2sql

[![CI](https://github.com/REKOL08/csv2sql/actions/workflows/ci.yml/badge.svg)](https://github.com/REKOL08/csv2sql/actions/workflows/ci.yml)
[![Licencia: MIT](https://img.shields.io/badge/licencia-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)

**Convierte CSV y Excel en SQL listo para cargar.** Le das uno o varios archivos y csv2sql infiere los tipos de
cada columna, los nulos, la llave primaria y **las llaves foráneas entre archivos**. Luego genera `CREATE TABLE` +
`INSERT` para PostgreSQL, MySQL o SQLite, en el orden correcto para que las FK no fallen.

Pensado para los archivos que de verdad llegan: exportaciones de Excel en Windows-1252, separador `;`, decimales
con coma (`1.234,56`), fechas `15/02/2024`, "sí/no", y códigos con ceros a la izquierda que **no** deben volverse
números (`05001` sigue siendo `05001`). Sin dependencias; Excel es opcional.

## Instalación

```bash
pip install git+https://github.com/REKOL08/csv2sql@v0.1.0
# con soporte para .xlsx
pip install "csv2sql[excel] @ git+https://github.com/REKOL08/csv2sql@v0.1.0"
```

## Uso

```bash
csv2sql clientes.csv pedidos.csv --inspeccionar       # revisa lo que infirió
csv2sql clientes.csv pedidos.csv -o carga.sql         # PostgreSQL por defecto
csv2sql ventas.csv -d mysql --decimal , --tabla ventas_2024
csv2sql inventario.xlsx -d sqlite | sqlite3 inventario.db   # cada hoja es una tabla
csv2sql datos.csv --solo-esquema --pk codigo
```

`--inspeccionar` muestra el esquema inferido:

```
clientes  (2 filas, desde clientes.csv)  PK: id
  id                     INTEGER         única | encabezado: 'ID'                 ej: 1, 2
  nombre_completo        VARCHAR(10)     única | encabezado: 'Nombre Completo'    ej: Ana Pérez, Luis Gómez
  codigo_dane            VARCHAR(10)     única | encabezado: 'Código DANE'        ej: 11001, 05001
  activo                 BOOLEAN         encabezado: 'Activo'                     ej: sí, no

pedidos  (2 filas, desde pedidos.csv)  PK: id
  id                     INTEGER         única                                    ej: 10, 11
  cliente_id             INTEGER         FK -> clientes.id                        ej: 1, 2
  total                  NUMERIC(8,2)                                             ej: 125000.50, 99.9
```

Y el SQL generado:

```sql
CREATE TABLE "clientes" (
    "id" INTEGER NOT NULL,
    "nombre_completo" VARCHAR(10) NOT NULL,
    "codigo_dane" VARCHAR(10) NOT NULL,
    "activo" BOOLEAN NOT NULL,
    PRIMARY KEY ("id")
);

CREATE TABLE "pedidos" (
    "id" INTEGER NOT NULL,
    "cliente_id" INTEGER NOT NULL,
    "total" NUMERIC(8,2) NOT NULL,
    PRIMARY KEY ("id"),
    FOREIGN KEY ("cliente_id") REFERENCES "clientes" ("id")
);
CREATE INDEX "ix_pedidos_cliente_id" ON "pedidos" ("cliente_id");

INSERT INTO "clientes" ("id", "nombre_completo", "codigo_dane", "activo") VALUES
  (1, 'Ana Pérez', '11001', TRUE),
  (2, 'Luis Gómez', '05001', FALSE);
...
```

## Cómo infiere

| Qué | Regla |
|---|---|
| Nombres | Encabezados a `snake_case` sin tildes (`Código DANE` → `codigo_dane`); duplicados con sufijo. |
| Tipos | `boolean` (si/no, true/false, verdadero/falso), `integer`, `bigint`, `decimal(p,s)`, `date`, `datetime`, `varchar(n)` o `text`. Gana el tipo más específico en el que caben **todos** los valores. |
| Ceros a la izquierda | `05001`, `007`: texto, nunca número. |
| Nulos | Vacío, `NULL`, `NA`, `N/A`, `-`. Si una columna no tiene nulos, queda `NOT NULL`. |
| Llave primaria | `id`, `<tabla>_id`, `id_<tabla>` o `codigo`, si es única y sin nulos. O la que indiques con `--pk`. |
| Llaves foráneas | Columna `<otra_tabla>_id` (o con el nombre de la PK de otra tabla) cuyos valores existen **todos** en esa PK. Crea además el índice de la FK. |
| Archivo | UTF-8 (con o sin BOM) o Windows-1252; delimitador `,` `;` `|` o tabulación, detectado solo. |

Desde Python:

```python
from pathlib import Path
from csv2sql import cargar, inferir_relaciones, generar_sql

tablas = cargar([Path("clientes.csv"), Path("pedidos.csv")], separador_decimal=",")
inferir_relaciones(tablas)
print(generar_sql(tablas, "postgres", lote=1000))
```

## Limitaciones

- Carga todo el archivo en memoria: va bien hasta cientos de miles de filas. Para volúmenes mayores, usa
  `--solo-esquema` y carga los datos con `COPY` o `LOAD DATA`.
- Las FK se infieren por nombre y contenido; revisa `--inspeccionar` antes de usar el SQL en producción.

## Desarrollo

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
```

---

## English summary

**csv2sql** turns CSV and Excel files into ready-to-load SQL (`CREATE TABLE` + `INSERT`) for PostgreSQL, MySQL
or SQLite. It infers column types, nullability, primary keys and **foreign keys across files**, orders tables so
foreign keys load cleanly, and handles real-world exports: Windows-1252 encoding, `;` delimiters, comma decimals,
`dd/mm/yyyy` dates, yes/no booleans in Spanish, and leading-zero codes kept as text. Zero dependencies (Excel via
the optional `[excel]` extra). MIT licensed.
