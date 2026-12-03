"""Lectura de archivos, detección de relaciones y generación de SQL."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

from .infer import (
    VERDADEROS,
    Columna,
    a_decimal,
    a_fecha,
    a_fecha_hora,
    elegir_pk,
    es_nulo,
    identificador,
    inferir_columna,
    nombres_unicos,
)

DIALECTOS = ("postgres", "mysql", "sqlite")


@dataclass
class Tabla:
    nombre: str
    columnas: list[Columna]
    filas: list[list[str]] = field(repr=False)
    pk: str | None = None
    origen: str = ""

    def columna(self, nombre: str) -> Columna:
        return next(c for c in self.columnas if c.nombre == nombre)

    def valores(self, nombre: str) -> list[str]:
        i = [c.nombre for c in self.columnas].index(nombre)
        return [f[i] for f in self.filas]


# ---------------------------------------------------------------------------- lectura


def leer_texto(ruta: Path, encoding: str | None = None) -> tuple[str, str]:
    """Lee el archivo probando UTF-8 (con o sin BOM) y luego Latin-1, típico de exportaciones de Excel."""
    datos = ruta.read_bytes()
    for enc in ([encoding] if encoding else ["utf-8-sig", "cp1252", "latin-1"]):
        try:
            return datos.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise ValueError(f"No se pudo decodificar {ruta}")  # pragma: no cover - latin-1 nunca falla


def detectar_delimitador(texto: str) -> str:
    muestra = "\n".join(texto.splitlines()[:20])
    try:
        return csv.Sniffer().sniff(muestra, delimiters=",;|\t").delimiter
    except csv.Error:
        primera = muestra.splitlines()[0] if muestra else ""
        return max(",;|\t", key=primera.count)


def leer_csv(ruta: Path, delimitador: str | None = None, encoding: str | None = None) -> tuple[list[str], list[list[str]]]:
    texto, _ = leer_texto(ruta, encoding)
    delim = delimitador or detectar_delimitador(texto)
    filas = [f for f in csv.reader(io.StringIO(texto), delimiter=delim) if any(c.strip() for c in f)]
    if not filas:
        raise ValueError(f"{ruta} está vacío")
    encabezado, datos = filas[0], filas[1:]
    ancho = len(encabezado)
    normalizadas = [(f + [""] * ancho)[:ancho] for f in datos]
    return encabezado, normalizadas


def leer_excel(ruta: Path) -> list[tuple[str, list[str], list[list[str]]]]:
    """Devuelve (hoja, encabezado, filas) por cada hoja con datos. Requiere el extra ``[excel]``."""
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - depende del entorno
        raise ValueError("Para leer Excel instala el extra: pip install 'csv2sql[excel]'") from exc
    libro = load_workbook(ruta, read_only=True, data_only=True)
    hojas = []
    for hoja in libro.worksheets:
        filas = [["" if v is None else _celda(v) for v in fila] for fila in hoja.iter_rows(values_only=True)]
        filas = [f for f in filas if any(c.strip() for c in f)]
        if filas:
            ancho = len(filas[0])
            hojas.append((hoja.title, filas[0], [(f + [""] * ancho)[:ancho] for f in filas[1:]]))
    libro.close()
    return hojas


def _celda(v) -> str:
    if hasattr(v, "isoformat"):
        texto = v.isoformat(sep=" ") if hasattr(v, "hour") else v.isoformat()
        return texto.replace(" 00:00:00", "") if texto.endswith(" 00:00:00") else texto
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def construir_tabla(nombre: str, encabezado: list[str], filas: list[list[str]], separador_decimal: str = ".",
                    pk: str | None = None, origen: str = "") -> Tabla:
    nombres = nombres_unicos(encabezado)
    columnas = [inferir_columna(n, o, [f[i] for f in filas], separador_decimal)
                for i, (n, o) in enumerate(zip(nombres, encabezado))]
    tabla = Tabla(identificador(nombre), columnas, filas, origen=origen)
    tabla.pk = elegir_pk(tabla.nombre, columnas, pk)
    return tabla


def cargar(rutas: list[Path], separador_decimal: str = ".", delimitador: str | None = None,
           encoding: str | None = None, nombre_tabla: str | None = None, pk: str | None = None) -> list[Tabla]:
    tablas: list[Tabla] = []
    for ruta in rutas:
        if ruta.suffix.lower() in (".xlsx", ".xlsm"):
            for hoja, enc, filas in leer_excel(ruta):
                tablas.append(construir_tabla(hoja, enc, filas, separador_decimal, None, f"{ruta.name}:{hoja}"))
        else:
            enc, filas = leer_csv(ruta, delimitador, encoding)
            nombre = nombre_tabla if (nombre_tabla and len(rutas) == 1) else ruta.stem
            tablas.append(construir_tabla(nombre, enc, filas, separador_decimal, pk if len(rutas) == 1 else None,
                                          ruta.name))
    nombres = [t.nombre for t in tablas]
    if len(set(nombres)) != len(nombres):
        raise ValueError(f"Hay tablas con el mismo nombre: {nombres}")
    return tablas


# ---------------------------------------------------------------------------- relaciones


def inferir_relaciones(tablas: list[Tabla]) -> None:
    """Marca como FK las columnas cuyos valores existen todos en la PK de otra tabla.

    Candidatas: ``<tabla>_id``, ``id_<tabla>`` o una columna con el mismo nombre que la PK de la otra tabla.
    """
    for hija in tablas:
        for col in hija.columnas:
            if col.nombre == hija.pk:
                continue
            for padre in tablas:
                if padre is hija or not padre.pk:
                    continue
                singular = padre.nombre.removesuffix("s")
                nombres = {f"{padre.nombre}_id", f"{singular}_id", f"id_{padre.nombre}", f"id_{singular}"}
                if padre.pk != "id":
                    nombres.add(padre.pk)
                if col.nombre not in nombres:
                    continue
                pk_col = padre.columna(padre.pk)
                if pk_col.tipo != col.tipo and {pk_col.tipo, col.tipo} - {"integer", "bigint"}:
                    continue
                claves = set(padre.valores(padre.pk))
                hijos = {v.strip() for v in hija.valores(col.nombre) if not es_nulo(v)}
                if hijos and hijos <= claves:
                    col.referencia = (padre.nombre, padre.pk)
                    break


def orden_topologico(tablas: list[Tabla]) -> list[Tabla]:
    restantes = {t.nombre: t for t in tablas}
    orden: list[Tabla] = []
    while restantes:
        listas = [t for t in restantes.values()
                  if not any(c.referencia and c.referencia[0] in restantes and c.referencia[0] != t.nombre
                             for c in t.columnas)]
        if not listas:  # ciclo: se deja el resto en el orden original
            listas = list(restantes.values())
        for t in listas:
            orden.append(t)
            del restantes[t.nombre]
    return orden


# ---------------------------------------------------------------------------- SQL


def _q(nombre: str, dialecto: str) -> str:
    return f"`{nombre}`" if dialecto == "mysql" else f'"{nombre}"'


def tipo_sql(col: Columna, dialecto: str) -> str:
    t = col.tipo
    if dialecto == "sqlite":
        return {"boolean": "INTEGER", "integer": "INTEGER", "bigint": "INTEGER", "decimal": "NUMERIC",
                "date": "TEXT", "datetime": "TEXT"}.get(t, "TEXT")
    if t == "boolean":
        return "BOOLEAN"
    if t in ("integer", "bigint"):
        return t.upper()
    if t == "decimal":
        return f"NUMERIC({col.precision},{col.escala})" if dialecto == "postgres" else f"DECIMAL({col.precision},{col.escala})"
    if t == "date":
        return "DATE"
    if t == "datetime":
        return "TIMESTAMP" if dialecto == "postgres" else "DATETIME"
    if col.longitud <= 255:
        # margen para datos futuros: múltiplos de 10 hasta 50, luego potencias de dos
        n = max(10, -(-col.longitud // 10) * 10) if col.longitud <= 50 else min(255, 1 << (col.longitud - 1).bit_length())
        return f"VARCHAR({n})"
    return "TEXT"


def crear_tabla(tabla: Tabla, dialecto: str, con_fk: bool = True) -> str:
    lineas = []
    for c in tabla.columnas:
        linea = f"    {_q(c.nombre, dialecto)} {tipo_sql(c, dialecto)}"
        if not c.nullable:
            linea += " NOT NULL"
        lineas.append(linea)
    if tabla.pk:
        lineas.append(f"    PRIMARY KEY ({_q(tabla.pk, dialecto)})")
    if con_fk:
        for c in tabla.columnas:
            if c.referencia:
                lineas.append(f"    FOREIGN KEY ({_q(c.nombre, dialecto)}) REFERENCES "
                              f"{_q(c.referencia[0], dialecto)} ({_q(c.referencia[1], dialecto)})")
    sql = f"CREATE TABLE {_q(tabla.nombre, dialecto)} (\n" + ",\n".join(lineas) + "\n);"
    if con_fk:
        for c in tabla.columnas:
            if c.referencia:
                sql += (f"\nCREATE INDEX {_q('ix_' + tabla.nombre + '_' + c.nombre, dialecto)} ON "
                        f"{_q(tabla.nombre, dialecto)} ({_q(c.nombre, dialecto)});")
    return sql


def literal(valor: str, col: Columna, dialecto: str, separador_decimal: str = ".") -> str:
    if es_nulo(valor):
        return "NULL"
    v = valor.strip()
    if col.tipo == "boolean":
        verdadero = v.lower() in VERDADEROS
        if dialecto == "postgres":
            return "TRUE" if verdadero else "FALSE"
        return "1" if verdadero else "0"
    if col.tipo in ("integer", "bigint"):
        d = a_decimal(v, separador_decimal)
        return str(int(d)) if d is not None else str(int(v))
    if col.tipo == "decimal":
        return str(a_decimal(v, separador_decimal))
    if col.tipo == "date":
        return f"'{a_fecha(v).isoformat()}'"
    if col.tipo == "datetime":
        dt = a_fecha_hora(v)
        return f"'{dt.isoformat(sep=' ')}'" if dt else f"'{a_fecha(v).isoformat()} 00:00:00'"
    return "'" + valor.replace("'", "''") + "'"


def insertar(tabla: Tabla, dialecto: str, lote: int = 500, separador_decimal: str = ".") -> str:
    if not tabla.filas:
        return ""
    cols = ", ".join(_q(c.nombre, dialecto) for c in tabla.columnas)
    bloques = []
    for k in range(0, len(tabla.filas), lote):
        valores = ",\n  ".join(
            "(" + ", ".join(literal(v, c, dialecto, separador_decimal) for v, c in zip(f, tabla.columnas)) + ")"
            for f in tabla.filas[k:k + lote])
        bloques.append(f"INSERT INTO {_q(tabla.nombre, dialecto)} ({cols}) VALUES\n  {valores};")
    return "\n".join(bloques)


def generar_sql(tablas: list[Tabla], dialecto: str = "postgres", solo_esquema: bool = False, con_fk: bool = True,
                lote: int = 500, separador_decimal: str = ".") -> str:
    if dialecto not in DIALECTOS:
        raise ValueError(f"Dialecto desconocido: {dialecto}")
    orden = orden_topologico(tablas)
    partes = [f"-- Generado por csv2sql desde: {', '.join(t.origen or t.nombre for t in orden)}"]
    partes += [crear_tabla(t, dialecto, con_fk) for t in orden]
    if not solo_esquema:
        partes += [s for s in (insertar(t, dialecto, lote, separador_decimal) for t in orden) if s]
    return "\n\n".join(partes) + "\n"


def describir(tablas: list[Tabla]) -> str:
    """Resumen legible del esquema inferido."""
    out = []
    for t in orden_topologico(tablas):
        out.append(f"{t.nombre}  ({len(t.filas)} filas, desde {t.origen})  PK: {t.pk or '-'}")
        for c in t.columnas:
            extra = []
            if c.nullable:
                extra.append("nulos")
            if c.unica:
                extra.append("única")
            if c.referencia:
                extra.append(f"FK -> {c.referencia[0]}.{c.referencia[1]}")
            if c.original != c.nombre:
                extra.append(f"encabezado: {c.original!r}")
            muestra = ", ".join(c.muestras)
            out.append(f"  {c.nombre:<22} {tipo_sql(c, 'postgres'):<15} {' | '.join(extra):<40} ej: {muestra}")
        out.append("")
    return "\n".join(out).rstrip() + "\n"
