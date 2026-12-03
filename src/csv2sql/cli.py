"""CLI: csv2sql archivos... [opciones]."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .core import DIALECTOS, cargar, describir, generar_sql, inferir_relaciones


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="csv2sql",
        description="Convierte CSV y Excel en CREATE TABLE + INSERT, infiriendo tipos, llaves primarias y foráneas.",
    )
    p.add_argument("archivos", nargs="+", type=Path, help="Archivos .csv, .tsv, .txt o .xlsx (cada uno es una tabla)")
    p.add_argument("-d", "--dialecto", choices=DIALECTOS, default="postgres")
    p.add_argument("-o", "--salida", type=Path, help="Archivo .sql de salida (por defecto, la terminal)")
    p.add_argument("--inspeccionar", action="store_true", help="Solo muestra el esquema inferido")
    p.add_argument("--solo-esquema", action="store_true", help="Genera CREATE TABLE sin INSERT")
    p.add_argument("--sin-fk", action="store_true", help="No inferir llaves foráneas entre archivos")
    p.add_argument("--decimal", choices=[".", ","], default=".",
                   help="Separador decimal de los datos. Usa ',' para valores como 1.234,56")
    p.add_argument("--delimitador", help="Delimitador del CSV (por defecto se detecta: , ; | o tabulación)")
    p.add_argument("--encoding", help="Codificación (por defecto UTF-8 y, si falla, Windows-1252)")
    p.add_argument("--tabla", help="Nombre de la tabla (solo con un archivo)")
    p.add_argument("--pk", help="Columna de llave primaria (solo con un archivo)")
    p.add_argument("--lote", type=int, default=500, help="Filas por sentencia INSERT")
    p.add_argument("-V", "--version", action="version", version=f"csv2sql {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = _parser().parse_args(argv)
    try:
        for ruta in args.archivos:
            if not ruta.is_file():
                raise ValueError(f"No existe el archivo {ruta}")
        if args.lote < 1:
            raise ValueError("--lote debe ser >= 1")
        tablas = cargar(args.archivos, args.decimal, args.delimitador, args.encoding, args.tabla, args.pk)
        if not args.sin_fk:
            inferir_relaciones(tablas)
        if args.inspeccionar:
            sys.stdout.write(describir(tablas))
            return 0
        sql = generar_sql(tablas, args.dialecto, args.solo_esquema, not args.sin_fk, args.lote, args.decimal)
        if args.salida:
            args.salida.write_text(sql, encoding="utf-8")
            filas = sum(len(t.filas) for t in tablas)
            print(f"csv2sql: {len(tablas)} tabla(s), {filas} fila(s) -> {args.salida}", file=sys.stderr)
        else:
            sys.stdout.write(sql)
        return 0
    except (ValueError, OSError) as exc:
        print(f"csv2sql: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
